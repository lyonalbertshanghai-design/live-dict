"""Rough language identification for selected text: English, the user's target language, or something else.

Only needs to answer one question well: "should this go to the English dictionary, be ignored
(it is already in the user's language), or be sent to AI for translation?"
"""
from __future__ import annotations

import re

from .textfilter import sentence_tokens

_SCRIPTS = [
    ("kana", re.compile(r"[぀-ヿㇰ-ㇿ]")),
    ("han", re.compile(r"[㐀-䶿一-鿿豈-﫿]")),
    ("hangul", re.compile(r"[가-힯ᄀ-ᇿ㄰-㆏]")),
    ("cyrillic", re.compile(r"[Ѐ-ӿ]")),
    ("arabic", re.compile(r"[؀-ۿݐ-ݿ]")),
    ("devanagari", re.compile(r"[ऀ-ॿ]")),
    ("thai", re.compile(r"[฀-๿]")),
    ("greek", re.compile(r"[Ͱ-Ͽ]")),
    ("hebrew", re.compile(r"[֐-׿]")),
    ("latin", re.compile(r"[A-Za-zÀ-ɏ]")),
]
# 目标语言的文字；不在表里的都用拉丁字母
TARGET_SCRIPT = {"zh-Hans": "han", "zh-Hant": "han", "ja": "ja", "ko": "hangul", "ru": "cyrillic",
                 "uk": "cyrillic", "ar": "arabic", "hi": "devanagari", "th": "thai"}
COMMON_RANK = 3000          # 英文最常用的前 3000 个词


def script_of(text: str) -> str:
    counts = {name: len(rx.findall(text)) for name, rx in _SCRIPTS}
    if counts["kana"]:
        counts["ja"] = counts.pop("kana") + counts["han"]      # 有假名就是日文（汉字也算进来）
        counts["han"] = 0
    best = max(counts, key=counts.get)
    return best if counts[best] else "none"


def classify(text: str, target: str, seg) -> str:
    """返回 "en"（英文，走词典）、"target"（已经是目标语言）、"foreign"（其他语言，交给 AI）或 "none"。"""
    script = script_of(text)
    if script == "none":
        return "none"
    if script != "latin":
        return "target" if script == TARGET_SCRIPT.get(target) else "foreign"
    words = [w.lower() for w in sentence_tokens(text)]
    if not words:
        return "none"
    if len(words) <= 3:
        # 短的：词典里认识大部分词就当英文（bonjour 这类借词也会进英文词典，这没问题）
        known = sum(1 for w in words if seg.known(w))
        return "en" if known * 2 >= len(words) else "foreign"
    # 长的：英文句子里最常用词（the, of, is …）占比高，其他拉丁字母语言很低
    common = sum(1 for w in words if seg.rank(w) <= COMMON_RANK)
    known = sum(1 for w in words if seg.known(w))
    return "en" if common / len(words) >= 0.3 and known / len(words) >= 0.6 else "foreign"


def cjk_len(text: str) -> int:
    """汉字/假名/谚文字符数（这些语言没有空格，按字数判断长短）。"""
    return sum(len(rx.findall(text)) for name, rx in _SCRIPTS if name in ("kana", "han", "hangul"))


def is_short_term(text: str) -> bool:
    """一个词或短语（交给 AI 解释），而不是句子（交给 AI 翻译）。"""
    if re.search(r"[.!?。！？]\s*$", text.strip()):
        return False
    n = cjk_len(text)
    if n:
        return n <= 8 and len(text.split()) <= 2
    return len(text.split()) <= 4
