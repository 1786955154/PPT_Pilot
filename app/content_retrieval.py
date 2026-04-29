from __future__ import annotations

from .content_workspace import ContentWorkspace


class ContentRetriever:
    def __init__(self, workspace: ContentWorkspace) -> None:
        self.workspace = workspace

    def search_snippets(self, project_id: str, query: str, limit: int = 4) -> list[dict]:
        rows = self.workspace.search_material_chunks(project_id, query, limit=limit)
        snippets: list[dict] = []
        for row in rows:
            text = str(row.get("content", "")).strip()
            if not text:
                continue
            if len(text) > 420:
                text = text[:417] + "..."
            snippets.append(
                {
                    "material_id": row.get("material_id"),
                    "filename": row.get("filename") or "material",
                    "text": text,
                    "score": row.get("score", 0.0),
                }
            )
        return snippets
