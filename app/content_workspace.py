from __future__ import annotations

import json
import shutil
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any



def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ContentWorkspace:
    def __init__(self, project_root: Path, web_pages_root: Path) -> None:
        self.project_root = Path(project_root)
        self.web_pages_root = Path(web_pages_root)
        self.data_root = self.project_root / "data" / "content"
        self.projects_root = self.data_root / "projects"
        self.backup_root = self.data_root / "backup"
        self.db_path = self.data_root / "content.db"

        self.projects_root.mkdir(parents=True, exist_ok=True)
        self.backup_root.mkdir(parents=True, exist_ok=True)

        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON")
        self._ensure_schema()
        self._ensure_default_pages_backup()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _ensure_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'draft',
                    active INTEGER NOT NULL DEFAULT 0,
                    render_mode TEXT NOT NULL DEFAULT 'fidelity',
                    source_ppt_path TEXT NOT NULL DEFAULT '',
                    reviewed INTEGER NOT NULL DEFAULT 0,
                    total_pages INTEGER NOT NULL DEFAULT 0,
                    confirmed_pages INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS import_tasks (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    progress REAL NOT NULL DEFAULT 0,
                    message TEXT NOT NULL DEFAULT '',
                    error TEXT NOT NULL DEFAULT '',
                    report_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS pages (
                    project_id TEXT NOT NULL,
                    page_num INTEGER NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    notes_source TEXT NOT NULL DEFAULT 'unknown',
                    confirmed INTEGER NOT NULL DEFAULT 0,
                    html_rel_path TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (project_id, page_num),
                    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS materials (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    mime_type TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS material_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL,
                    material_id INTEGER NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
                    FOREIGN KEY (material_id) REFERENCES materials(id) ON DELETE CASCADE
                );
                """
            )
            self._conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS material_chunks_fts
                USING fts5(content, project_id UNINDEXED, material_id UNINDEXED, chunk_id UNINDEXED)
                """
            )
            self._conn.commit()

    def _ensure_default_pages_backup(self) -> None:
        backup_dir = self.backup_root / "default_pages"
        if backup_dir.exists():
            return
        backup_dir.mkdir(parents=True, exist_ok=True)
        if not self.web_pages_root.exists():
            return
        for item in self.web_pages_root.glob("*.html"):
            shutil.copy2(item, backup_dir / item.name)

    def project_dir(self, project_id: str) -> Path:
        return self.projects_root / project_id

    def project_pages_dir(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "pages"

    def project_upload_dir(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "uploads"

    def create_project(self, name: str) -> dict[str, Any]:
        project_id = uuid.uuid4().hex
        now = _utcnow_iso()
        project_name = (name or "").strip() or f"Project-{project_id[:8]}"
        self.project_pages_dir(project_id).mkdir(parents=True, exist_ok=True)
        self.project_upload_dir(project_id).mkdir(parents=True, exist_ok=True)

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO projects(id, name, created_at, updated_at, render_mode)
                VALUES(?, ?, ?, ?, 'fidelity')
                """,
                (project_id, project_name, now, now),
            )
            self._conn.commit()
        return self.get_project(project_id) or {}

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        return dict(row) if row else None

    def list_projects(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM projects ORDER BY active DESC, updated_at DESC, created_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def update_project_meta(
        self,
        project_id: str,
        *,
        render_mode: str,
        source_ppt_path: str,
        total_pages: int,
    ) -> None:
        now = _utcnow_iso()
        with self._lock:
            self._conn.execute(
                """
                UPDATE projects
                SET render_mode=?, source_ppt_path=?, total_pages=?, status='imported',
                    reviewed=0, confirmed_pages=0, updated_at=?
                WHERE id=?
                """,
                (render_mode, source_ppt_path, int(total_pages), now, project_id),
            )
            self._conn.commit()

    def set_active_project(self, project_id: str) -> dict[str, Any]:
        now = _utcnow_iso()
        with self._lock:
            self._conn.execute("UPDATE projects SET active=0")
            self._conn.execute("UPDATE projects SET active=1, updated_at=? WHERE id=?", (now, project_id))
            self._conn.commit()
        return self.get_project(project_id) or {}

    def get_active_project(self) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM projects WHERE active=1 LIMIT 1").fetchone()
        return dict(row) if row else None

    def create_import_task(self, project_id: str) -> str:
        task_id = uuid.uuid4().hex
        now = _utcnow_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO import_tasks(
                    id, project_id, status, stage, progress, message, error, report_json, created_at, updated_at
                ) VALUES (?, ?, 'pending', 'queued', 0, '', '', '{}', ?, ?)
                """,
                (task_id, project_id, now, now),
            )
            self._conn.commit()
        return task_id

    def update_import_task(
        self,
        task_id: str,
        *,
        status: str | None = None,
        stage: str | None = None,
        progress: float | None = None,
        message: str | None = None,
        error: str | None = None,
        report: dict[str, Any] | None = None,
    ) -> None:
        updates: list[str] = ["updated_at=?"]
        params: list[Any] = [_utcnow_iso()]
        if status is not None:
            updates.append("status=?")
            params.append(status)
        if stage is not None:
            updates.append("stage=?")
            params.append(stage)
        if progress is not None:
            updates.append("progress=?")
            params.append(max(0.0, min(float(progress), 1.0)))
        if message is not None:
            updates.append("message=?")
            params.append(message)
        if error is not None:
            updates.append("error=?")
            params.append(error)
        if report is not None:
            updates.append("report_json=?")
            params.append(json.dumps(report, ensure_ascii=False))

        params.append(task_id)
        with self._lock:
            self._conn.execute(f"UPDATE import_tasks SET {', '.join(updates)} WHERE id=?", tuple(params))
            self._conn.commit()

    def get_import_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM import_tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            return None
        payload = dict(row)
        try:
            payload["report"] = json.loads(payload.pop("report_json", "{}") or "{}")
        except Exception:
            payload["report"] = {}
        return payload

    def replace_project_pages(self, project_id: str, pages: list[dict[str, Any]]) -> None:
        now = _utcnow_iso()
        with self._lock:
            self._conn.execute("DELETE FROM pages WHERE project_id=?", (project_id,))
            for item in pages:
                self._conn.execute(
                    """
                    INSERT INTO pages(project_id, page_num, title, notes, notes_source, confirmed, html_rel_path)
                    VALUES (?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        project_id,
                        int(item["page_num"]),
                        str(item.get("title", "")),
                        str(item.get("notes", "")),
                        str(item.get("notes_source", "unknown")),
                        str(item.get("html_rel_path", "")),
                    ),
                )
            self._conn.execute(
                """
                UPDATE projects
                SET reviewed=0, confirmed_pages=0, total_pages=?, updated_at=?
                WHERE id=?
                """,
                (len(pages), now, project_id),
            )
            self._conn.commit()

    def list_review_pages(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT page_num, title, notes, notes_source, confirmed, html_rel_path
                FROM pages WHERE project_id=? ORDER BY page_num
                """,
                (project_id,),
            ).fetchall()
        pages = [dict(r) for r in rows]
        for item in pages:
            item["html_file"] = str(self.project_pages_dir(project_id) / item.get("html_rel_path", ""))
        return pages

    def update_page_notes(self, project_id: str, page_num: int, notes: str) -> None:
        now = _utcnow_iso()
        with self._lock:
            self._conn.execute(
                """
                UPDATE pages SET notes=?, confirmed=0 WHERE project_id=? AND page_num=?
                """,
                (notes, project_id, int(page_num)),
            )
            self._conn.execute(
                "UPDATE projects SET reviewed=0, updated_at=? WHERE id=?",
                (now, project_id),
            )
            self._conn.commit()

    def set_page_confirmed(self, project_id: str, page_num: int, confirmed: bool = True) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE pages SET confirmed=? WHERE project_id=? AND page_num=?",
                (1 if confirmed else 0, project_id, int(page_num)),
            )
            self._conn.commit()
        self.refresh_project_review_state(project_id)

    def confirm_all_pages(self, project_id: str, confirmed: bool = True) -> None:
        with self._lock:
            self._conn.execute("UPDATE pages SET confirmed=? WHERE project_id=?", (1 if confirmed else 0, project_id))
            self._conn.commit()
        self.refresh_project_review_state(project_id)

    def refresh_project_review_state(self, project_id: str) -> dict[str, Any]:
        now = _utcnow_iso()
        with self._lock:
            total = int(
                self._conn.execute("SELECT COUNT(*) FROM pages WHERE project_id=?", (project_id,)).fetchone()[0]
            )
            confirmed = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM pages WHERE project_id=? AND confirmed=1",
                    (project_id,),
                ).fetchone()[0]
            )
            reviewed = 1 if total > 0 and confirmed == total else 0
            self._conn.execute(
                """
                UPDATE projects
                SET confirmed_pages=?, reviewed=?, updated_at=?
                WHERE id=?
                """,
                (confirmed, reviewed, now, project_id),
            )
            self._conn.commit()
        return {
            "project_id": project_id,
            "total_pages": total,
            "confirmed_pages": confirmed,
            "reviewed": bool(reviewed),
        }

    def clear_materials(self, project_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM material_chunks_fts WHERE project_id=?", (project_id,))
            self._conn.execute("DELETE FROM material_chunks WHERE project_id=?", (project_id,))
            self._conn.execute("DELETE FROM materials WHERE project_id=?", (project_id,))
            self._conn.commit()

    def add_material(self, project_id: str, filename: str, file_path: str, mime_type: str) -> int:
        now = _utcnow_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO materials(project_id, filename, file_path, mime_type, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (project_id, filename, file_path, mime_type, now),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def add_material_chunks(self, project_id: str, material_id: int, chunks: list[str]) -> int:
        inserted = 0
        with self._lock:
            for idx, content in enumerate(chunks):
                cur = self._conn.execute(
                    """
                    INSERT INTO material_chunks(project_id, material_id, chunk_index, content)
                    VALUES (?, ?, ?, ?)
                    """,
                    (project_id, int(material_id), idx, content),
                )
                chunk_id = int(cur.lastrowid)
                self._conn.execute(
                    """
                    INSERT INTO material_chunks_fts(content, project_id, material_id, chunk_id)
                    VALUES (?, ?, ?, ?)
                    """,
                    (content, project_id, int(material_id), chunk_id),
                )
                inserted += 1
            self._conn.commit()
        return inserted

    def search_material_chunks(self, project_id: str, query: str, limit: int = 4) -> list[dict[str, Any]]:
        q = (query or "").strip()
        if not q:
            return []

        tokens = [tok for tok in q.replace("\n", " ").split(" ") if tok]
        if not tokens:
            return []
        match_expr = " OR ".join(tokens[:10])

        with self._lock:
            try:
                rows = self._conn.execute(
                    """
                    SELECT
                        f.chunk_id,
                        f.material_id,
                        f.content,
                        bm25(material_chunks_fts) AS score,
                        m.filename AS filename
                    FROM material_chunks_fts f
                    LEFT JOIN materials m ON m.id = f.material_id
                    WHERE material_chunks_fts MATCH ? AND f.project_id = ?
                    ORDER BY score
                    LIMIT ?
                    """,
                    (match_expr, project_id, int(limit)),
                ).fetchall()
            except Exception:
                rows = self._conn.execute(
                    """
                    SELECT
                        c.id AS chunk_id,
                        c.material_id,
                        c.content,
                        0.0 AS score,
                        m.filename AS filename
                    FROM material_chunks c
                    LEFT JOIN materials m ON m.id = c.material_id
                    WHERE c.project_id=? AND c.content LIKE ?
                    LIMIT ?
                    """,
                    (project_id, f"%{tokens[0]}%", int(limit)),
                ).fetchall()
        return [dict(r) for r in rows]

    def sync_project_pages_to_web(self, project_id: str) -> None:
        src_dir = self.project_pages_dir(project_id)
        if not src_dir.exists():
            raise FileNotFoundError(f"Project pages not found: {src_dir}")

        self.web_pages_root.mkdir(parents=True, exist_ok=True)
        for old in self.web_pages_root.glob("*.html"):
            old.unlink(missing_ok=True)

        for html in sorted(src_dir.glob("*.html")):
            shutil.copy2(html, self.web_pages_root / html.name)

    def validate_active_project_ready(self) -> tuple[bool, str]:
        project = self.get_active_project()
        if not project:
            return False, "No active content project. Please import and activate a project first."
        if int(project.get("total_pages", 0)) <= 0:
            return False, "Active project has no generated pages yet."
        if int(project.get("reviewed", 0)) != 1:
            return False, "Please complete page-by-page review and confirmation before starting presentation."
        return True, ""
