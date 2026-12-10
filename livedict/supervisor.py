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

SHOW_PIPE = r"\\.\pipe\LiveDict.show"     # QLocalServer("LiveDict.show") in the dictionary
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


def in_job_object() -> bool:
    """Is this process inside a Windows job object? Terminals, IDEs and tool shells often run their children
    in one and kill the whole job when they close - which would silently take LiveDict down with them."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    result = ctypes.c_int(0)
    if not kernel32.IsProcessInJob(ctypes.c_void_p(-1), None, ctypes.byref(result)):   # -1 = this process
        return False
    return bool(result.value)


def detach_from_job(argv: list[str]) -> bool:
    """Relaunch this script outside the current job object; True if the copy started (then this one exits)."""
    if os.environ.get("LIVEDICT_DETACHED") or not in_job_object():
        return False
    CREATE_BREAKAWAY_FROM_JOB, DETACHED_PROCESS = 0x01000000, 0x00000008
    try:
        subprocess.Popen([sys.executable] + argv, env=dict(os.environ, LIVEDICT_DETACHED="1"),
                         creationflags=CREATE_BREAKAWAY_FROM_JOB | DETACHED_PROCESS, close_fds=True)
    except OSError as e:                          # the job does not allow breaking away: keep running here
        log(f"cannot leave the job object ({e}); LiveDict will stop when its parent closes")
        return False
    return True


def notify_show() -> bool:
    """Ask the running dictionary to show its window (used when LiveDict is launched again)."""
    try:
        ctypes.windll.user32.AllowSetForegroundWindow(-1)   # ASFW_ANY: let the dictionary come to the front
    except OSError:
        pass
    try:
        with open(SHOW_PIPE, "wb", buffering=0) as f:
            f.write(b"show\n")
        return True
    except OSError:
        return False


def run(cmd: list[str] | None = None, mutex_name: str = "Local\\LiveDictSupervisor", show: bool = False) -> int:
    """show=True (launched from the shortcut): show the window once the dictionary is up, or right away if it
    is already running."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, mutex_name)
    if ctypes.get_last_error() == 183:            # ERROR_ALREADY_EXISTS: a supervisor is already running
        if show:
            notify_show()
        return 0
    cmd = cmd or child_command()
    env = dict(os.environ, LIVEDICT_SUPERVISED="1")
    crashes: list[float] = []
    restarted = False
    log("started")
    try:
        while True:
            args = cmd + (["--restarted"] if restarted else []) + (["--show"] if show and not restarted else [])
            try:
                child = subprocess.Popen(args, env=env)
                if show and not restarted:
                    try:                                  # pass our foreground right on, so its window can come forward
                        ctypes.windll.user32.AllowSetForegroundWindow(child.pid)
                    except OSError:
                        pass
                code = child.wait()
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
