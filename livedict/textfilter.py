"""剪贴板文本的预处理：规范化、跳过判断、敏感内容检测、截断。

这里的函数都是纯函数，不依赖 Qt，便于单独测试。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

MAX_CHARS = 500

# 常见密钥/凭据前缀与格式
_SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),            # Anthropic / OpenAI 风格
    re.compile(r"\b(ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{16,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),               # AWS Access Key
    re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"),     # Slack
    re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"),           # Google API key
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}"),  # JWT
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)\s*[:=]\s*\S{4,}"),
]

_CJK = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
_LATIN = re.compile(r"[A-Za-z]")


@dataclass
class Prepared:
    text: str          # 实际发送的文本（已规范化、可能已截断）
    truncated: bool
    original_len: int


def normalize(raw: str) -> str:
    """合并空白（终端复制常带换行和缩进），去首尾空白。"""
    return re.sub(r"\s+", " ", raw).strip()


def _entropy(s: str) -> float:
    if not s:
        return 0.0
    counts: dict[str, int] = {}
    for ch in s:
        counts[ch] = counts.get(ch, 0) + 1
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


def _looks_random_token(tok: str) -> bool:
    """长随机字符串：>=24 字符、无空白、字母数字混合且信息熵高；或长十六进制串。"""
    if len(tok) >= 32 and re.fullmatch(r"[0-9a-fA-F]+", tok):
        return True
    if len(tok) < 24:
        return False
    has_digit = any(c.isdigit() for c in tok)
    has_alpha = any(c.isalpha() for c in tok)
    if not (has_digit and has_alpha):
        return False
    return _entropy(tok) >= 3.5


def is_sensitive(text: str) -> bool:
    if any(p.search(text) for p in _SECRET_PATTERNS):
        return True
    return any(_looks_random_token(tok) for tok in text.split())


def should_ignore(text: str) -> bool:
    """不值得查询的内容：空、没有英文字母、或以中文为主。"""
    if not text:
        return True
    latin = len(_LATIN.findall(text))
    if latin == 0:
        return True
    cjk = len(_CJK.findall(text))
    return cjk > latin


def prepare(text: str) -> Prepared:
    n = len(text)
    if n > MAX_CHARS:
        return Prepared(text[:MAX_CHARS], True, n)
    return Prepared(text, False, n)


_CODE_TOKEN = re.compile(r"(://|[/\\=<>{}()\[\];|$@#%^&*~`]|\w_\w|^\W|\d)")
_WORDLIKE = re.compile(r"^[A-Za-z][A-Za-z'\-]*(?: [A-Za-z][A-Za-z'\-]*)*$")


# 句子里像代码/命令的词：网址、路径、赋值、括号、管道、变量、下划线标识符、命令行参数（-la、--force、./x）。
# 普通数字（1,156、3.5%、2025）不算。
_CMD_TOKEN = re.compile(r"(://|[/\=<>{}\[\];|$@#^&*~`]|\w_\w|^-{1,2}[A-Za-z]|^\.{1,2}/)")


def code_ratio(text: str) -> float:
    """选区里像代码/命令的词所占比例，用于判断划选的是不是英文句子。"""
    toks = [t.strip(".,:;!?\"'()") for t in text.split()]
    toks = [t for t in toks if t]
    if not toks:
        return 0.0
    return sum(1 for t in toks if _CMD_TOKEN.search(t)) / len(toks)


def looks_like_code(text: str) -> bool:
    """短文本里出现网址、路径、代码符号、数字或下划线标识符，不当作要查的词。"""
    return any(_CODE_TOKEN.search(tok.strip(".,:;!?\"'")) for tok in text.split())


def is_wordlike(text: str) -> bool:
    """单词或短语：只含字母、连字符、撇号和空格。"""
    return bool(_WORDLIKE.match(text.strip(".,:;!?\"'()")))


def sentence_tokens(text: str) -> list[str]:
    return re.findall(r"[A-Za-z][A-Za-z'\-]*[A-Za-z]|[A-Za-z]", text)


def is_single_term(text: str) -> bool:
    """粗判：不超过 4 个词且不以句末标点结尾，视为单词/短语。"""
    return len(text.split()) <= 4 and not re.search(r"[.!?。！？]$", text)
