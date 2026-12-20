"""Watchdog that keeps LiveDict running: starts the dictionary as a child process and restarts it if it
exits unexpectedly. Started by run.pyw (and therefore by autostart and the shortcuts).

- Exit code 0 means the user chose Quit (or another instance is already running): stop.
- Exit code 3 means "restart me now" (e.g. after switching the interface language).
- Anything else is a crash: restart after a short, growing delay; give up after 8 crashes in 10 minutes
  so a broken install doesn't spin forever.
- Startup errors that happen before the dictionary's own log is set up are logged by run.pyw.
Uses only the standard library, so it costs a few MB of memory. Works on Windows and macOS.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time

from .cache import default_dir

IS_WIN = sys.platform == "win32"
SHOW_NAME = "LiveDict.show"               # QLocalServer name in the dictionary
EXIT_QUIT = 0
EXIT_RESTART = 3
MAX_CRASHES, CRASH_WINDOW = 8, 600     # 8 次 ≈ 3 分钟内重试完（间隔 2、4、8… 最多 60 秒）


def log_path() -> str:
    return os.path.join(default_dir(), "livedict.log")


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


# ---------------- 脱离启动它的终端 ----------------
def in_job_object() -> bool:
    """Windows: is this process inside a job object? Terminals, IDEs and tool shells often run their children
    in one and kill the whole job when they close - which would silently take LiveDict down with them."""
    if not IS_WIN:
        return False
    import ctypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    result = ctypes.c_int(0)
    if not kernel32.IsProcessInJob(ctypes.c_void_p(-1), None, ctypes.byref(result)):   # -1 = this process
        return False
    return bool(result.value)


def detach_from_job(argv: list[str]) -> bool:
    """Relaunch this script detached from whatever started it; True if the copy started (then this one exits).
    Windows: leave the job object. macOS: started from a terminal -> new session, so closing the terminal window
    (SIGHUP) does not stop LiveDict."""
    if os.environ.get("LIVEDICT_DETACHED"):
        return False
    env = dict(os.environ, LIVEDICT_DETACHED="1")
    if IS_WIN:
        if not in_job_object():
            return False
        CREATE_BREAKAWAY_FROM_JOB, DETACHED_PROCESS = 0x01000000, 0x00000008
        try:
            subprocess.Popen([sys.executable] + argv, env=env, close_fds=True,
                             creationflags=CREATE_BREAKAWAY_FROM_JOB | DETACHED_PROCESS)
        except OSError as e:                      # the job does not allow breaking away: keep running here
            log(f"cannot leave the job object ({e}); LiveDict will stop when its parent closes")
            return False
        return True
    try:
        from_terminal = os.isatty(0)
    except OSError:
        from_terminal = False
    if not from_terminal:
        return False
    subprocess.Popen([sys.executable] + argv, env=env, start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    return True


# ---------------- 再次打开时显示窗口 ----------------
def _allow_foreground(pid: int = -1) -> None:
    if IS_WIN:
        import ctypes
        try:
            ctypes.windll.user32.AllowSetForegroundWindow(pid)   # -1 = ASFW_ANY
        except OSError:
            pass


def notify_show(name: str = SHOW_NAME) -> bool:
    """Ask the running dictionary to show its window (used when LiveDict is launched again)."""
    _allow_foreground()
    try:
        if IS_WIN:
            with open(r"\\.\pipe" + "\\" + name, "wb", buffering=0) as f:
                f.write(b"show\n")
        else:
            import socket                         # QLocalServer on macOS/Linux: a Unix socket in $TMPDIR
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(2)
                s.connect(os.path.join(tempfile.gettempdir(), name))
                s.sendall(b"show\n")
        return True
    except OSError:
        return False


# ---------------- 单实例 ----------------
class _SingleInstance:
    """Windows: a named mutex. macOS/Linux: an exclusive lock on a file (released when the process ends)."""

    def __init__(self, name: str):
        self._handle = None
        self.acquired = False
        if IS_WIN:
            import ctypes
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            self._handle = kernel32.CreateMutexW(None, False, name)
            self.acquired = ctypes.get_last_error() != 183          # ERROR_ALREADY_EXISTS
            self._kernel32 = kernel32
        else:
            import fcntl
            path = os.path.join(default_dir(), re.sub(r"[^A-Za-z0-9_.-]", "_", name) + ".lock")
            self._handle = open(path, "w")
            try:
                fcntl.flock(self._handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.acquired = True
            except OSError:
                self.acquired = False

    def release(self):
        if self._handle is None:
            return
        if IS_WIN:
            import ctypes
            self._kernel32.CloseHandle(ctypes.c_void_p(self._handle))
        else:
            self._handle.close()
        self._handle = None


def run(cmd: list[str] | None = None, mutex_name: str = "Local\\LiveDictSupervisor", show: bool = False) -> int:
    """show=True (launched from the shortcut): show the window once the dictionary is up, or right away if it
    is already running."""
    lock = _SingleInstance(mutex_name)
    if not lock.acquired:                         # a supervisor is already running
        lock.release()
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
                    _allow_foreground(child.pid)  # pass our foreground right on, so its window can come forward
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
        lock.release()
