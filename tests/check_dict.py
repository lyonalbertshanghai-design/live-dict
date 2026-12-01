"""词库查询检查：打印若干词条摘要和耗时。运行：python tests/check_dict.py [词 ...]"""
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from livedict.dictdb import Dictionary  # noqa: E402

DB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "dict.db")
WORDS = sys.argv[1:] or ["paradigms", "ran", "latency", "idempotent", "recieve", "running",
                         "better", "SSH", "diffusion policy", "give up", "saw", "LoRA", "Run,"]

t0 = time.perf_counter()
d = Dictionary(DB)
d.wait_ready()
print(f"打开词库 + 加载补全索引：{(time.perf_counter() - t0) * 1000:.0f} ms\n")

times = []
for w in WORDS:
    r = d.lookup(w)
    times.append(r.ms)
    e = r.entry
    if not e:
        print(f"[{w}] 未收录  建议={r.suggestions}  {r.ms:.1f} ms\n")
        continue
    head = e["w"] + (f"  ← 还原自 {r.via}" if r.via else "") + (f"  (也是 {r.also} 的变形)" if r.also else "")
    print(f"[{w}] {head}  {r.ms:.1f} ms")
    print("   音标", e["ph"], " 标签", e["tags"], " COCA", e["frq"], " 词形", e["forms"][:4])
    for p, _, t in e["zh"][:4]:
        print("   中", p, t[:60])
    for pos, senses in e["groups"][:3]:
        for i, s in enumerate(senses[:3], 1):
            print(f"   {pos} {i}. {s['en'][:70]}  zh={s['zh'][:3]}  ex={s['ex'][:1]}")
    print("   同义", e["syn"][:6], " 反义", e["ant"][:4])
    print("   短语", e["phr"][:5])
    print("   例句", e["sent"][:1], "\n")

print("补全 'para':", d.complete("para"))
print("补全 'lat':", d.complete("lat"))
t = time.perf_counter()
for _ in range(20):
    d.lookup("paradigms")
print(f"\n查询耗时：中位 {statistics.median(times):.1f} ms，最大 {max(times):.1f} ms；"
      f"重复查询平均 {(time.perf_counter() - t) / 20 * 1000:.2f} ms")
