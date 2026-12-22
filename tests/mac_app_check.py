"""macOS only: use the installed LiveDict the way a person does (real mouse clicks and key presses).

    .venv/bin/python tests/mac_app_check.py [folder for screenshots]

Meant for GitHub's macOS runners, after tools/install_mac.sh with the fixture dictionary; it stops any LiveDict that
is running. The shell it runs in needs the Accessibility permission. Checks: opening LiveDict.app, opening it again,
which app macOS asks the permission for, Ctrl+Option+D, and double-clicking a word in TextEdit and in a Chrome page.
"""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import Quartz  # noqa: E402
from AppKit import NSRunningApplication  # noqa: E402
from ApplicationServices import (AXUIElementCopyParameterizedAttributeValue, AXUIElementCreateApplication,  # noqa: E402
                                 AXValueCreate, AXValueGetValue, kAXValueCFRangeType, kAXValueCGRectType)
from CoreFoundation import CFRangeMake  # noqa: E402

from livedict import mac_util  # noqa: E402
from livedict import selection_mac as S  # noqa: E402
from livedict.autostart import mac_app_path  # noqa: E402
from livedict.cache import default_dir  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="livedict-shots-")
os.makedirs(OUT, exist_ok=True)
APP = mac_app_path()
APP_LOG = os.path.join(default_dir(), "livedict.log")
TMP = tempfile.mkdtemp(prefix="livedict-app-")
CTRL_ALT = Quartz.kCGEventFlagMaskControl | Quartz.kCGEventFlagMaskAlternate
T0 = time.time()
results = []


def info(msg):
    print(f"   [{time.time() - T0:6.1f}s] {msg}", flush=True)


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""), flush=True)


def sh(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return "timed out"


def wait(fn, seconds):
    end = time.time() + seconds
    while True:
        value = fn()
        if value or time.time() > end:
            return value
        time.sleep(0.25)


def shot(name):
    sh(f"screencapture -x '{OUT}/{name}.png'")


def dictionary_pids():
    return [int(x) for x in sh("pgrep -f 'run.pyw --child'").split() if x.isdigit()]


def windows(pid):
    found = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID)
    return [w["kCGWindowBounds"] for w in found if int(w["kCGWindowOwnerPID"]) == pid]


def popup():
    return [b for pid in dictionary_pids() for b in windows(pid) if b["Width"] > 400 and b["Height"] > 80]


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def looked_up(word, data_dir):
    try:
        with sqlite3.connect(os.path.join(data_dir, "history.db")) as db:
            return db.execute("SELECT count FROM history WHERE word = ?", (word,)).fetchone()
    except sqlite3.Error:
        return None


def click(x, y, times):
    for i in range(1, times + 1):
        for kind in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
            ev = Quartz.CGEventCreateMouseEvent(None, kind, (x, y), Quartz.kCGMouseButtonLeft)
            Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGMouseEventClickState, i)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
            time.sleep(0.04)


def press(keycode, flags):
    for down in (True, False):
        ev = Quartz.CGEventCreateKeyboardEvent(None, keycode, down)
        Quartz.CGEventSetFlags(ev, flags)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
        time.sleep(0.05)


def running(bundle, seconds):
    apps = wait(lambda: NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle), seconds)
    return apps[0] if apps else None


def stop_livedict():
    sh("pkill -f run.pyw")
    wait(lambda: not dictionary_pids(), 10)


def installed_app():
    stop_livedict()
    before = read(APP_LOG).count("Accessibility permission =")
    info("open: " + (sh(f"open -g -a '{APP}' --args --background", 60) or "ok"))
    ready = wait(lambda: read(APP_LOG).count("Accessibility permission =") > before, 120)
    info("startup finished" if ready else "still starting; log:\n" + read(APP_LOG)[-1500:])
    time.sleep(2)
    check("LiveDict.app starts the dictionary quietly (autostart)", ready and not popup(), f"windows={len(popup())}")
    info(sh("ps -axo pid,ppid,command | grep -i 'run.pyw\\|LiveDict.app' | grep -v grep"))
    shot("1_permission")
    sh(f"open -a '{APP}'", 60)
    check("opening LiveDict.app again shows the window", wait(popup, 15))
    shot("2_opened_again")
    asked = sh("log show --last 3m --info --debug --style compact --predicate 'subsystem == \"com.apple.TCC\"' "
               "| grep -i 'accessib\\|AttributionChain' | grep -i livedict | tail -4", 120)
    check("macOS asks the Accessibility permission for LiveDict", "com.github.livedict" in asked, asked[:700])
    stop_livedict()
    gone = wait(lambda: not NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.github.livedict")
                and not sh("pgrep -f LiveDict.app/Contents/MacOS"), 20)
    check("LiveDict.app quits after the dictionary quits", gone)


def start_from_shell():
    env = dict(os.environ, LIVEDICT_DATA_DIR=TMP)
    subprocess.Popen([sys.executable, os.path.join(ROOT, "run.pyw")], stdin=subprocess.DEVNULL, env=env)
    log = os.path.join(TMP, "livedict.log")
    ok = wait(lambda: "Accessibility permission = True" in read(log), 60)
    time.sleep(2)
    return ok


def shortcut():
    check("dictionary runs with the Accessibility permission", start_from_shell())
    press(2, CTRL_ALT)
    check("Ctrl+Option+D shows the window", wait(popup, 5))
    shot("3_shortcut")
    press(2, CTRL_ALT)
    check("Ctrl+Option+D hides it again", wait(lambda: not popup(), 5))


def textedit():
    path = os.path.join(TMP, "livedict_check.txt")
    with open(path, "w") as f:
        f.write("The robot follows an ephemeral trajectory in real time.\n" * 5)
    sh(f"open -a TextEdit '{path}'")
    app = running("com.apple.TextEdit", 60)
    pid = int(app.processIdentifier())
    area = wait(lambda: S._ax(AXUIElementCreateApplication(pid), "AXFocusedUIElement"), 30)
    time.sleep(2)
    _, value = AXUIElementCopyParameterizedAttributeValue(
        area, "AXBoundsForRange", AXValueCreate(kAXValueCFRangeType, CFRangeMake(21, 9)), None)
    _, r = AXValueGetValue(value, kAXValueCGRectType, None)
    click(r.origin.x + r.size.width / 2, r.origin.y + r.size.height / 2, 2)
    ok = wait(lambda: looked_up("ephemeral", TMP), 8)
    check("double-clicking a word in TextEdit looks it up", ok and wait(popup, 3))
    time.sleep(1)
    shot("4_textedit")
    sh("killall TextEdit")


def chrome():
    exe = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if not os.path.exists(exe):
        print("SKIP  Chrome is not installed")
        return
    page = os.path.join(TMP, "page.html")
    body = "This work proposes a new <b id=w>paradigm</b> for <a href='#'>robot</a> navigation in <i>unknown</i> homes."
    with open(page, "w") as f:
        f.write("<title>A New Way to Navigate</title>" + "<div>" * 12 +
                f"<p style='font:20px serif;margin:20px'>{body}</p>"
                + "</div>" * 12 + "<script>onload=()=>{const r=document.getElementById('w').getBoundingClientRect();"
                "document.title+=' @'+Math.round(r.x+r.width/2)+','+Math.round(r.y+r.height/2+outerHeight-innerHeight)}</script>")
    subprocess.Popen([exe, f"--user-data-dir={TMP}/chrome", "--no-first-run", "--no-default-browser-check", page],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pid = int(running("com.google.Chrome", 60).processIdentifier())
    win = wait(lambda: [b for b in windows(pid) if b["Height"] > 300], 40)
    time.sleep(6)
    title = str(S._ax(S._ax(AXUIElementCreateApplication(pid), "AXFocusedWindow")
                      or S._ax(AXUIElementCreateApplication(pid), "AXMainWindow"), "AXTitle") or "")
    info(f"window title: {title!r}")
    x, y = (int(v) for v in title.split("@")[1].split(" ")[0].split(","))
    x, y = win[0]["X"] + x, win[0]["Y"] + y
    click(x, y, 2)                                         # the first double-click ever in this Chrome
    check("double-clicking a word in a Chrome page looks it up", wait(lambda: looked_up("paradigm", TMP), 8))
    time.sleep(1)
    shot("5_chrome")
    text, para = S.read_selection(pid, (x, y), with_context=True)
    check("reads the double-clicked word in a Chrome page", text.strip() == "paradigm", repr(text))
    check("reads the paragraph around it", "a new paradigm for robot navigation in unknown homes" in para, repr(para[:110]))
    sh("killall 'Google Chrome'")


info(f"macOS {sh('sw_vers -productVersion')}, this shell has the Accessibility permission: {mac_util.is_trusted()}")
for section in (installed_app, shortcut, textedit, chrome):
    print(f"--- {section.__name__}", flush=True)
    try:
        section()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        check(section.__name__, False, "error above")
stop_livedict()
print("log of the dictionary:\n" + read(os.path.join(TMP, "livedict.log"))[-1500:])
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed" + (f"; failed: {failed}" if failed else ""))
sys.exit(1 if failed else 0)
