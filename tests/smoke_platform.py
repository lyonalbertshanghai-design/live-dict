"""Cross-platform smoke test (Windows and macOS, also run by GitHub Actions).

    python tests/smoke_platform.py

Starts the whole dictionary with the real platform code (mouse listening, hotkeys, speech, tray, browser bridge)
under Qt's offscreen platform, on a tiny fixture dictionary, with a mocked AI (no network, no cost), and checks
the parts that do not need a person or OS permissions. Data goes to a temporary folder.
Exit code 0 = all checks passed.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
TMP = tempfile.mkdtemp(prefix="livedict-smoke-")
os.environ["LIVEDICT_DATA_DIR"] = TMP
os.environ["LIVEDICT_AI_MOCK"] = "1"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtNetwork import QLocalServer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import fixture_db  # noqa: E402

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""), flush=True)


def settle(seconds: float = 0.5) -> None:
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


app = QApplication([])
app.setQuitOnLastWindowClosed(False)
if sys.platform == "darwin":
    from livedict.mac_util import make_accessory_app
    make_accessory_app()

db = fixture_db.build(os.path.join(TMP, "dict.db"))
from livedict import app as appmod  # noqa: E402
from livedict import autostart, i18n, supervisor  # noqa: E402
from livedict.selection import SelectionWatcher  # noqa: E402

# 1. the whole app starts with the real platform pieces
ld = appmod.LiveDict(app, db)
ld.ai_on = True
ld.target = "zh-Hans"
ld.dict.wait_ready(10)
settle()
check("app starts", True, f"platform={sys.platform}, accessibility/UIA={ld.selection.uia_ok}, "
                          f"hotkey={ld.hotkey.ok}, voice={ld.speaker.available}")

# 2. offline lookup and lemmatization
ld.show_query("ephemeral")
settle()
check("lookup shows the popup", ld.popup.isVisible() and ld.popup.search.text() == "ephemeral",
      ld.popup.search.text())
res = ld.dict.lookup("paradigms")
check("lemmatization (paradigms → paradigm)", res.entry is not None and res.entry["w"] == "paradigm")
check("spelling suggestion", "paradigm" in ld.dict.lookup("paradigmm").suggestions)

# 3. translation page with the mocked AI
ld.translate_text("Le modèle génère des programmes pour contrôler les robots.")
settle(1.5)
texts = " ".join(w.text() for w in ld.popup.view.findChildren(type(ld.popup.footer)))
check("foreign sentence → AI translation page", "mock Simplified Chinese" in texts, ld.popup.search.text()[:30])

# 4. abbreviation gets an AI explanation with context
calls = []
orig = ld.ai.explain
ld.ai.explain = lambda term, sentence="", target="zh-Hans", title="": calls.append((term, title)) or orig(
    term, sentence, target, title)
ld._handle_selection("SPL", "", "OpenFrontier: Navigation")
settle(0.5)
check("abbreviation explained with document title", calls == [("SPL", "OpenFrontier: Navigation")], str(calls))

# 5. show-window request from a second launch (named pipe on Windows, Unix socket on macOS)
SHOW_TEST = f"LiveDictSmoke{os.getpid()}"         # own name: never reaches a LiveDict that is really running
QLocalServer.removeServer(SHOW_TEST)
server = QLocalServer()
server.listen(SHOW_TEST)
got = []
server.newConnection.connect(lambda: got.append(server.nextPendingConnection()))
sent = []
t = threading.Thread(target=lambda: sent.append(supervisor.notify_show(SHOW_TEST)))
t.start()
for _ in range(100):
    settle(0.05)
    if got and sent:
        break
check("show-window request reaches the running app", bool(got) and sent == [True], f"sent={sent}")
server.close()

# 6. single instance of the watchdog
a = supervisor._SingleInstance("Local\\LiveDictSmokeTest")
b = supervisor._SingleInstance("Local\\LiveDictSmokeTest")
check("single instance lock", a.acquired and not b.acquired)
b.release()
a.release()

# 7. watchdog restart logic with fake children
child = os.path.join(TMP, "child.py")
with open(child, "w") as f:
    f.write("import os, sys\nd = os.environ['LIVEDICT_DATA_DIR']\np = os.path.join(d, 'n.txt')\n"
            "n = int(open(p).read()) if os.path.exists(p) else 0\nopen(p, 'w').write(str(n + 1))\n"
            "codes = [int(c) for c in os.environ['CODES'].split(',')]\nsys.exit(codes[min(n, len(codes) - 1)])\n")
supervisor.time.sleep = lambda s: None
for codes, want_rc, want_starts in (("0", 0, 1), ("3,0", 0, 2), ("1,1,0", 0, 3), ("1", 1, supervisor.MAX_CRASHES)):
    n_file = os.path.join(TMP, "n.txt")
    if os.path.exists(n_file):
        os.remove(n_file)
    os.environ["CODES"] = codes
    rc = supervisor.run([sys.executable, child], "Local\\LiveDictSmokeSup")
    starts = int(open(n_file).read())
    check(f"watchdog with exit codes {codes}", rc == want_rc and starts == want_starts, f"rc={rc} starts={starts}")

# 8. autostart entry (written to a temporary place, then removed)
if sys.platform == "darwin":
    plist = os.path.join(TMP, "test.plist")
    autostart._mac_set_enabled(True, plist)
    on = autostart._mac_is_enabled(plist)
    autostart._mac_set_enabled(False, plist)
    check("autostart LaunchAgent plist", on and not os.path.exists(plist), " ".join(autostart.launch_args()))
elif sys.platform == "win32":
    key = r"Software\LiveDictSmokeTest"
    autostart.set_enabled(True, key=key)
    on = autostart.is_enabled(key=key)
    autostart.set_enabled(False, key=key)
    import winreg
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
    check("autostart registry entry", on and not autostart.is_enabled(key=key))

# 9. small platform helpers
check("clipboard change counter", isinstance(SelectionWatcher.clipboard_seq(), int))
label = i18n.tr("查词…（Ctrl+Alt+D）")
check("shortcut label", ("\u2303\u2325D" in label) if sys.platform == "darwin" else ("Ctrl+Alt+D" in label), label)
ld.show_window()
settle()
check("show_window()", ld.popup.isVisible())

if sys.platform == "darwin":
    # the key from ~/.zshrc arrives after startup: AI must then turn on by itself (unless the user chose)
    from livedict import llm
    os.environ.pop("LIVEDICT_AI_MOCK")
    ld.settings.remove("ai_on")
    ld.ai_on, ld._ai_auto_tries = False, 20
    llm._read_login_shell_key = lambda: time.sleep(1) or "test-key"
    llm._shell_key.update(value=None, at=0.0, busy=False)
    ld._ai_autodetect()
    settle(0.2)
    early = ld.ai_on
    settle(2.5)
    check("AI turns on once the key has been read", not early and ld.ai_on and ld.act_ai.isChecked())
    os.environ["LIVEDICT_AI_MOCK"] = "1"
    # permission given while running: the shortcuts are registered again without a restart
    ld.hotkey.unregister()
    ld._trust_timer = QTimer()
    ld._check_mac_permission()
    check("shortcuts work after the permission is given", ld.hotkey.ok == ld.selection.uia_ok and
          (len(ld.hotkey._monitors) == 2 or not ld.selection.uia_ok))

# 10. the real entry point: run.pyw --child in self-test mode (looks a word up, writes the result, quits).
# TEMP/TMPDIR point to our temp folder so its single-instance lock never meets a LiveDict that is really running.
selftest = os.path.join(TMP, "selftest.txt")
env = dict(os.environ, QT_QPA_PLATFORM="offscreen", LIVEDICT_SELFTEST=selftest, TEMP=TMP, TMP=TMP, TMPDIR=TMP)
out = subprocess.run([sys.executable, os.path.join(ROOT, "run.pyw"), "--child", "--db", db],
                     capture_output=True, text=True, timeout=120, env=env)
report = open(selftest, encoding="utf-8").read() if os.path.exists(selftest) else ""
check("run.pyw --child starts, looks up a word and quits", out.returncode == 0 and "word=paradigm" in report,
      f"exit={out.returncode} " + report.replace("\n", " ")[:90] + (out.stderr.strip().splitlines() or [""])[-1][:80])

failed = [n for n, ok, _ in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed" + (f"; failed: {failed}" if failed else ""))
QTimer.singleShot(0, app.quit)
app.exec()
os._exit(1 if failed else 0)       # skip slow interpreter teardown of Qt/hook threads
