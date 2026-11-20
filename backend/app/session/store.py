"""File-backed session store under data/sessions/<session_id>/.

Follows PLAN.md section 5 data contracts (no database):
  ct.nii.gz, seg.nii.gz, organs.json, report.txt, report_sentences.json,
  findings.json, chat.json, timings.json
"""

from __future__ import annotations

import json
import re
import resource
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SESSIONS_DIR = ROOT / "data" / "sessions"
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def peak_rss_gb() -> float:
    """Return current process peak RSS in GB (macOS ru_maxrss is bytes; Linux is KiB)."""
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return round(rss / (1024**3), 3)
    return round(rss / (1024**2), 3)


class SessionStore:
    def __init__(self, base_dir: str | Path = DEFAULT_SESSIONS_DIR) -> None:
        self.base_dir = Path(base_dir).resolve()

    def validate_id(self, session_id: str) -> str:
        if not SESSION_ID_RE.match(session_id):
            raise ValueError(f"Invalid session_id: {session_id!r}")
        return session_id

    def session_dir(self, session_id: str) -> Path:
        sid = self.validate_id(session_id)
        path = (self.base_dir / sid).resolve()
        if self.base_dir not in path.parents:
            raise ValueError(f"Session path escapes base_dir: {session_id!r}")
        return path

    def create(self, session_id: str | None = None) -> tuple[str, Path]:
        sid = self.validate_id(session_id) if session_id else f"s_{uuid.uuid4().hex[:10]}"
        sdir = self.session_dir(sid)
        sdir.mkdir(parents=True, exist_ok=True)
        if not (sdir / "chat.json").exists():
            self.write_json(sid, "chat.json", {"active_region": None, "summary": "", "turns": []})
        if not (sdir / "timings.json").exists():
            self.write_json(sid, "timings.json", {"session_id": sid, "stages": {}})
        return sid, sdir

    def exists(self, session_id: str) -> bool:
        try:
            return self.session_dir(session_id).is_dir()
        except ValueError:
            return False

    def list_sessions(self) -> list[str]:
        if not self.base_dir.exists():
            return []
        return sorted(
            d.name for d in self.base_dir.iterdir() if d.is_dir() and SESSION_ID_RE.match(d.name)
        )

    def file_path(self, session_id: str, filename: str) -> Path:
        sdir = self.session_dir(session_id)
        target = (sdir / filename).resolve()
        if sdir not in target.parents:
            raise ValueError(f"Invalid filename: {filename!r}")
        return target

    def write_text(self, session_id: str, filename: str, content: str) -> Path:
        p = self.file_path(session_id, filename)
        p.write_text(content, encoding="utf-8")
        return p

    def read_text(self, session_id: str, filename: str) -> str:
        return self.file_path(session_id, filename).read_text(encoding="utf-8")

    def write_json(self, session_id: str, filename: str, data: Any) -> Path:
        p = self.file_path(session_id, filename)
        p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return p

    def read_json(self, session_id: str, filename: str) -> Any:
        return json.loads(self.file_path(session_id, filename).read_text(encoding="utf-8"))

    def record_timing(
        self,
        session_id: str,
        stage: str,
        wall_s: float,
        peak_mem_gb: float | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        p = self.file_path(session_id, "timings.json")
        timings = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"session_id": session_id, "stages": {}}
        entry: dict[str, Any] = {
            "wall_s": round(float(wall_s), 3),
            "peak_rss_gb": round(float(peak_mem_gb if peak_mem_gb is not None else peak_rss_gb()), 3),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if extra:
            entry["meta"] = extra
        timings.setdefault("stages", {})[stage] = entry
        self.write_json(session_id, "timings.json", timings)
        return timings
