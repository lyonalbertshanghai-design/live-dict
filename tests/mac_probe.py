"""Temporary diagnostics for the macOS port (branch mac-check only)."""
import os, subprocess, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import Quartz
from AppKit import NSRunningApplication, NSWorkspace
from ApplicationServices import *
from CoreFoundation import CFRangeMake
from livedict import mac_util, selection_mac as S

OUT = os.path.join(ROOT, "probe-out"); os.makedirs(OUT, exist_ok=True)
APP = os.path.expanduser("~/Applications/LiveDict.app")
LOG = os.path.expanduser("~/Library/Application Support/LiveDict/livedict.log")
T0 = time.time()

def p(*a): print(f"[{time.time()-T0:6.1f}s]", *a, flush=True)
def sh(c, t=60):
    try:
        r = subprocess.run(c, shell=True, capture_output=True, text=True, timeout=t)
        return (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return "TIMEOUT"
def pids(): return [int(x) for x in sh("pgrep -f 'run.pyw --child'").split() if x.isdigit()]
def windows(pid):
    ws = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID)
    return [(int(w["kCGWindowLayer"]), int(w["kCGWindowBounds"]["X"]), int(w["kCGWindowBounds"]["Y"]),
             int(w["kCGWindowBounds"]["Width"]), int(w["kCGWindowBounds"]["Height"]))
            for w in ws if int(w["kCGWindowOwnerPID"]) == pid]
def popup(): return [w for q in pids() for w in windows(q) if w[3] > 400]
def wait(f, s):
    e = time.time() + s
    while time.time() < e:
        v = f()
        if v: return v
        time.sleep(0.3)
    return f()
def shot(n): p("shot", n, sh(f"screencapture -x '{OUT}/{n}.png'"))
def click(x, y, n):
    for i in range(1, n + 1):
        for t in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
            ev = Quartz.CGEventCreateMouseEvent(None, t, (x, y), Quartz.kCGMouseButtonLeft)
            Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGMouseEventClickState, i)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev); time.sleep(0.04)
def combo(code, flags):
    for d in (True, False):
        ev = Quartz.CGEventCreateKeyboardEvent(None, code, d); Quartz.CGEventSetFlags(ev, flags)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev); time.sleep(0.05)
CTRL_ALT = Quartz.kCGEventFlagMaskControl | Quartz.kCGEventFlagMaskAlternate
def stop():
    sh("pkill -f run.pyw"); sh("pkill -f LiveDict.app/Contents/MacOS"); time.sleep(2)

def section(name, f):
    print(f"\n===== {name} =====", flush=True)
    try: f()
    except Exception as e:
        import traceback; traceback.print_exc()

def app_bundle():
    p("bundle:", sh(f"find '{APP}' -type f | xargs ls -la; codesign -dv '{APP}' 2>&1 | head -5"))
    p("open background:", sh(f"open -g -a '{APP}' --args --background", 40))
    p("child pids:", wait(pids, 30)); time.sleep(4)
    p("processes:", sh("ps -axo pid,ppid,command | grep -i 'run.pyw\\|LiveDict' | grep -v grep"))
    p("popup in background mode (want none):", popup())
    p("open again:", sh(f"open -a '{APP}'", 40))
    p("popup after opening again (want one):", wait(popup, 8))
    p("processes:", sh("ps -axo pid,ppid,command | grep -i 'run.pyw\\|LiveDict' | grep -v grep"))
    shot("1_app")
    for db in ("/Library/Application Support/com.apple.TCC/TCC.db", os.path.expanduser("~/Library/Application Support/com.apple.TCC/TCC.db")):
        p("TCC", db.split("/")[1], sh(f"sudo sqlite3 '{db}' \"select service,client,client_type,auth_value from access where service like '%Accessib%' or client like '%ivedict%' or client like '%ython%'\""))
    p("log:", sh(f"tail -20 '{LOG}'"))
    stop()

def end_to_end():
    subprocess.Popen([sys.executable, os.path.join(ROOT, "run.pyw")], stdin=subprocess.DEVNULL)
    p("child pids:", wait(pids, 30)); time.sleep(4)
    combo(2, CTRL_ALT); p("popup after ctrl-opt-D (want one):", wait(popup, 5)); shot("2_hotkey")
    combo(2, CTRL_ALT); time.sleep(1.5); p("popup after second ctrl-opt-D (want none):", popup())
    txt = "/tmp/livedict_probe.txt"; open(txt, "w").write("The robot follows an ephemeral trajectory in real time.\n" * 5)
    sh(f"open -a TextEdit {txt}")
    te = wait(lambda: NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.apple.TextEdit"), 30)[0]
    te.activateWithOptions_(2); time.sleep(4)
    pid = int(te.processIdentifier())
    el = S._ax(AXUIElementCreateApplication(pid), "AXFocusedUIElement")
    p("focused:", el is not None, "front:", (mac_util.frontmost_app() or S).__class__.__name__, getattr(mac_util.frontmost_app(), "bundle", None))
    err, rect = AXUIElementCopyParameterizedAttributeValue(el, "AXBoundsForRange", AXValueCreate(kAXValueCFRangeType, CFRangeMake(21, 9)), None)
    ok, r = AXValueGetValue(rect, kAXValueCGRectType, None)
    x, y = r.origin.x + r.size.width / 2, r.origin.y + r.size.height / 2
    p("word at", x, y)
    click(x, y, 2); time.sleep(0.5)
    p("selection now:", S.read_selection(pid))
    p("popup after a real double-click (want one):", wait(popup, 5)); time.sleep(1); shot("3_doubleclick")
    combo(17, CTRL_ALT); time.sleep(3); p("popup after ctrl-opt-T:", popup()); shot("4_translate")
    p("log:", sh(f"tail -20 '{LOG}'"))
    sh("killall TextEdit"); stop()

def chrome():
    exe = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    page = "/tmp/livedict_probe.html"
    open(page, "w").write("<title>AX</title><p id=p style='font:20px serif;margin:20px'>The robot follows an ephemeral trajectory.</p>"
        "<script>onload=()=>{const r=document.createRange();r.selectNodeContents(p);getSelection().removeAllRanges();getSelection().addRange(r);}</script>")
    subprocess.Popen([exe, "--user-data-dir=/tmp/probe-chrome", "--no-first-run", "--no-default-browser-check", page], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    a = wait(lambda: NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.google.Chrome"), 30)[0]
    pid = int(a.processIdentifier()); time.sleep(8); shot("5_chrome")
    app = AXUIElementCreateApplication(pid); AXUIElementSetMessagingTimeout(app, 3)
    def dump(el, d=0, n=[0]):
        if el is None or d > 14 or n[0] > 60: return None
        n[0] += 1
        role = S._ax(el, "AXRole"); found = el if role == "AXWebArea" else None
        for c in (S._ax(el, "AXChildren") or []):
            found = found or dump(c, d + 1, n)
        return found
    for attr in ("AXManualAccessibility", "AXEnhancedUserInterface"):
        err = AXUIElementSetAttributeValue(app, attr, True); time.sleep(3)
        win = (S._ax(app, "AXWindows") or [None])[0]
        web = dump(win, 0, [0])
        p(attr, "err", err, "web area:", web is not None, "focused:", S._ax(app, "AXFocusedUIElement") is not None)
        if web is not None:
            e, names = AXUIElementCopyAttributeNames(web, None); p("attrs:", list(names))
            e, pn = AXUIElementCopyParameterizedAttributeNames(web, None); p("param attrs:", list(pn or []))
            p("AXSelectedText:", repr(S._ax(web, "AXSelectedText")))
            m = S._ax(web, "AXSelectedTextMarkerRange"); p("marker range:", m is not None)
            if m is not None:
                p("string for marker range:", AXUIElementCopyParameterizedAttributeValue(web, "AXStringForTextMarkerRange", m, None))
    wins = windows(pid); p("chrome windows:", wins)
    big = [w for w in wins if w[4] > 200]
    if big:
        l, x, y, w, h = big[0]; p("read_selection at point:", S.read_selection(pid, (x + 80, y + 140)))
        click(x + 230, y + 140, 2); time.sleep(1); shot("6_chrome_dbl"); p("front:", mac_util.frontmost_app().bundle, "after real double-click:", S.read_selection(pid, (x + 230, y + 140), with_context=True))
    sh("killall 'Google Chrome'")

p("trusted:", mac_util.is_trusted(), sh("sw_vers -productVersion; csrutil status"))
section("app bundle", app_bundle)
section("end to end", end_to_end)
section("chrome", chrome)
