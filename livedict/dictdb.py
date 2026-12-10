"""离线词库查询：精确查找 → 词形还原 → 后缀规则 → 拼写纠错建议；以及前缀补全。

词库文件由 tools/build_dict.py 生成。所有查询只读、在本地完成。
"""
from __future__ import annotations

import bisect
import json
import re
import sqlite3
import threading
import time
import zlib
from dataclasses import dataclass, field


_TRIM = re.compile(r"^[\W_]+|[\W_]+$", re.UNICODE)


@dataclass
class LookupResult:
    query: str
    entry: dict | None = None
    via: str | None = None              # 通过词形还原找到时，原始输入（如 "ran"）
    also: str | None = None             # 直接命中但它同时是某词的变形时，原形（如 saw → see）
    suggestions: list[str] = field(default_factory=list)
    weak: bool = False                  # 只是大小写不同的弱匹配（如 LoRA → lora 女子名），可再请 AI 解释
    ms: float = 0.0


def clean_query(q: str) -> str:
    q = re.sub(r"\s+", " ", q).strip()
    return _TRIM.sub("", q)


class Dictionary:
    def __init__(self, path: str):
        self.path = path
        self._db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self._lock = threading.Lock()
        self._keys: list[str] = []     # 常用词（小写），按字母序，用于补全和纠错
        self._words: list[str] = []
        self._ranks: list[int] = []
        self._by_len: dict[int, list[int]] = {}
        self._ready = threading.Event()
        threading.Thread(target=self._load_index, daemon=True).start()

    # ---------- 索引（后台加载，约 0.2 秒）----------
    def _load_index(self):
        db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        rows = db.execute("SELECT key, word, rank FROM words WHERE common=1 ORDER BY key, rank").fetchall()
        db.close()
        keys, words, ranks, seen = [], [], [], set()
        for k, w, r in rows:
            if k in seen:
                continue
            seen.add(k)
            keys.append(k)
            words.append(w)
            ranks.append(r)
        by_len: dict[int, list[int]] = {}
        for i, k in enumerate(keys):
            by_len.setdefault(len(k), []).append(i)
        self._keys, self._words, self._ranks, self._by_len = keys, words, ranks, by_len
        self._ready.set()

    def wait_ready(self, timeout: float | None = None) -> bool:
        return self._ready.wait(timeout)

    # ---------- 基础读取 ----------
    def _row(self, word: str):
        with self._lock:
            r = self._db.execute("SELECT word, thin, data FROM words WHERE word=?", (word,)).fetchone()
            if r is None:
                r = self._db.execute(
                    "SELECT word, thin, data FROM words WHERE key=? ORDER BY rank LIMIT 1",
                    (word.lower(),)).fetchone()
        return r

    def _lemma(self, form: str) -> str | None:
        with self._lock:
            r = self._db.execute("SELECT base FROM lemma WHERE form=?", (form.lower(),)).fetchone()
        return r[0] if r else None

    @staticmethod
    def _decode(blob: bytes) -> dict:
        return json.loads(zlib.decompress(blob).decode("utf-8"))

    def get(self, word: str) -> dict | None:
        r = self._row(word)
        return self._decode(r[2]) if r else None

    def exists(self, word: str) -> bool:
        return self._row(word) is not None

    # ---------- 查询 ----------
    def lookup(self, query: str) -> LookupResult:
        t0 = time.perf_counter()
        q = clean_query(query)
        res = LookupResult(query=q)
        if q:
            self._lookup(q, res)
            if res.entry and not res.via:
                w = res.entry["w"]
                # 输入里有非首字母的大写（LoRA、gRPC、SSH），而词条不是这个写法
                res.weak = w != q and any(c.isupper() for c in q[1:])
        res.ms = (time.perf_counter() - t0) * 1000
        return res

    def _lookup(self, q: str, res: LookupResult) -> None:
        direct = self._row(q)
        base = self._lemma(q)
        if direct is not None:
            d = self._decode(direct[2])
            base = base or d.get("base")
            # 变形词条没有词频而原形有（commands → command），按变形处理，跳到原形
            no_freq = not (d.get("frq") or d.get("bnc"))
            if base and no_freq and base.lower() != q.lower():
                rb = self._row(base)
                if rb is not None:
                    bd = self._decode(rb[2])
                    if bd.get("frq") or bd.get("bnc"):
                        res.entry, res.via = bd, q
                        return
            if not direct[1] or not base:      # 不是“单薄”的变形词条，直接显示
                res.entry = d
                if base and base.lower() != q.lower():
                    res.also = base
                elif (not (d.get("frq") or d.get("bnc")) and not d.get("tags")
                      and not any(g for _, g in d.get("groups", []))
                      and " " not in q and q.islower()):
                    # 没有词频的生僻词条（常是拼写错误条目，如 accomodate），附带纠错建议
                    res.suggestions = [s for s in self.suggest(q, 3) if s.lower() != q.lower()]
                return
        # 词形还原：词形表 → 后缀规则
        cands = [base] if base else []
        cands += self._suffix_candidates(q.lower())
        for c in cands:
            if c and c.lower() != q.lower():
                r = self._row(c)
                if r is not None:
                    res.entry = self._decode(r[2])
                    res.via = q
                    return
        if direct is not None:
            res.entry = self._decode(direct[2])
            return
        res.suggestions = self.suggest(q)

    @staticmethod
    def _suffix_candidates(w: str) -> list[str]:
        c = []
        if " " in w:
            # 短语：只还原第一个词（"took off" → "take off"）由调用方的词形表处理不了，简单尝试
            return c
        rules = [("ies", "y"), ("ied", "y"), ("es", ""), ("s", ""), ("ed", ""), ("ed", "e"),
                 ("ing", ""), ("ing", "e"), ("er", ""), ("est", ""), ("ier", "y"), ("iest", "y"),
                 ("ly", ""), ("'s", ""), ("s'", "s")]
        for suf, rep in rules:
            if w.endswith(suf) and len(w) - len(suf) >= 2:
                stem = w[: -len(suf)] + rep
                c.append(stem)
                # 双写辅音：running → run, stopped → stop
                if suf in ("ing", "ed", "er", "est") and len(stem) >= 3 and stem[-1] == stem[-2]:
                    c.append(stem[:-1])
        return c

    # ---------- 纠错 ----------
    def suggest(self, q: str, n: int = 5) -> list[str]:
        if not self._ready.is_set() or not q or len(q) > 30:
            return []
        k = q.lower()
        pool = []
        for L in range(max(1, len(k) - 2), len(k) + 3):
            pool += self._by_len.get(L, [])
        choices = {i: self._keys[i] for i in pool}
        maxd = 1 if len(k) <= 4 else 2
        try:
            # 延迟导入（未签名组件，开机时可能被智能应用控制暂时拦截）；拿不到就不给拼写建议
            from rapidfuzz import process
            from rapidfuzz.distance import OSA  # 编辑距离，相邻字母颠倒（recieve）算一处错误
        except (ImportError, OSError):
            return []
        hits = process.extract(k, choices, scorer=OSA.distance,
                               score_cutoff=maxd, limit=50)
        hits.sort(key=lambda h: (h[1], self._ranks[h[2]]))
        return [self._words[h[2]] for h in hits[:n]]

    # ---------- 补全 ----------
    def complete(self, prefix: str, n: int = 8) -> list[str]:
        if not self._ready.is_set():
            return []
        p = clean_query(prefix).lower()
        if not p:
            return []
        lo = bisect.bisect_left(self._keys, p)
        hi = bisect.bisect_left(self._keys, p + "￿")
        idx = range(lo, hi)
        if hi - lo > 5000:
            idx = range(lo, lo + 5000)
        best = sorted(idx, key=lambda i: (self._ranks[i], len(self._keys[i])))[:n]
        return [self._words[i] for i in best]

    def meta(self) -> dict:
        with self._lock:
            return dict(self._db.execute("SELECT k, v FROM meta").fetchall())
