"""File-backed session store under data/sessions/<session_id>/.

One folder per session, plain files (no database):
  ct.nii.gz, seg.nii.gz, organs.json, report.txt, report_sentences.json,
  findings.json, chat.json, timings.json
"""

from __future__ import annotations

import json
import os
import re
import resource
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SESSIONS_DIR = ROOT / "data" / "sessions"
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")  # use fullmatch: "$" alone also accepts a line break at the end
NEW_CHAT = {"active_region": None, "summary": "", "turns": []}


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
        if not SESSION_ID_RE.fullmatch(session_id):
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
            self.write_json(sid, "chat.json", NEW_CHAT)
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
            d.name for d in self.base_dir.iterdir() if d.is_dir() and SESSION_ID_RE.fullmatch(d.name)
        )

    def file_path(self, session_id: str, filename: str) -> Path:
        sdir = self.session_dir(session_id)
        target = (sdir / filename).resolve()
        if sdir not in target.parents:
            raise ValueError(f"Invalid filename: {filename!r}")
        return target

    def write_text(self, session_id: str, filename: str, content: str) -> Path:
        """Write a temporary file next to the target, then swap it in: a crash never leaves half a file."""
        p = self.file_path(session_id, filename)
        tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            tmp.write_text(content, encoding="utf-8")
            os.replace(tmp, p)
        finally:
            tmp.unlink(missing_ok=True)
        return p

    def read_text(self, session_id: str, filename: str) -> str:
        return self.file_path(session_id, filename).read_text(encoding="utf-8")

    def write_json(self, session_id: str, filename: str, data: Any) -> Path:
        return self.write_text(session_id, filename, json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    def read_json(self, session_id: str, filename: str) -> Any:
        return json.loads(self.file_path(session_id, filename).read_text(encoding="utf-8"))

    def repair_chat(self, session_id: str) -> None:
        """A missing or damaged chat.json must not block the chat: keep the damaged one aside and start a new one."""
        p = self.file_path(session_id, "chat.json")
        if p.exists():
            try:
                chat = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(chat, dict) and isinstance(chat.get("turns"), list):
                    return
            except ValueError:  # not JSON, or not UTF-8
                pass
            os.replace(p, p.with_name("chat.json.damaged"))
        self.write_json(session_id, "chat.json", NEW_CHAT)

    def record_timing(
        self,
        session_id: str,
        stage: str,
        wall_s: float,
        peak_mem_gb: float | None = None,
        extra: dict[str, Any] | None = None,
        memory: str = "process peak so far",
        error: str | None = None,
    ) -> dict[str, Any]:
        """memory: what peak_rss_gb means. The peak of a process never goes down, so without a child process of
        its own a stage also shows the memory of the stages before it. error: set when the stage failed."""
        p = self.file_path(session_id, "timings.json")
        timings = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"session_id": session_id, "stages": {}}
        entry: dict[str, Any] = {
            "wall_s": round(float(wall_s), 3),
            "peak_rss_gb": round(float(peak_mem_gb if peak_mem_gb is not None else peak_rss_gb()), 3),
            "peak_rss_is": memory,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if extra:
            entry["meta"] = extra
        if error:
            entry["error"] = error
        timings.setdefault("stages", {})[stage] = entry
        self.write_json(session_id, "timings.json", timings)
        return timings
