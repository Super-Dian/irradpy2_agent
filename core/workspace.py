"""Small JSON workspace used to pass artifacts between specialist agents."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import WORKSPACE_FILE
from core.exceptions import WorkspaceError
from core.schemas import DownloadResult


class WorkspaceManager:
    """Store and retrieve successful download records."""

    def __init__(self, path: str | Path = WORKSPACE_FILE, max_history: int = 100) -> None:
        """Initialize the workspace file."""
        self.path = Path(path).expanduser().resolve()
        self.max_history = max(1, int(max_history))
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _utc_now() -> str:
        """Return the current UTC time in ISO 8601 format."""
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _empty_workspace() -> dict[str, Any]:
        """Return an empty workspace structure."""
        return {
            "version": 1,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "latest_download": None,
            "history": [],
        }

    def load(self) -> dict[str, Any]:
        """Load workspace data from disk."""
        if not self.path.exists():
            return self._empty_workspace()

        try:
            with self.path.open("r", encoding="utf-8") as file:
                data = json.load(file)
        except (OSError, json.JSONDecodeError) as exc:
            raise WorkspaceError(f"Unable to read workspace file {self.path}: {exc}") from exc

        if not isinstance(data, dict):
            raise WorkspaceError("Workspace content must be a JSON object.")

        data.setdefault("version", 1)
        data.setdefault("updated_at", self._utc_now())
        data.setdefault("latest_download", None)
        data.setdefault("history", [])

        if not isinstance(data["history"], list):
            data["history"] = []

        return data

    def save(self, data: dict[str, Any]) -> None:
        """Save workspace data using an atomic file replacement."""
        data["updated_at"] = self._utc_now()
        temp_path = self.path.with_suffix(self.path.suffix + ".tmp")

        try:
            with temp_path.open("w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False, indent=2, default=str)

            temp_path.replace(self.path)
        except OSError as exc:
            temp_path.unlink(missing_ok=True)
            raise WorkspaceError(f"Unable to save workspace file {self.path}: {exc}") from exc

    def record_download(self, result: DownloadResult) -> None:
        """Record a successful download result."""
        if result.status != "success":
            return

        data = self.load()

        entry = {
            "recorded_at": self._utc_now(),
            "source": result.source,
            "mode": result.mode,
            "tool": result.tool,
            "output_paths": list(result.output_paths),
            "metadata_path": result.metadata_path,
            "rows": result.rows,
            "request": result.request,
            "metadata": result.metadata,
        }

        data["latest_download"] = entry
        data["history"].append(entry)
        data["history"] = data["history"][-self.max_history:]

        self.save(data)

    def get_latest_download(self) -> dict[str, Any] | None:
        """Return the latest successful download record."""
        latest = self.load().get("latest_download")
        return latest if isinstance(latest, dict) else None

    def get_download_history(self) -> list[dict[str, Any]]:
        """Return all retained download records."""
        history = self.load().get("history", [])
        return [item for item in history if isinstance(item, dict)]

    def clear(self) -> None:
        """Clear all workspace records."""
        self.save(self._empty_workspace())


# Backward-compatible alias for older code.
Workspace = WorkspaceManager