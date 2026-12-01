"""把丢了空格的英文重新分词。

有些网页（例如由 PDF 转成的论文页面）里单词之间没有真正的空格字符，只是排版上留了空隙，
选中后读到的是 "spanning1,156tasks,35suitesand47robots"。这里用词频做动态规划分词（与 wordninja 同一思路），
恢复成 "spanning 1,156 tasks, 35 suites and 47 robots"。
"""
from __future__ import annotations

import math
import re
import sqlite3
import threading

MAX_WORD = 20
_RUN = re.compile(r"[A-Za-z]+")


class Segmenter:
    def __init__(self, db_path: str):
        self._path = db_path
        self._cost: dict[str, float] | None = None
        self._rank: dict[str, int] = {}
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._cost is not None:
                return
            db = sqlite3.connect(f"file:{self._path}?mode=ro", uri=True)
            rank: dict[str, int] = {}
            for key, r, common in db.execute("SELECT key, rank, common FROM words WHERE common=1"):
                if key.isascii() and key.isalpha() and len(key) <= MAX_WORD:
                    rank[key] = r if r < 10_000_000 else 60_000
            # 词形（robots、spanning）没有自己的词频：借用原形的词频，稍微加一点代价
            for form, base in db.execute("SELECT form, base FROM lemma"):
                f = form.lower()
                if f.isascii() and f.isalpha() and base.lower() in rank:
                    rank[f] = min(rank.get(f, 10_000_000), rank[base.lower()] * 2)
            db.close()
            n = len(rank)
            logn = math.log(n)
            cost = {w: math.log((r + 1) * logn) for w, r in rank.items()}
            for w in list(cost):
                if len(w) == 1 and w not in ("a", "i"):
                    cost[w] += 8                     # 单个字母很少单独成词
            self._rank = rank
            self._cost = cost

    def rank(self, word: str) -> int:
        """英文词频名次（越小越常用）；不认识的词返回一个很大的数。"""
        self._load()
        return self._rank.get(word.lower(), 10_000_000)

    def known(self, word: str) -> bool:
        self._load()
        return word.lower() in self._cost

    def split_run(self, s: str) -> list[str]:
        """一串连在一起的字母 → 单词列表（保留原大小写）。"""
        self._load()
        cost = self._cost
        low = s.lower()
        n = len(low)
        unknown = 30.0
        best = [0.0] + [math.inf] * n
        back = [0] * (n + 1)
        for i in range(1, n + 1):
            for k in range(max(0, i - MAX_WORD), i):
                c = cost.get(low[k:i])
                if c is None:
                    if i - k != 1:
                        continue
                    c = unknown                     # 允许单个未知字母，保证总能切开
                v = best[k] + c
                if v < best[i]:
                    best[i], back[i] = v, k
        out, i = [], n
        while i > 0:
            k = back[i]
            out.append(s[k:i])
            i = k
        out.reverse()
        # 把连续的单个未知字母合回一个词（例如人名、缩写里拆出来的碎片）
        merged: list[str] = []
        for w in out:
            if merged and len(w) == 1 and w.lower() not in cost and not merged[-1].lower() in cost:
                merged[-1] += w
            else:
                merged.append(w)
        return merged

    def looks_glued(self, text: str) -> bool:
        """有长串字母不是词典里的词，或空格明显太少：多半是丢了空格。"""
        runs = _RUN.findall(text)
        letters = sum(len(r) for r in runs)
        if letters < 12:
            return False
        if text.count(" ") * 12 < letters:                 # 空格明显太少
            if re.search(r"[A-Za-z]\d|\d[A-Za-z]|[a-z][,;:][A-Za-z]", text):
                return True                                # 字母贴着数字、标点后直接跟字母
            return any(not self.known(r) for r in runs if len(r) >= 7)
        return any(len(r) >= 14 and not self.known(r) for r in runs)

    def fix(self, text: str) -> str:
        """丢了空格时重新分词；正常文本原样返回。"""
        if not self.looks_glued(text):
            return text

        def seg(m: re.Match) -> str:
            run = m.group(0)
            if len(run) < 6 or self.known(run):
                return run
            # 先按驼峰拆（KangruiWang → Kangrui Wang），再对每段分词
            parts = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", run) or [run]
            words = []
            for p in parts:
                if len(p) < 6 or self.known(p) or (p[0].isupper() and len(p) <= 10):
                    words.append(p)                        # 短的大写开头片段多半是人名，不拆
                else:
                    words.extend(self.split_run(p))
            return " ".join(words)

        out = _RUN.sub(seg, text)
        out = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", out)          # 字母和数字之间
        out = re.sub(r"(?<=[,;:!?])(?=[A-Za-z])|(?<=[,;:!?])(?=\d)(?<!\d,)", " ", out)  # 标点后（1,156 除外）
        out = re.sub(r"(?<=[a-z])\.(?=[A-Za-z]{2})", ". ", out)                    # 句号后
        return re.sub(r"\s{2,}", " ", out).strip()
