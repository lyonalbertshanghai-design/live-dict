"""真实 API 验证（会产生少量费用）：语境翻译 + 术语解释各若干条，打印输出与首字延迟。
不读写本地缓存，每条都会真实请求。运行：python tests/live_api_check.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QCoreApplication  # noqa: E402

from livedict.dictdb import Dictionary  # noqa: E402
from livedict.llm import AIClient  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
d = Dictionary(os.path.join(ROOT, "data", "dict.db"))


def senses(word):
    e = d.lookup(word).entry
    out = []
    for pos, ss in e["groups"]:
        for i, s in enumerate(ss[:8], 1):
            zh = "；".join(s.get("zh", []))
            out.append(f"{pos}{i} {s['en'][:110]}" + (f"（{zh}）" if zh else ""))
    return out


JOBS = [
    ("context", ("Claude Code runs commands idempotently and keeps latency low.", "latency", senses("latency"))),
    ("context", ("You can run multiple agents in parallel on the same codebase.", "run", senses("run"))),
    ("context", ("Please make sure you read the whole file before you start.", "", [])),
    ("explain", ("LoRA", "We fine-tuned the model with LoRA adapters.")),
    ("explain", ("diffusion policy", "")),
    ("explain", ("MPC", "The robot uses MPC to track the trajectory.")),
]

app = QCoreApplication([])
ai = AIClient(cache=None)
state = {}


def run(i):
    if i >= len(JOBS):
        app.quit()
        return
    kind, args = JOBS[i]
    state.update(i=i, t0=time.perf_counter(), first=None, buf=[])
    print(f"\n=== {kind}: {args[1] if kind == 'context' else args[0]}  |  {args[0] if kind == 'context' else args[1]}")
    getattr(ai, kind)(*args)


def on_chunk(_j, p):
    if state["first"] is None:
        state["first"] = time.perf_counter() - state["t0"]
    state["buf"].append(p)


def on_end(_j, note, failed=False):
    print("".join(state["buf"]) or "")
    f = state["first"]
    print(f"--- {'失败: ' if failed else ''}{note}  首字 {f and round(f, 2)}s  总计 {time.perf_counter() - state['t0']:.2f}s")
    run(state["i"] + 1)


ai.signals.chunk.connect(on_chunk)
ai.signals.done.connect(lambda j, n: on_end(j, n))
ai.signals.failed.connect(lambda j, n: on_end(j, n, True))
run(0)
app.exec()
