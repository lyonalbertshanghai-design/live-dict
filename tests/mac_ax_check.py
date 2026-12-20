"""macOS only: read selections in other apps for real (TextEdit, and Chrome if installed).

    python3 tests/mac_ax_check.py

Needs the Accessibility permission for the process that runs it (GitHub's macOS runners have it). Opens TextEdit
(and Chrome), selects text through the Accessibility API / the keyboard, and checks that LiveDict reads it,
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

from AppKit import NSRunningApplication  # noqa: E402
from ApplicationServices import (AXUIElementCreateApplication, AXUIElementSetAttributeValue,  # noqa: E402
                                 AXValueCreate, kAXValueCFRangeType)
from CoreFoundation import CFRangeMake  # noqa: E402
from PySide6.QtCore import QCoreApplication  # noqa: E402

from livedict import mac_util  # noqa: E402
from livedict import selection_mac as S  # noqa: E402

TEXT = "The robot follows an ephemeral trajectory in real time."
TMPDIR = os.environ.get("RUNNER_TEMP") or "/tmp"
KEY_A = 0
T0 = time.time()
results = []


def log(msg):
    print(f"   [{time.time() - T0:6.1f}s] {msg}", flush=True)


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""), flush=True)


class StepTimeout(Exception):
    pass


def _alarm(*_):
    raise StepTimeout()


signal.signal(signal.SIGALRM, _alarm)       # one hanging step must not block the whole run


def key_cmd(keycode):
    """Cmd+<key> as a synthetic key event (needs only the Accessibility permission; AppleScript would need a
    separate Automation permission that CI cannot grant)."""
    import Quartz
    for down in (True, False):
        ev = Quartz.CGEventCreateKeyboardEvent(None, keycode, down)
        Quartz.CGEventSetFlags(ev, Quartz.kCGEventFlagMaskCommand)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
        time.sleep(0.05)


def running(bundle, seconds):
    """Wait until an app with this bundle id is running; returns its NSRunningApplication."""
    end = time.time() + seconds
    while time.time() < end:
        apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle)
        if apps and apps.count():
            return apps[0]
        time.sleep(0.5)
    return None


def bring_front(nsapp, bundle, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        nsapp.activateWithOptions_(1 << 1)          # NSApplicationActivateIgnoringOtherApps
        time.sleep(0.5)
        front = mac_util.frontmost_app()
        if front and front.bundle == bundle.lower():
            return True
    return False


def focused_element(pid, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        el = S._ax(AXUIElementCreateApplication(pid), "AXFocusedUIElement")
        if el is not None:
            return el
        time.sleep(0.5)
    return None


def select_range(el, start, length):
    return AXUIElementSetAttributeValue(el, "AXSelectedTextRange",
                                        AXValueCreate(kAXValueCFRangeType, CFRangeMake(start, length)))


qapp = QCoreApplication([])
check("Accessibility permission", mac_util.is_trusted())

# ---------- TextEdit ----------
signal.alarm(150)
try:
    txt = os.path.join(TMPDIR, "livedict_ax.txt")
    with open(txt, "w") as f:
        f.write(TEXT)
    subprocess.run(["open", "-a", "TextEdit", txt])
    te = running("com.apple.TextEdit", 60)
    check("TextEdit started", te is not None)
    pid = int(te.processIdentifier())
    log("TextEdit running")
    area = focused_element(pid)
    log(f"text area found: {area is not None}")

    err = select_range(area, 0, len(TEXT))
    time.sleep(0.5)
    sel, _ = S.read_selection(pid)
    check("read a whole-text selection in TextEdit", sel.strip() == TEXT, f"err={err} sel={sel[:40]!r}")

    front = bring_front(te, "com.apple.TextEdit")
    log(f"TextEdit in front: {front}")
    start = TEXT.index("ephemeral")
    err = select_range(area, start, len("ephemeral"))
    sel = para = ""
    for _ in range(6):                         # the app applies the new selection a moment later
        time.sleep(0.5)
        sel, para = S.read_selection(pid, with_context=True)
        if sel == "ephemeral":
            break
    check("read one selected word + paragraph context", sel == "ephemeral" and TEXT in para,
          f"err={err} sel={sel!r} para={para[:40]!r}")
    check("window title of the front window", S.foreground_title() == "livedict_ax.txt", repr(S.foreground_title()))

    # simulated Cmd+C (the fallback for apps without Accessibility support)
    subprocess.run(["pbcopy"], input="before", text=True)
    seq = S.SelectionWatcher.clipboard_seq()
    S.SelectionWatcher.send_ctrl_c()
    time.sleep(1)
    clip = subprocess.run(["pbpaste"], capture_output=True, text=True).stdout
    check("simulated Cmd+C copies the selection", S.SelectionWatcher.clipboard_seq() != seq and clip == "ephemeral",
          repr(clip))

    # a full double-click job through the real SelectionWatcher (finds the front app itself)
    w = S.SelectionWatcher()
    got = []
    w.selected.connect(lambda text, p, title: got.append((text, p[:20], title)))
    w._run_job(os.getpid(), "dbl", 0.0, 0.0)
    qapp.processEvents()
    check("double-click job emits word, context and title",
          got and got[0][0] == "ephemeral" and got[0][2] == "livedict_ax.txt", str(got[:1]))
except StepTimeout:
    check("TextEdit steps", False, "timed out")
finally:
    signal.alarm(0)
    subprocess.run(["killall", "TextEdit"], capture_output=True)

# ---------- Chrome (web content needs AXManualAccessibility) ----------
# Informational only: CI cannot bring Chrome to the front (macOS refuses activation requests from background
# processes), so the page selects its own text on load and we read at the window's position, as a double-click
# would. A failure here is reported but does not fail the run.
chrome = "/Applications/Google Chrome.app"
if os.path.isdir(chrome):
    signal.alarm(150)
    try:
        page = os.path.join(TMPDIR, "livedict_ax.html")
        with open(page, "w") as f:
            f.write(f"<title>LiveDict AX test</title><p id=p style='font:20px serif;margin:20px'>{TEXT}</p>"
                    "<script>onload=()=>{const r=document.createRange();r.selectNodeContents(p);"
                    "getSelection().removeAllRanges();getSelection().addRange(r);}</script>")
        profile = os.path.join(TMPDIR, "chrome-profile")
        subprocess.Popen([os.path.join(chrome, "Contents", "MacOS", "Google Chrome"), f"--user-data-dir={profile}",
                          "--no-first-run", "--no-default-browser-check", "--disable-sync", page],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cr = running("com.google.Chrome", 60)
        cpid = int(cr.processIdentifier())
        log(f"chrome running: {cr is not None}")
        import Quartz
        point = None
        for _ in range(20):                    # wait for the browser window and take a point inside the page text
            wins = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID)
            mine = [w for w in wins if int(w.get("kCGWindowOwnerPID", -1)) == cpid and int(w.get("kCGWindowLayer", 1)) == 0
                    and w["kCGWindowBounds"]["Height"] > 200]
            if mine:
                bnd = mine[0]["kCGWindowBounds"]
                point = (bnd["X"] + 60, bnd["Y"] + bnd["Height"] - (bnd["Height"] - 130))
                break
            time.sleep(1)
        log(f"window point: {point}")
        time.sleep(3)
        sel = ""
        for i in range(10):                    # Chromium builds its accessibility tree after the first request
            sel, _ = S.read_selection(cpid, point)
            log(f"read attempt {i + 1}: {sel[:30]!r}")
            if sel.strip():
                break
            time.sleep(1.5)
        print(f"INFO  Chrome web page selection: {'read OK' if TEXT in sel else 'not read'} ({sel[:60]!r})")
    except StepTimeout:
        print("INFO  Chrome web page selection: timed out")
    finally:
        signal.alarm(0)
        subprocess.run(["killall", "Google Chrome"], capture_output=True)
else:
    print("SKIP  Chrome not installed")

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
