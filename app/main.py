from __future__ import annotations

import asyncio
import re
import pathlib
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

if __package__ is None or __package__ == "":
    sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))

from app.asr_service import LocalASRService
from app.agent_runtime import AgentRuntime
from app.config import logger, preview_text, settings
from app.content_importer import ContentImporter, replace_speaker_notes_in_html
from app.content_retrieval import ContentRetriever
from app.content_workspace import ContentWorkspace
from app.models import (
    ASRStartRequest,
    AppMode,
    AppState,
    ChatRequest,
    PageEnterRequest,
    PageNotesUpdateRequest,
    ProjectCreateRequest,
    ReviewConfirmRequest,
)
from app.ppt_runtime import PPTBridge, Presenter
from app.session import SessionManager
from app.text_utils import parse_agent_json, sse_event
from app.tools import ToolRegistry
from app.tts_service import TTSService
from app.env_utils import set_project_env, get_project_env_values, read_project_env

app = FastAPI(title="Deep Agent Service (Defense Orchestrator)")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

state = AppState()
tts = TTSService()
ppt = PPTBridge()
presenter = Presenter(state=state, tts=tts, ppt=ppt)
session_manager = SessionManager(presenter=presenter, tts=tts)
agent_runtime: AgentRuntime | None = None
asr_service = LocalASRService()
tool_map: dict[str, object] = {}
content_workspace = ContentWorkspace(project_root=settings.project_root, web_pages_root=settings.web_pages_root)
content_importer = ContentImporter(content_workspace)
content_retriever = ContentRetriever(content_workspace)


def _start_guard() -> tuple[bool, str]:
    return content_workspace.validate_active_project_ready()


def _safe_filename(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", str(name or "").strip())
    return base or f"upload_{uuid.uuid4().hex[:8]}"


async def _save_upload_file(upload: UploadFile, dst_dir: Path, *, max_mb: int) -> Path:
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / _safe_filename(upload.filename or "")
    max_bytes = max(1, int(max_mb)) * 1024 * 1024
    size = 0
    with dst.open("wb") as f:
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                raise HTTPException(status_code=413, detail=f"Upload file is too large (> {max_mb} MB): {upload.filename}")
            f.write(chunk)
    await upload.close()
    return dst


def build_runtime_context(raw_user_text: str, retrieved_snippets: list[dict] | None = None) -> str:
    current_script = (state.current_script or "").strip()
    current_page_text = (state.current_page_text or "").strip()
    context_lines = [
        "Runtime context:",
        f"- mode: {state.mode}",
        f"- current_page: {state.current_page}",
        f"- resume_page: {state.resume_page}",
        f"- resume_segment_index: {state.resume_segment_index}",
        f"- presentation_started: {state.presentation_started}",
        f"- presentation_finished: {state.presentation_finished}",
        f"- qa_locked: {state.qa_locked}",
        f"- auto_play: {presenter.auto_play}",
        "",
    ]
    if current_page_text:
        context_lines.extend(["Current page text:", current_page_text, ""])
    if current_script:
        context_lines.extend(["Current speaker notes:", current_script, ""])
    if retrieved_snippets:
        context_lines.append("Retrieved supporting materials (weak retrieval, optional references):")
        for idx, item in enumerate(retrieved_snippets, start=1):
            filename = str(item.get("filename", "material"))
            text = str(item.get("text", "")).strip()
            if text:
                context_lines.append(f"[{idx}] ({filename}) {text}")
        context_lines.append("")
    context_lines.extend(["User instruction:", raw_user_text])
    return "\n".join(context_lines)


def summarize_state() -> dict:
    return {
        "mode": str(state.mode),
        "current_page": state.current_page,
        "resume_page": state.resume_page,
        "resume_segment_index": state.resume_segment_index,
        "presentation_started": state.presentation_started,
        "presentation_finished": state.presentation_finished,
        "qa_locked": state.qa_locked,
        "presenter_page": presenter.page,
        "presenter_index": presenter.index,
        "segment_total": len(presenter.segments),
        "auto_play": presenter.auto_play,
        "ws_clients": len(ppt.clients),
    }


async def get_runtime_status() -> dict:
    tts_status: dict = {
        "available": False,
        "is_playing": False,
        "is_generating": False,
        "task_queue_size": 0,
        "audio_queue_size": 0,
    }
    try:
        response = await tts.client.get(settings.tts_urls["status"])
        response.raise_for_status()
        data = response.json()
        tts_status = {
            "available": True,
            "is_playing": bool(data.get("is_playing")),
            "is_generating": bool(data.get("is_generating")),
            "task_queue_size": int(data.get("task_queue_size", 0)),
            "audio_queue_size": int(data.get("audio_queue_size", data.get("queue_size", 0))),
        }
    except Exception as exc:
        tts_status["error"] = str(exc)

    active_project = content_workspace.get_active_project()
    content_status = {
        "active_project": None,
    }
    if active_project:
        content_status["active_project"] = {
            "id": active_project.get("id"),
            "name": active_project.get("name"),
            "render_mode": active_project.get("render_mode"),
            "reviewed": bool(active_project.get("reviewed", 0)),
            "total_pages": int(active_project.get("total_pages", 0)),
            "confirmed_pages": int(active_project.get("confirmed_pages", 0)),
        }

    return {
        "presentation": summarize_state(),
        "asr": asr_service.status(),
        "tts": tts_status,
        "agent": {
            "active": bool(session_manager.active_task and not session_manager.active_task.done()),
            "presenter_task_active": bool(presenter.task and not presenter.task.done()),
        },
        "content": content_status,
    }


if settings.web_root.is_dir():
    app.mount("/web", StaticFiles(directory=str(settings.web_root), html=True), name="web")
if settings.web_pages_root.is_dir():
    app.mount("/pages", StaticFiles(directory=str(settings.web_pages_root), html=True), name="pages")


@app.on_event("startup")
async def on_startup() -> None:
    global agent_runtime, tool_map
    await tts.startup()
    await ppt.startup()
    await asr_service.startup()
    active_project = content_workspace.get_active_project()
    if active_project:
        try:
            content_workspace.sync_project_pages_to_web(str(active_project.get("id")))
            logger.info("content.startup active project synced: %s", active_project.get("id"))
        except Exception as exc:
            logger.warning("content.startup sync failed: project=%s error=%s", active_project.get("id"), exc)
    tools = ToolRegistry(
        state=state,
        presenter=presenter,
        session=session_manager,
        ppt=ppt,
        start_guard=_start_guard,
    ).build()
    tool_map = {tool.name: tool for tool in tools}
    agent_runtime = AgentRuntime(tools=tools)


@app.on_event("shutdown")
async def on_shutdown() -> None:
    await session_manager.stop_active_task()
    await asr_service.shutdown()
    await ppt.shutdown()
    await tts.shutdown()
    content_workspace.close()


@app.get("/")
async def root():
    if (settings.web_root / "index.html").is_file():
        return RedirectResponse(url="/web/")
    return {"status": "ok"}


@app.get("/ppt/pages")
async def ppt_pages():
    pages: list[int] = []
    try:
        for item in settings.web_pages_root.iterdir():
            if item.suffix == ".html" and item.stem.isdigit():
                pages.append(int(item.stem))
    except Exception:
        pages = []
    pages = sorted(set(pages))
    return {"pages": pages, "total": pages[-1] if pages else 0}


@app.get("/asr/devices")
async def asr_devices():
    return {"devices": asr_service.list_devices(), "status": asr_service.status()}


@app.get("/asr/status")
async def asr_status():
    return asr_service.status()


@app.get("/runtime/status")
async def runtime_status():
    return await get_runtime_status()


@app.get("/runtime/config")
async def runtime_config():
    return settings.public_runtime_config()


@app.post("/content/projects")
async def content_create_project(req: ProjectCreateRequest):
    project = content_workspace.create_project(req.name)
    return {"status": "success", "project": project}


@app.get("/content/projects")
async def content_list_projects():
    projects = content_workspace.list_projects()
    return {"projects": projects}


@app.get("/content/active")
async def content_active_project():
    project = content_workspace.get_active_project()
    if not project:
        return {"active_project": None}
    review = content_workspace.refresh_project_review_state(project["id"])
    project["reviewed"] = 1 if review["reviewed"] else 0
    project["confirmed_pages"] = review["confirmed_pages"]
    project["total_pages"] = review["total_pages"]
    return {"active_project": project}


@app.post("/content/projects/{project_id}/activate")
async def content_activate_project(project_id: str):
    project = content_workspace.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")
    content_workspace.sync_project_pages_to_web(project_id)
    project = content_workspace.set_active_project(project_id)
    return {"status": "success", "project": project}


@app.post("/content/import")
async def content_import(
    project_id: str = Form(...),
    render_mode: str = Form("fidelity"),
    activate: bool = Form(True),
    ppt_file: UploadFile = File(...),
    material_files: list[UploadFile] | None = File(default=None),
):
    project = content_workspace.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")
    if state.mode == AppMode.PRESENTING:
        raise HTTPException(status_code=409, detail="Please stop the presentation before importing content.")

    mode = (render_mode or "fidelity").strip().lower()
    if mode not in {"structured", "fidelity"}:
        raise HTTPException(status_code=400, detail="render_mode must be one of: structured, fidelity.")

    ppt_name = (ppt_file.filename or "").lower()
    if not ppt_name.endswith(".pptx"):
        raise HTTPException(status_code=400, detail="Only .pptx files are supported in this version.")

    batch_dir = content_workspace.project_upload_dir(project_id) / datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    batch_dir.mkdir(parents=True, exist_ok=True)

    saved_ppt = await _save_upload_file(ppt_file, batch_dir, max_mb=settings.content_upload_limit_mb)
    saved_materials: list[Path] = []
    for item in material_files or []:
        saved = await _save_upload_file(item, batch_dir, max_mb=settings.content_upload_limit_mb)
        saved_materials.append(saved)

    task_id = content_importer.start_import(
        project_id=project_id,
        ppt_file=saved_ppt,
        material_files=saved_materials,
        render_mode=mode,
        activate=bool(activate),
    )
    return {"status": "success", "task_id": task_id, "project_id": project_id}


@app.get("/content/import/{task_id}")
async def content_import_status(task_id: str):
    task = content_workspace.get_import_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Import task not found.")
    return {"task": task}


@app.get("/content/review/{project_id}/pages")
async def content_review_pages(project_id: str):
    project = content_workspace.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")
    review = content_workspace.refresh_project_review_state(project_id)
    pages = content_workspace.list_review_pages(project_id)
    return {
        "project": content_workspace.get_project(project_id),
        "review": review,
        "pages": pages,
    }


@app.post("/content/review/{project_id}/pages/{page_num}/notes")
async def content_review_update_notes(project_id: str, page_num: int, req: PageNotesUpdateRequest):
    project = content_workspace.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")
    if page_num <= 0:
        raise HTTPException(status_code=400, detail="Invalid page number.")

    content_workspace.update_page_notes(project_id, page_num, req.notes or "")
    project_html = content_workspace.project_pages_dir(project_id) / f"{page_num}.html"
    replace_speaker_notes_in_html(project_html, req.notes or "")

    active = content_workspace.get_active_project()
    if active and str(active.get("id")) == project_id:
        live_html = settings.web_pages_root / f"{page_num}.html"
        if project_html.is_file():
            live_html.write_text(project_html.read_text(encoding="utf-8"), encoding="utf-8")

    review = content_workspace.refresh_project_review_state(project_id)
    return {"status": "success", "review": review}


@app.post("/content/review/{project_id}/confirm")
async def content_review_confirm(project_id: str, req: ReviewConfirmRequest):
    project = content_workspace.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")

    if req.all_pages:
        content_workspace.confirm_all_pages(project_id, confirmed=req.confirmed)
    elif req.page is not None:
        content_workspace.set_page_confirmed(project_id, req.page, confirmed=req.confirmed)
    else:
        raise HTTPException(status_code=400, detail="Provide page or set all_pages=true.")

    review = content_workspace.refresh_project_review_state(project_id)
    return {"status": "success", "review": review}


class EnvUpdateRequest(BaseModel):
    entries: dict[str, str] = Field(default_factory=dict)


@app.get("/runtime/env/status")
async def runtime_env_status():
    kv = read_project_env()
    return {
        "has_openai_key": bool(kv.get("OPENAI_API_KEY", "").strip()),
        "has_minimax_key": bool(kv.get("MINIMAX_API_KEY", "").strip()),
    }


@app.get("/runtime/env/values")
async def runtime_env_values():
    allowed = [
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "OPENAI_MODEL",
        "OPENAI_TEMPERATURE",
        "MINIMAX_API_KEY",
        "MINIMAX_WS_URL",
        "MINIMAX_MODEL",
        "MINIMAX_VOICE_ID",
        "MINIMAX_START_BUFFER_MS",
    ]
    values = get_project_env_values(allowed, mask_secrets=True)
    fallbacks = {
        "OPENAI_BASE_URL": settings.openai_base_url,
        "OPENAI_MODEL": settings.openai_model,
        "OPENAI_TEMPERATURE": str(settings.openai_temperature),
        "MINIMAX_WS_URL": settings.minimax_ws_url,
        "MINIMAX_MODEL": settings.minimax_model,
        "MINIMAX_VOICE_ID": settings.minimax_voice_id,
        "MINIMAX_START_BUFFER_MS": str(settings.minimax_start_buffer_ms),
    }
    for k, fb in fallbacks.items():
        item = values.get(k)
        if item and not item.get("has_value"):
            item["value"] = fb
    return {"values": values}


@app.post("/runtime/env/update")
async def runtime_env_update(req: EnvUpdateRequest):
    allowed = {
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "OPENAI_MODEL",
        "OPENAI_TEMPERATURE",
        "MINIMAX_API_KEY",
        "MINIMAX_WS_URL",
        "MINIMAX_MODEL",
        "MINIMAX_VOICE_ID",
        "MINIMAX_START_BUFFER_MS",
    }
    payload = {k: v for k, v in (req.entries or {}).items() if k in allowed}
    if not payload:
        return {"status": "error", "detail": "no valid entries provided"}
    set_project_env(payload)
    return {"status": "success", "updated_keys": sorted(payload.keys()), "restart_required": True}


@app.post("/asr/start")
async def asr_start(req: ASRStartRequest):
    result = await asr_service.start(device_index=req.device_index)
    return {"status": "success", **result}


@app.post("/asr/stop")
async def asr_stop():
    result = await asr_service.stop()
    return {"status": "success", **result}


@app.post("/presentation/start")
async def presentation_start_direct():
    allowed, reason = _start_guard()
    if not allowed:
        return {"status": "error", "detail": reason}
    tool = tool_map.get("presentation_start")
    if tool is None:
        return {"status": "error", "detail": "presentation_start tool is not available"}
    result = await tool.ainvoke({"from_page": 1})
    return {"status": "success", "message": result, "state": summarize_state()}


@app.post("/presentation/resume")
async def presentation_resume_direct():
    tool = tool_map.get("presentation_resume")
    if tool is None:
        return {"status": "error", "detail": "presentation_resume tool is not available"}
    result = await tool.ainvoke({"from_saved_point": True})
    return {"status": "success", "message": result, "state": summarize_state()}


@app.post("/presentation/enter-defense-qa")
async def presentation_enter_defense_qa_direct():
    tool = tool_map.get("presentation_enter_defense_qa")
    if tool is None:
        return {"status": "error", "detail": "presentation_enter_defense_qa tool is not available"}
    result = await tool.ainvoke({})
    return {"status": "success", "message": result, "state": summarize_state()}


@app.get("/asr/events")
async def asr_events():
    async def event_generator():
        q = asr_service.subscribe()
        try:
            yield sse_event({"type": "asr_snapshot", **asr_service.status()})
            while True:
                payload = await q.get()
                yield sse_event(payload)
        except asyncio.CancelledError:
            raise
        finally:
            asr_service.unsubscribe(q)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.post("/ppt/page_enter")
async def ppt_page_enter(req: PageEnterRequest):
    state.current_page = req.page
    state.current_script = req.script or ""
    state.current_page_text = req.page_text or ""

    try:
        total_pages = presenter.get_total_page_number()
    except Exception:
        total_pages = 0
    if total_pages > 0 and state.presentation_started and req.page >= total_pages and not state.qa_locked:
        state.qa_locked = True
        state.presentation_finished = True
        logger.info("ppt_page_enter: qa lock engaged at final page=%s total=%s", req.page, total_pages)

    changed = presenter.load(req.page, req.script, req.page_text)
    logger.info(
        "ppt_page_enter: page=%s changed=%s segments=%d mode=%s auto_play=%s",
        req.page,
        changed,
        len(presenter.segments),
        state.mode,
        presenter.auto_play,
    )
    logger.info(
        "ppt_page_enter detail: script_preview=%s page_text_preview=%s",
        preview_text(req.script),
        preview_text(req.page_text),
    )

    natural_auto_advance = (
        changed
        and state.mode == AppMode.PRESENTING
        and presenter.auto_play
        and presenter.awaiting_auto_page_advance
    )
    if changed and not natural_auto_advance:
        await session_manager.stop_audio()
    elif natural_auto_advance:
        logger.info("ppt_page_enter: natural auto advance detected, skipping stop_audio for page=%s", req.page)
    if natural_auto_advance and presenter.segments:
        await presenter.start(0)

    return {"status": "ok", "page": req.page, "segments": len(presenter.segments)}


@app.post("/chat")
async def chat(req: ChatRequest):
    assert agent_runtime is not None
    logger.info("chat request: text=%s state=%s", preview_text(req.text), summarize_state())

    if state.mode == AppMode.PRESENTING:
        state.resume_page = presenter.page
        state.resume_segment_index = presenter.index
        state.mode = AppMode.INTERRUPTED_QA
        presenter.auto_play = False

    await session_manager.stop_active_task()

    async def event_generator():
        current_task = asyncio.current_task()
        session_manager.active_task = current_task

        started_at = time.perf_counter()
        first_ai_at: float | None = None
        tool_count = 0
        ai_chunks = 0
        ai_chars = 0

        logger.info(
            "chat start: thread_id=%s raw_len=%d current_page=%s mode=%s ws_clients=%d",
            req.thread_id,
            len(req.text or ""),
            state.current_page,
            state.mode,
            len(ppt.clients),
        )

        config = {"configurable": {"thread_id": req.thread_id}}
        if state.current_page is None:
            await presenter.refresh_page_data(timeout=1.0)

        active_project = content_workspace.get_active_project()
        retrieved_snippets: list[dict] = []
        if active_project:
            try:
                retrieved_snippets = content_retriever.search_snippets(
                    str(active_project.get("id")),
                    req.text,
                    limit=4,
                )
            except Exception as exc:
                logger.warning("content retrieval failed: %s", exc)
                retrieved_snippets = []
        runtime_context = build_runtime_context(req.text, retrieved_snippets=retrieved_snippets)
        inputs = agent_runtime.build_inputs(runtime_context)
        assistant_buffer = ""
        streamed_text_buffer = ""
        streamed_text_last_log_len = 0
        stop_after_tool = False
        terminating_tools = {
            "ppt_navigate",
            "presentation_start",
            "presentation_resume",
            "presentation_replay_page",
            "presentation_enter_defense_qa",
            "presentation_finish",
        }
        qa_safe_redirect_tools = {
            "ppt_navigate",
            "presentation_start",
            "presentation_resume",
            "presentation_replay_page",
        }
        logger.info("chat runtime context preview: %s", preview_text(runtime_context, limit=320))

        try:
            async for chunk in agent_runtime.agent.astream(inputs, config=config, stream_mode="messages"):
                msg = chunk[0] if isinstance(chunk, tuple) and len(chunk) > 0 else chunk
                content = getattr(msg, "content", "") or ""
                msg_type = getattr(msg, "type", None) or ""
                msg_name = getattr(msg, "name", None)

                if msg_type == "tool" and msg_name in {
                    "get_presentation_state",
                    "ppt_navigate",
                    "presentation_start",
                    "presentation_pause",
                    "presentation_resume",
                    "presentation_replay_page",
                    "presentation_jump_and_hold",
                    "presentation_jump_for_qa",
                    "presentation_enter_defense_qa",
                    "presentation_finish",
                }:
                    ack = str(content).strip()
                    if ack:
                        tool_count += 1
                        logger.info("chat stream tool: name=%s content=%s", msg_name, preview_text(ack, limit=220))
                        if streamed_text_buffer.strip():
                            logger.info(
                                "chat stream ai partial before tool: len=%s text=%s",
                                len(streamed_text_buffer),
                                preview_text(streamed_text_buffer, limit=320),
                            )
                            streamed_text_last_log_len = len(streamed_text_buffer)
                        yield sse_event({"type": "tool", "name": msg_name, "text": ack, "tts": False})
                    if msg_name in terminating_tools and not (state.qa_locked and msg_name in qa_safe_redirect_tools):
                        stop_after_tool = True
                        logger.info("chat terminating after tool: name=%s", msg_name)
                        break
                    continue

                if msg_type not in {"ai", "AIMessageChunk"}:
                    continue

                if stop_after_tool:
                    logger.info("chat ai ignored after terminating tool: name=%s", msg_name)
                    continue

                text = str(content)
                if not text:
                    continue

                if first_ai_at is None:
                    first_ai_at = time.perf_counter()
                    logger.info("chat first_ai: latency_ms=%d", int((first_ai_at - started_at) * 1000))

                ai_chunks += 1
                ai_chars += len(text)
                assistant_buffer += text
                streamed_text_buffer += text
                if len(streamed_text_buffer) - streamed_text_last_log_len >= 120 or text.endswith((".", "!", "?", "。", "！", "？", "\n")):
                    logger.info(
                        "chat stream ai partial: len=%s text=%s",
                        len(streamed_text_buffer),
                        preview_text(streamed_text_buffer, limit=320),
                    )
                    streamed_text_last_log_len = len(streamed_text_buffer)
                yield sse_event({"type": "ai", "text": text, "tts": None})

            final_text = "" if stop_after_tool else assistant_buffer.strip()
            logger.info("chat final_text: %s", preview_text(final_text, limit=320))
            if final_text and state.mode != AppMode.PRESENTING:
                parsed = parse_agent_json(final_text)
                if parsed is None:
                    yield sse_event({"type": "final", "text": final_text, "tts": True, "tts_text": final_text})
                    await tts.speak_text(final_text)
                else:
                    display_text, tts_text, send_to_tts = parsed
                    yield sse_event({"type": "final", "text": display_text, "tts": send_to_tts, "tts_text": tts_text})
                    if send_to_tts and tts_text.strip():
                        await tts.speak_text(tts_text)

            yield "data: [DONE]\n\n"
        except asyncio.CancelledError:
            logger.info("chat cancelled")
            raise
        except Exception as exc:
            logger.exception("chat error: %s", exc)
            yield sse_event({"error": str(exc)})
        finally:
            if session_manager.active_task == current_task:
                session_manager.active_task = None
            logger.info(
                "chat done: total_ms=%d tool_calls=%d ai_chunks=%d ai_chars=%d state=%s",
                int((time.perf_counter() - started_at) * 1000),
                tool_count,
                ai_chunks,
                ai_chars,
                summarize_state(),
            )

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.post("/stop")
async def stop():
    logger.info("stop endpoint called: state=%s", summarize_state())
    if state.mode == AppMode.PRESENTING:
        state.resume_page = presenter.page
        state.resume_segment_index = presenter.index
        state.mode = AppMode.WAITING_RESUME
        presenter.auto_play = False
    await session_manager.stop_active_task()
    return {"status": "success"}


if __name__ == "__main__":
    uvicorn.run("app.main:app", host=settings.api_host, port=settings.api_port, reload=False)
