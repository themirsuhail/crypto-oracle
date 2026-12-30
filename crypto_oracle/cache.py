"""Lightweight atomic JSON TTL disk cache so repeated queries stay fast and API-friendly."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Optional, Tuple

from crypto_oracle.config import CACHE_DIR

_lock = threading.Lock()


class DiskCache:
    def __init__(self, cache_dir: Optional[str] = None) -> None:
        self.base_dir = Path(cache_dir or CACHE_DIR)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
        safe_prefix = "".join(ch for ch in key if ch.isalnum() or ch in ("-", "_"))[:32]
        return self.base_dir / f"{safe_prefix}_{digest}.json"

    def get(self, key: str, ttl_seconds: int, allow_stale: bool = False) -> Tuple[Optional[Any], bool]:
        """Return (payload, is_fresh). If allow_stale=True, returns expired entries as fallback."""
        path = self._path(key)
        if not path.exists():
            return None, False
        try:
            with path.open("r", encoding="utf-8") as fh:
                wrapper = json.load(fh)
            age = time.time() - float(wrapper.get("stored_at", 0))
            is_fresh = age <= ttl_seconds
            if is_fresh or allow_stale:
                return wrapper.get("payload"), is_fresh
            return None, False
        except Exception:
            return None, False

    def set(self, key: str, payload: Any) -> None:
        path = self._path(key)
        wrapper = {"stored_at": time.time(), "key": key, "payload": payload}
        with _lock:
            self.base_dir.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=str(self.base_dir), suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(wrapper, fh)
                os.replace(tmp_name, path)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
