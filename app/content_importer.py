from __future__ import annotations

import asyncio
import base64
import html
import mimetypes
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

import httpx

from .config import logger, preview_text, settings
from .content_workspace import ContentWorkspace


try:
    from pptx import Presentation
except Exception as exc:  # pragma: no cover
    Presentation = None
    _PPTX_IMPORT_ERROR = exc
else:
    _PPTX_IMPORT_ERROR = None


def replace_speaker_notes_in_html(html_file: Path, notes: str) -> None:
    if not html_file.is_file():
        return
    raw = html_file.read_text(encoding="utf-8")
    safe_notes = html.escape(notes or "")
    pattern = re.compile(
        r'<textarea\s+id="speaker-notes"\s+style="display:none">.*?</textarea>',
        flags=re.DOTALL | re.IGNORECASE,
    )
    replacement = f'<textarea id="speaker-notes" style="display:none">{safe_notes}</textarea>'
    if pattern.search(raw):
        out = pattern.sub(replacement, raw, count=1)
    else:
        out = raw + "\n" + replacement + "\n"
    html_file.write_text(out, encoding="utf-8")


class ContentImporter:
    def __init__(self, workspace: ContentWorkspace) -> None:
        self.workspace = workspace
        self._running_tasks: dict[str, asyncio.Task] = {}

    def start_import(
        self,
        *,
        project_id: str,
        ppt_file: Path,
        material_files: list[Path],
        render_mode: str,
        activate: bool,
    ) -> str:
        task_id = self.workspace.create_import_task(project_id)
        task = asyncio.create_task(
            self._run_import_task(
                task_id=task_id,
                project_id=project_id,
                ppt_file=ppt_file,
                material_files=material_files,
                render_mode=render_mode,
                activate=activate,
            ),
            name=f"content-import-{task_id}",
        )
        self._running_tasks[task_id] = task
        return task_id

    async def _run_import_task(
        self,
        *,
        task_id: str,
        project_id: str,
        ppt_file: Path,
        material_files: list[Path],
        render_mode: str,
        activate: bool,
    ) -> None:
        report: dict[str, Any] = {
            "warnings": [],
            "total_pages": 0,
            "auto_generated_notes_pages": 0,
            "vision_generated_notes_pages": 0,
            "native_image_pages": 0,
            "materials_processed": 0,
            "material_chunks": 0,
            "active_after_import": False,
        }
        try:
            self.workspace.update_import_task(
                task_id,
                status="running",
                stage="parsing_ppt",
                progress=0.05,
                message="Parsing PPT and generating pages.",
                error="",
            )

            pages = await asyncio.to_thread(
                self._generate_pages,
                project_id,
                ppt_file,
                render_mode,
            )
            report["total_pages"] = len(pages)
            report["auto_generated_notes_pages"] = sum(1 for p in pages if p.get("notes_source") != "notes")
            report["vision_generated_notes_pages"] = sum(1 for p in pages if p.get("notes_source") == "generated_vision")
            report["native_image_pages"] = sum(1 for p in pages if p.get("render_source") == "native_image")

            if report["auto_generated_notes_pages"] > 0:
                report["warnings"].append(
                    f"{report['auto_generated_notes_pages']} pages did not have speaker notes and were auto-generated."
                )
            if render_mode == "fidelity" and report["native_image_pages"] < report["total_pages"]:
                report["warnings"].append(
                    "Some pages could not be rendered as native slide images. Fallback layout rendering was used."
                )
            if report["auto_generated_notes_pages"] > 0 and report["vision_generated_notes_pages"] == 0:
                report["warnings"].append(
                    "Auto-generated notes are using text fallback. Configure OpenAI key/model for vision-assisted notes."
                )

            self.workspace.replace_project_pages(project_id, pages)
            self.workspace.update_project_meta(
                project_id,
                render_mode=render_mode,
                source_ppt_path=str(ppt_file),
                total_pages=len(pages),
            )

            self.workspace.update_import_task(
                task_id,
                stage="indexing_materials",
                progress=0.55,
                message="Extracting and indexing supporting materials.",
            )

            materials_processed, material_chunks, mat_warnings = await asyncio.to_thread(
                self._index_materials,
                project_id,
                material_files,
            )
            report["materials_processed"] = materials_processed
            report["material_chunks"] = material_chunks
            report["warnings"].extend(mat_warnings)

            self.workspace.refresh_project_review_state(project_id)

            self.workspace.update_import_task(
                task_id,
                stage="activating",
                progress=0.85,
                message="Applying project pages to live viewer.",
            )
            if activate:
                self.workspace.sync_project_pages_to_web(project_id)
                self.workspace.set_active_project(project_id)
                report["active_after_import"] = True

            self.workspace.update_import_task(
                task_id,
                status="succeeded",
                stage="completed",
                progress=1.0,
                message="Import completed. Please review and confirm each page before presenting.",
                report=report,
            )
        except Exception as exc:
            logger.exception("content import failed: task=%s project=%s error=%s", task_id, project_id, exc)
            self.workspace.update_import_task(
                task_id,
                status="failed",
                stage="failed",
                progress=1.0,
                message="Import failed.",
                error=str(exc),
                report=report,
            )
        finally:
            self._running_tasks.pop(task_id, None)

    def _generate_pages(self, project_id: str, ppt_file: Path, render_mode: str) -> list[dict[str, Any]]:
        if Presentation is None:
            raise RuntimeError(f"python-pptx is not available: {_PPTX_IMPORT_ERROR}")

        prs = Presentation(str(ppt_file))
        page_dir = self.workspace.project_pages_dir(project_id)
        if page_dir.exists():
            for old in page_dir.glob("*.html"):
                old.unlink(missing_ok=True)
        page_dir.mkdir(parents=True, exist_ok=True)

        pages: list[dict[str, Any]] = []
        slide_width = float(prs.slide_width or 1)
        slide_height = float(prs.slide_height or 1)

        native_images: dict[int, Path] = {}
        temp_image_dir: tempfile.TemporaryDirectory | None = None
        if render_mode == "fidelity" and settings.content_fidelity_use_native_image:
            native_images, temp_image_dir = self._try_export_native_slide_images(ppt_file)

        try:
            for idx, slide in enumerate(prs.slides, start=1):
                title = self._slide_title(slide) or f"Slide {idx}"
                text_lines = self._slide_text_lines(slide)
                notes = self._slide_notes(slide)
                notes_source = "notes"
                slide_image_path = native_images.get(idx)

                if not notes.strip():
                    notes, notes_source = self._generate_notes_from_slide(
                        title=title,
                        text_lines=text_lines,
                        slide=slide,
                        slide_image_path=slide_image_path,
                    )

                render_source = "structured"
                if render_mode == "fidelity":
                    if slide_image_path and slide_image_path.is_file():
                        html_body = self._render_fidelity_image_slide(slide_image_path)
                        render_source = "native_image"
                    else:
                        html_body = self._render_fidelity_slide(title, text_lines, slide, slide_width, slide_height)
                        render_source = "shape_layout"
                else:
                    html_body = self._render_structured_slide(title, text_lines)

                safe_notes = html.escape(notes)
                html_page = (
                    "<!DOCTYPE html>\n"
                    "<html lang=\"zh-CN\">\n"
                    "<head>\n"
                    "  <meta charset=\"UTF-8\" />\n"
                    "  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\" />\n"
                    f"  <title>{html.escape(title)}</title>\n"
                    "</head>\n"
                    "<body>\n"
                    f"{html_body}\n"
                    f"<textarea id=\"speaker-notes\" style=\"display:none\">{safe_notes}</textarea>\n"
                    "</body>\n"
                    "</html>\n"
                )

                file_name = f"{idx}.html"
                (page_dir / file_name).write_text(html_page, encoding="utf-8")

                pages.append(
                    {
                        "page_num": idx,
                        "title": title,
                        "notes": notes,
                        "notes_source": notes_source,
                        "html_rel_path": file_name,
                        "render_source": render_source,
                    }
                )
        finally:
            if temp_image_dir is not None:
                temp_image_dir.cleanup()

        if not pages:
            raise RuntimeError("The PPT has no slides to import.")
        return pages

    def _index_materials(self, project_id: str, material_files: list[Path]) -> tuple[int, int, list[str]]:
        self.workspace.clear_materials(project_id)
        warnings: list[str] = []
        processed = 0
        total_chunks = 0

        for path in material_files:
            if not path.is_file():
                warnings.append(f"Skipped missing material: {path.name}")
                continue
            text = self._extract_text_from_material(path)
            if not text.strip():
                warnings.append(f"No readable text found in material: {path.name}")
                continue
            material_id = self.workspace.add_material(
                project_id,
                filename=path.name,
                file_path=str(path),
                mime_type=path.suffix.lower(),
            )
            chunks = self._chunk_text(text)
            inserted = self.workspace.add_material_chunks(project_id, material_id, chunks)
            processed += 1
            total_chunks += inserted

        return processed, total_chunks, warnings

    def _slide_title(self, slide: Any) -> str:
        try:
            if slide.shapes.title and slide.shapes.title.text:
                return str(slide.shapes.title.text).strip()
        except Exception:
            pass
        return ""

    def _slide_text_lines(self, slide: Any) -> list[str]:
        lines: list[str] = []
        for shape in getattr(slide, "shapes", []):
            if not hasattr(shape, "text"):
                continue
            text = str(getattr(shape, "text", "") or "").strip()
            if not text:
                continue
            for ln in text.splitlines():
                item = ln.strip()
                if item:
                    lines.append(item)
        return lines

    def _slide_visual_hints(self, slide: Any) -> list[str]:
        picture_count = 0
        chart_count = 0
        table_count = 0
        diagram_count = 0

        for shape in getattr(slide, "shapes", []):
            try:
                if bool(getattr(shape, "has_chart", False)):
                    chart_count += 1
                    continue
            except Exception:
                pass
            try:
                if bool(getattr(shape, "has_table", False)):
                    table_count += 1
                    continue
            except Exception:
                pass

            shape_type_name = str(getattr(shape, "shape_type", "")).upper()
            shape_name = str(getattr(shape, "name", "")).lower()
            if "PICTURE" in shape_type_name:
                picture_count += 1
                continue
            if "smartart" in shape_name or "diagram" in shape_name:
                diagram_count += 1

        hints: list[str] = []
        if picture_count > 0:
            hints.append(f"包含{picture_count}张图片")
        if chart_count > 0:
            hints.append(f"包含{chart_count}个图表")
        if table_count > 0:
            hints.append(f"包含{table_count}张表格")
        if diagram_count > 0:
            hints.append(f"包含{diagram_count}处结构图/流程图")
        return hints

    def _slide_notes(self, slide: Any) -> str:
        try:
            notes_slide = slide.notes_slide
            notes_text_frame = notes_slide.notes_text_frame
            if notes_text_frame and notes_text_frame.text:
                return str(notes_text_frame.text).strip()
        except Exception:
            pass
        return ""

    def _generate_notes_from_slide(
        self,
        *,
        title: str,
        text_lines: list[str],
        slide: Any,
        slide_image_path: Path | None = None,
    ) -> tuple[str, str]:
        visual_hints = self._slide_visual_hints(slide)
        llm_notes = self._generate_notes_with_llm(
            title=title,
            text_lines=text_lines,
            visual_hints=visual_hints,
            slide_image_path=slide_image_path,
        )
        if llm_notes:
            return llm_notes, "generated_vision"
        return self._generate_notes_rule_based(title, text_lines, visual_hints), "generated"

    def _generate_notes_with_llm(
        self,
        *,
        title: str,
        text_lines: list[str],
        visual_hints: list[str],
        slide_image_path: Path | None,
    ) -> str:
        if not settings.content_notes_use_llm:
            return ""
        api_key = (settings.openai_api_key or "").strip()
        if not api_key:
            return ""

        title_hint = title.strip()
        if re.fullmatch(r"(?i)slide\s*\d+", title_hint):
            title_hint = ""

        text_hint = "；".join(text_lines[:10]) if text_lines else "（本页无可提取文字）"
        visual_hint = "；".join(visual_hints[:4]) if visual_hints else "（未检测到明显图表结构）"
        prompt = (
            "请根据这一页 PPT 生成可直接朗读的中文 speaker-notes。"
            "要求：\n"
            "1) 90-220 字，口语化但专业。\n"
            "2) 如果有图表/图片，请解释图中结论，不要只念文字。\n"
            "3) 不要输出固定套话，例如“本页主题是…/重点包括…/Slide x…”。\n"
            "4) 只输出讲稿正文，不要标题、编号或Markdown。\n\n"
            f"页面标题：{title_hint or '（无明确标题）'}\n"
            f"提取文字：{text_hint}\n"
            f"结构线索：{visual_hint}"
        )

        user_content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        if slide_image_path and slide_image_path.is_file():
            try:
                data_url = self._image_file_to_data_url(slide_image_path)
                user_content.append({"type": "image_url", "image_url": {"url": data_url}})
            except Exception as exc:
                logger.warning("content.notes image encode failed: %s", exc)

        payload: dict[str, Any] = {
            "model": settings.openai_model,
            "temperature": 0.2,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你是答辩讲稿优化助手。你的输出会直接被 TTS 朗读。"
                        "必须短句清晰、自然流畅、避免模板腔。"
                    ),
                },
                {"role": "user", "content": user_content},
            ],
            "max_tokens": max(180, int(settings.content_notes_max_chars * 2)),
        }

        url = settings.openai_base_url.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        try:
            timeout = httpx.Timeout(float(settings.content_import_llm_timeout_seconds), connect=8.0)
            with httpx.Client(timeout=timeout, trust_env=False) as client:
                resp = client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
            raw_text = self._extract_chat_text(data)
            normalized = self._normalize_notes(raw_text)
            if normalized:
                logger.info("content.notes llm generated: %s", preview_text(normalized))
            return normalized
        except Exception as exc:
            logger.warning("content.notes llm failed: %s", exc)
            return ""

    def _extract_chat_text(self, payload: dict[str, Any]) -> str:
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            return ""
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if not isinstance(message, dict):
            return ""
        content = message.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if not isinstance(item, dict):
                    continue
                text = item.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
            return "\n".join(parts)
        return ""

    def _generate_notes_rule_based(self, title: str, text_lines: list[str], visual_hints: list[str]) -> str:
        title_text = title.strip()
        if re.fullmatch(r"(?i)slide\s*\d+", title_text):
            title_text = ""

        selected: list[str] = []
        seen: set[str] = set()
        for line in text_lines:
            item = re.sub(r"\s+", " ", line).strip(" -•·●")
            if not item:
                continue
            key = item.lower()
            if key in seen:
                continue
            seen.add(key)
            selected.append(item)
            if len(selected) >= 4:
                break

        if title_text:
            lead = f"这一页围绕“{title_text}”展开。"
        else:
            lead = "这一页建议按关键信息和结论来讲。"

        if selected:
            body = "可按这几个点展开：" + "；".join(selected) + "。"
        else:
            body = "先说明这页要回答的问题，再解释关键流程、证据和结论。"

        visual_part = ""
        if visual_hints:
            visual_part = "画面中" + "，".join(visual_hints[:2]) + "，讲解时记得解释其意义。"

        return self._normalize_notes(lead + body + visual_part)

    def _normalize_notes(self, text: str) -> str:
        value = (text or "").strip()
        if not value:
            return ""

        value = re.sub(r"^\s*```(?:text|markdown)?\s*", "", value, flags=re.IGNORECASE)
        value = re.sub(r"\s*```\s*$", "", value)
        value = value.replace("\r", "\n")
        value = re.sub(r"\n{2,}", "\n", value)
        value = re.sub(r"^\s*(讲稿|speaker-notes|notes)\s*[:：]\s*", "", value, flags=re.IGNORECASE)

        # Strip low-quality repeated prefix patterns.
        while True:
            next_value = re.sub(r"^\s*本页主题是[^。！？!?]*[。！？!?]?\s*", "", value)
            if next_value == value:
                break
            value = next_value
        value = re.sub(r"^\s*重点包括[:：]?\s*", "", value)
        value = re.sub(r"^\s*slide\s*\d+\s*[：:，,。]?\s*", "", value, flags=re.IGNORECASE)

        value = re.sub(r"\s*\n\s*", " ", value)
        value = re.sub(r"\s+", " ", value).strip()

        max_chars = max(80, int(settings.content_notes_max_chars))
        if len(value) > max_chars:
            clipped = value[:max_chars]
            cut_positions = [clipped.rfind(ch) for ch in ("。", "！", "？", "；", ";", "!", "?")]
            best_cut = max(cut_positions)
            if best_cut >= int(max_chars * 0.6):
                value = clipped[: best_cut + 1].strip()
            else:
                value = clipped.rstrip(" ，,;；") + "。"
        if value and value[-1] not in {"。", "！", "？", ".", "!", "?"}:
            value += "。"
        return value

    def _try_export_native_slide_images(
        self,
        ppt_file: Path,
    ) -> tuple[dict[int, Path], tempfile.TemporaryDirectory | None]:
        temp_dir = tempfile.TemporaryDirectory(prefix="pptpilot-slide-export-")
        out_dir = Path(temp_dir.name)
        images = self._export_slide_images_with_powerpoint(ppt_file, out_dir)
        if not images:
            temp_dir.cleanup()
            return {}, None
        return images, temp_dir

    def _export_slide_images_with_powerpoint(self, ppt_file: Path, out_dir: Path) -> dict[int, Path]:
        try:
            import pythoncom
            import win32com.client
        except Exception as exc:
            logger.warning("content.fidelity native export unavailable (pywin32): %s", exc)
            return {}

        app = None
        presentation = None
        initialized = False
        try:
            pythoncom.CoInitialize()
            initialized = True
            out_dir.mkdir(parents=True, exist_ok=True)
            safe_ppt_path = out_dir / "__source__.pptx"
            shutil.copy2(ppt_file, safe_ppt_path)

            app = win32com.client.DispatchEx("PowerPoint.Application")
            # PowerPoint blocks hidden-window mode on some installations.
            app.Visible = 1
            app.DisplayAlerts = 0

            presentation = app.Presentations.Open(str(safe_ppt_path), ReadOnly=True, WithWindow=True)
            presentation.Export(str(out_dir), "PNG")
        except Exception as exc:
            logger.warning("content.fidelity native export failed: %s", exc)
            return {}
        finally:
            try:
                if presentation is not None:
                    presentation.Close()
            except Exception:
                pass
            try:
                if app is not None:
                    app.Quit()
            except Exception:
                pass
            if initialized:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass

        result: dict[int, Path] = {}
        for path in sorted(out_dir.glob("*")):
            if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".bmp"}:
                continue
            slide_num = self._extract_trailing_number(path.stem)
            if slide_num is None:
                continue
            result[int(slide_num)] = path
        logger.info("content.fidelity native export pages=%s", len(result))
        return result

    def _extract_trailing_number(self, text: str) -> int | None:
        m = re.search(r"(\d+)\s*$", text or "")
        if not m:
            return None
        try:
            return int(m.group(1))
        except Exception:
            return None

    def _image_file_to_data_url(self, image_path: Path) -> str:
        mime = mimetypes.guess_type(image_path.name)[0] or "image/png"
        payload = base64.b64encode(image_path.read_bytes()).decode("ascii")
        return f"data:{mime};base64,{payload}"

    def _render_fidelity_image_slide(self, image_path: Path) -> str:
        data_url = self._image_file_to_data_url(image_path)
        return (
            "<style>"
            "body{margin:0;background:#0b1020;}"
            ".stage-wrap{width:100vw;height:100vh;display:flex;align-items:center;justify-content:center;}"
            ".slide-image{display:block;max-width:98vw;max-height:98vh;object-fit:contain;"
            "box-shadow:0 18px 48px rgba(0,0,0,.45);border-radius:8px;background:#111827;}"
            "</style>"
            "<div class=\"stage-wrap\">"
            f"<img class=\"slide-image\" src=\"{data_url}\" alt=\"slide image\" />"
            "</div>"
        )

    def _render_structured_slide(self, title: str, text_lines: list[str]) -> str:
        bullets = "\n".join(f"<li>{html.escape(line)}</li>" for line in text_lines if line.strip())
        if not bullets:
            bullets = "<li>（本页暂无可解析文字，请按讲稿讲解）</li>"
        return (
            "<style>"
            "body{margin:0;background:#eef3f9;font-family:Segoe UI,Arial,sans-serif;}"
            ".slide{min-height:100vh;padding:48px 56px;box-sizing:border-box;}"
            ".card{background:#fff;border-radius:18px;padding:32px;box-shadow:0 18px 36px rgba(17,24,39,.12);}"
            "h1{margin:0 0 20px;font-size:40px;line-height:1.25;color:#111827;}"
            "ul{margin:0;padding-left:24px;color:#1f2937;font-size:24px;line-height:1.6;}"
            "</style>"
            "<div class=\"slide\">"
            "<div class=\"card\">"
            f"<h1>{html.escape(title)}</h1>"
            f"<ul>{bullets}</ul>"
            "</div>"
            "</div>"
        )

    def _render_fidelity_slide(
        self,
        title: str,
        text_lines: list[str],
        slide: Any,
        slide_width: float,
        slide_height: float,
    ) -> str:
        blocks: list[str] = []
        for shape in getattr(slide, "shapes", []):
            if not hasattr(shape, "text"):
                continue
            text = str(getattr(shape, "text", "") or "").strip()
            if not text:
                continue
            try:
                left = float(getattr(shape, "left", 0.0)) / slide_width * 100
                top = float(getattr(shape, "top", 0.0)) / slide_height * 100
                width = float(getattr(shape, "width", 1.0)) / slide_width * 100
                height = float(getattr(shape, "height", 1.0)) / slide_height * 100
            except Exception:
                left, top, width, height = 5.0, 5.0, 90.0, 10.0

            if width <= 0.1 or height <= 0.1:
                continue
            content = "<br>".join(html.escape(x) for x in text.splitlines() if x.strip())
            if not content:
                continue
            blocks.append(
                "<div class=\"shape\" style=\""
                f"left:{left:.2f}%;top:{top:.2f}%;width:{width:.2f}%;height:{height:.2f}%;"
                "\">"
                f"{content}"
                "</div>"
            )

        if not blocks:
            return self._render_structured_slide(title, text_lines)

        return (
            "<style>"
            "body{margin:0;background:#dbe4f0;font-family:Segoe UI,Arial,sans-serif;}"
            ".stage-wrap{width:100vw;height:100vh;display:flex;align-items:center;justify-content:center;}"
            ".stage{position:relative;width:min(96vw,160vh);aspect-ratio:16/9;background:#fff;"
            "border-radius:12px;box-shadow:0 16px 42px rgba(15,23,42,.25);overflow:hidden;}"
            ".shape{position:absolute;box-sizing:border-box;padding:.4rem .55rem;border-radius:8px;"
            "color:#0f172a;font-size:clamp(12px,1.35vw,22px);line-height:1.35;"
            "background:rgba(241,245,249,.45);overflow:hidden;word-wrap:break-word;}"
            "</style>"
            "<div class=\"stage-wrap\">"
            "<div class=\"stage\">"
            + "".join(blocks)
            + "</div></div>"
        )

    def _extract_text_from_material(self, path: Path) -> str:
        ext = path.suffix.lower()
        if ext in {".md", ".txt", ".log"}:
            return self._read_text_file(path)
        if ext == ".pdf":
            return self._read_pdf(path)
        if ext in {".docx"}:
            return self._read_docx(path)
        if ext in {".xlsx", ".xlsm", ".xltx", ".xltm"}:
            return self._read_xlsx(path)
        return self._read_text_file(path)

    def _read_text_file(self, path: Path) -> str:
        for enc in ("utf-8", "utf-8-sig", "gbk", "cp936", "latin-1"):
            try:
                return path.read_text(encoding=enc)
            except Exception:
                continue
        return ""

    def _read_pdf(self, path: Path) -> str:
        try:
            from pypdf import PdfReader
        except Exception:
            return ""
        try:
            reader = PdfReader(str(path))
            pages_text = []
            for page in reader.pages:
                pages_text.append(page.extract_text() or "")
            return "\n\n".join(pages_text)
        except Exception:
            return ""

    def _read_docx(self, path: Path) -> str:
        try:
            from docx import Document
        except Exception:
            return ""
        try:
            doc = Document(str(path))
            lines = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
            return "\n".join(lines)
        except Exception:
            return ""

    def _read_xlsx(self, path: Path) -> str:
        try:
            from openpyxl import load_workbook
        except Exception:
            return ""
        try:
            wb = load_workbook(str(path), read_only=True, data_only=True)
            parts: list[str] = []
            for ws in wb.worksheets:
                parts.append(f"# Sheet: {ws.title}")
                for row in ws.iter_rows(values_only=True):
                    values = [str(v).strip() for v in row if v is not None and str(v).strip()]
                    if values:
                        parts.append(" | ".join(values))
            wb.close()
            return "\n".join(parts)
        except Exception:
            return ""

    def _chunk_text(self, text: str, chunk_size: int = 900, overlap: int = 120) -> list[str]:
        raw = (text or "").replace("\r", "\n")
        paras = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]
        if not paras:
            paras = [line.strip() for line in raw.splitlines() if line.strip()]

        chunks: list[str] = []
        current = ""
        for p in paras:
            if not current:
                current = p
                continue
            if len(current) + 2 + len(p) <= chunk_size:
                current += "\n\n" + p
            else:
                chunks.append(current)
                if overlap > 0 and len(current) > overlap:
                    current = current[-overlap:] + "\n\n" + p
                else:
                    current = p
        if current:
            chunks.append(current)

        return [c.strip() for c in chunks if c.strip()]
