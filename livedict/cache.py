"""AI 结果的本地 SQLite 缓存：相同输入不重复请求。位置见 default_dir()。"""
from __future__ import annotations

import hashlib
import os
import sqlite3
import sys
import threading
import time


def default_dir() -> str:
    """本地数据目录：Windows 为 %APPDATA%\\LiveDict，macOS 为 ~/Library/Application Support/LiveDict。
    设置环境变量 LIVEDICT_DATA_DIR 可以改到别处（测试用）。"""
    d = os.environ.get("LIVEDICT_DATA_DIR")
    if not d:
        if sys.platform == "darwin":
            base = os.path.expanduser("~/Library/Application Support")
        else:
            base = os.environ.get("APPDATA") or os.path.expanduser("~")
        d = os.path.join(base, "LiveDict")
    os.makedirs(d, exist_ok=True)
    return d


class AICache:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(default_dir(), "cache.db")
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS ai(key TEXT PRIMARY KEY, kind TEXT, "
                         "input TEXT, output TEXT, created REAL)")
        self._db.commit()

    @staticmethod
    def make_key(*parts: str) -> str:
        return hashlib.sha1("\x1f".join(parts).encode("utf-8")).hexdigest()

    def get(self, key: str) -> str | None:
        with self._lock:
            r = self._db.execute("SELECT output FROM ai WHERE key=?", (key,)).fetchone()
        return r[0] if r else None

    def put(self, key: str, kind: str, input_text: str, output: str) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO ai VALUES(?,?,?,?,?)",
                             (key, kind, input_text, output, time.time()))
            self._db.commit()
