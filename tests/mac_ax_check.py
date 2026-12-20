"""macOS only: read selections in other apps for real (TextEdit, and Chrome if installed).

    python3 tests/mac_ax_check.py

Needs the Accessibility permission for the process that runs it (GitHub's macOS runners have it). Opens TextEdit
(and Chrome), selects text with the keyboard / the Accessibility API, and checks that LiveDict reads it,
including the paragraph context, the simulated Cmd+C fallback and a full double-click job.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtCore import QCoreApplication  # noqa: E402

from livedict import mac_util  # noqa: E402
from livedict import selection_mac as S  # noqa: E402

TEXT = "The robot follows an ephemeral trajectory in real time."
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""), flush=True)


def key_cmd(keycode):
    """Press Cmd+<key> with a synthetic key event (needs only the Accessibility permission; AppleScript would
    need a separate Automation permission that CI cannot grant)."""
    import Quartz
    for down in (True, False):
        ev = Quartz.CGEventCreateKeyboardEvent(None, keycode, down)
        Quartz.CGEventSetFlags(ev, Quartz.kCGEventFlagMaskCommand)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
        time.sleep(0.05)


KEY_A = 0
TMPDIR = os.environ.get("RUNNER_TEMP") or "/tmp"


def wait_front(bundle, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        app = mac_util.frontmost_app()
        if app and app.bundle == bundle:
            return app
        time.sleep(0.3)
    return mac_util.frontmost_app()


class StepTimeout(Exception):
    pass


def _alarm(*_):
    raise StepTimeout()


signal.signal(signal.SIGALRM, _alarm)       # one hanging step must not block the whole run

qapp = QCoreApplication([])
check("Accessibility permission", mac_util.is_trusted())

# ---------- TextEdit ----------
txt = os.path.join(TMPDIR, "livedict_ax.txt")
with open(txt, "w") as f:
    f.write(TEXT)
subprocess.run(["open", "-a", "TextEdit", txt])
app = wait_front("com.apple.textedit", 20)
check("TextEdit is frontmost", app is not None and app.bundle == "com.apple.textedit", app and app.bundle)
time.sleep(2)
key_cmd(KEY_A)
time.sleep(1)
sel, para = S.read_selection(app.pid, with_context=True)
check("read select-all in TextEdit", sel.strip() == TEXT, repr(sel[:60]))
check("window title", bool(S.foreground_title()), repr(S.foreground_title()))

# select one word through the Accessibility API, like a double-click would
from ApplicationServices import AXUIElementCreateApplication, AXUIElementSetAttributeValue, AXValueCreate  # noqa: E402
from ApplicationServices import kAXValueCFRangeType  # noqa: E402
from CoreFoundation import CFRangeMake  # noqa: E402
focused = S._ax(AXUIElementCreateApplication(app.pid), "AXFocusedUIElement")
start = TEXT.index("ephemeral")
err = AXUIElementSetAttributeValue(focused, "AXSelectedTextRange",
                                   AXValueCreate(kAXValueCFRangeType, CFRangeMake(start, len("ephemeral"))))
time.sleep(0.5)
sel, para = S.read_selection(app.pid, with_context=True)
check("read one selected word + paragraph context", sel == "ephemeral" and TEXT in para,
      f"err={err} sel={sel!r} para={para[:40]!r}")

# simulated Cmd+C (the fallback for apps without Accessibility support)
subprocess.run(["pbcopy"], input="before", text=True)
seq = S.SelectionWatcher.clipboard_seq()
S.SelectionWatcher.send_ctrl_c()
time.sleep(0.8)
clip = subprocess.run(["pbpaste"], capture_output=True, text=True).stdout
check("simulated Cmd+C copies the selection", S.SelectionWatcher.clipboard_seq() != seq and clip == "ephemeral",
      repr(clip))

# a full double-click job through the real SelectionWatcher
w = S.SelectionWatcher()
got = []
w.selected.connect(lambda text, p, title: got.append((text, title)))
w._run_job(os.getpid(), "dbl", 0.0, 0.0)
qapp.processEvents()
check("double-click job emits the word", got and got[0][0] == "ephemeral", str(got[:1]))
subprocess.run(["killall", "TextEdit"])

# ---------- Chrome (web content needs AXManualAccessibility) ----------
chrome = "/Applications/Google Chrome.app"
signal.alarm(90)
try:
  if os.path.isdir(chrome):
      page = os.path.join(TMPDIR, "livedict_ax.html")
      with open(page, "w") as f:
          f.write(f"<title>LiveDict AX test</title><p>{TEXT}</p>")
      subprocess.run(["open", "-a", chrome, "--args", "--no-first-run", "--no-default-browser-check", page])
      app = wait_front("com.google.chrome", 25)
      time.sleep(4)
      key_cmd(KEY_A)
      time.sleep(1)
      sel = ""
      for _ in range(5):                         # Chromium builds its accessibility tree after the first request
          sel, _ = S.read_selection(app.pid)
          if sel.strip():
              break
          time.sleep(1)
      check("read selection in a Chrome web page", TEXT in sel, repr(sel[:60]))
      subprocess.run(["killall", "Google Chrome"])
  else:
      print("SKIP  Chrome not installed")
except StepTimeout:
    check("read selection in a Chrome web page", False, "timed out after 90 s")
finally:
    signal.alarm(0)
    subprocess.run(["killall", "Google Chrome"], capture_output=True)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
