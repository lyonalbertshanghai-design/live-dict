"""Watchdog that keeps LiveDict running: starts the dictionary as a child process and restarts it if it
exits unexpectedly. Started by run.pyw (and therefore by autostart).

- Exit code 0 means the user chose Quit (or another instance is already running): stop.
- Exit code 3 means "restart me now" (e.g. after switching the interface language).
- Anything else is a crash: restart after a short, growing delay; give up after 8 crashes in 10 minutes
  so a broken install doesn't spin forever.
- Startup errors that happen before the dictionary's own log is set up are logged by run.pyw.
Uses only the standard library, so it costs a few MB of memory.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time

EXIT_QUIT = 0
EXIT_RESTART = 3
MAX_CRASHES, CRASH_WINDOW = 8, 600     # 8 次 ≈ 3 分钟内重试完（间隔 2、4、8… 最多 60 秒）


def log_path() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "LiveDict")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "livedict.log")


def log(msg: str) -> None:
    try:
        with open(log_path(), "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [supervisor {os.getpid()}] {msg}\n")
    except OSError:
        pass


def child_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--child"]
    run_pyw = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "run.pyw")
    return [sys.executable, run_pyw, "--child"]


def run(cmd: list[str] | None = None, mutex_name: str = "Local\\LiveDictSupervisor") -> int:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, mutex_name)
    if ctypes.get_last_error() == 183:            # ERROR_ALREADY_EXISTS: a supervisor is already running
        return 0
    cmd = cmd or child_command()
    env = dict(os.environ, LIVEDICT_SUPERVISED="1")
    crashes: list[float] = []
    restarted = False
    log("started")
    try:
        while True:
            args = cmd + (["--restarted"] if restarted else [])
            try:
                code = subprocess.Popen(args, env=env).wait()
            except OSError as e:
                log(f"cannot start the dictionary: {e}")
                return 1
            if code == EXIT_QUIT:
                log("dictionary quit normally")
                return 0
            restarted = True                       # the next child waits for the old one's lock
            if code == EXIT_RESTART:
                log("restart requested")
                continue
            now = time.time()
            crashes = [t for t in crashes if now - t < CRASH_WINDOW] + [now]
            log(f"dictionary exited unexpectedly (code {code}); crash {len(crashes)} in the last 10 min")
            if len(crashes) >= MAX_CRASHES:
                log("too many crashes - giving up; see the traceback above")
                return 1
            time.sleep(min(60, 2 ** len(crashes)))
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))
