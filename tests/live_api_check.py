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


PARAGRAPH = ("Code-as-Policy (CaP) is a paradigm in which a language or vision-language model generates "
             "executable robot control programs, yet its effectiveness as an autonomous controller for embodied "
             "manipulation remains underexplored. Prior CaP systems often rely on high-level, human-designed "
             "primitives, making it difficult to separate agent capability from designer-provided scaffolding. "
             "We present CaP-X, an open-access framework for systematically studying Code-as-Policy agents in "
             "robot manipulation. CaP-X includes four components. CaP-Gym is an interactive environment in which "
             "coding agents control robots by synthesizing and executing programs that compose perception and "
             "control primitives. Building on this foundation, CaP-Bench evaluates frontier language and "
             "vision-language models across varying levels of abstraction, interaction, and perceptual grounding.")

# (kind, args)；context 的参数是 (文本, 目标词, 义项, 目标语言)，explain 是 (术语, 句子, 目标语言)
JOBS = [
    ("context", ("Le modèle génère des programmes exécutables pour contrôler les robots.", "", [], "zh-Hans")),
    ("context", ("You can run multiple agents in parallel on the same codebase.", "run", senses("run"), "zh-Hans")),
    ("context", ("Claude Code runs commands idempotently and keeps latency low.", "latency", senses("latency"), "ja")),
    ("context", (PARAGRAPH, "", [], "zh-Hans")),
    ("explain", ("LoRA", "We fine-tuned the model with LoRA adapters.", "zh-Hans")),
    ("explain", ("ゾーンに入る", "", "zh-Hans")),
    ("explain", ("MPC", "The robot uses MPC to track the trajectory.", "es")),
]
PRICE_IN, PRICE_OUT = 0.10 / 1e6, 0.50 / 1e6       # claude-haiku-5-5，美元/token

app = QCoreApplication([])
ai = AIClient(cache=None)
state = {}


def run(i):
    if i >= len(JOBS):
        tin, tout = state.get("tot", [0, 0])
        print(f"\n合计：输入 {tin} tokens，输出 {tout} tokens，约 ${tin * PRICE_IN + tout * PRICE_OUT:.4f}")
        app.quit()
        return
    kind, args = JOBS[i]
    state.update(i=i, t0=time.perf_counter(), first=None, buf=[])
    print(f"\n=== {kind} → {args[-1]}: {args[0][:70]}  |  {args[1][:50] if args[1] else ''}")
    state["job"] = getattr(ai, kind)(*args)


def on_chunk(_j, p):
    if state["first"] is None:
        state["first"] = time.perf_counter() - state["t0"]
    state["buf"].append(p)


def on_end(_j, note, failed=False):
    print("".join(state["buf"]) or "")
    f = state["first"]
    tin, tout = ai.usage.get(state["job"], (0, 0))
    state.setdefault("tot", [0, 0])
    state["tot"][0] += tin
    state["tot"][1] += tout
    print(f"--- {'失败: ' if failed else ''}{note}  首字 {f and round(f, 2)}s  总计 {time.perf_counter() - state['t0']:.2f}s"
          f"  tokens 输入 {tin} 输出 {tout}  ≈ ${tin * PRICE_IN + tout * PRICE_OUT:.5f}")
    run(state["i"] + 1)


ai.signals.chunk.connect(on_chunk)
ai.signals.done.connect(lambda j, n: on_end(j, n))
ai.signals.failed.connect(lambda j, n: on_end(j, n, True))
run(0)
app.exec()
