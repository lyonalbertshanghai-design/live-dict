"""可选的 AI 补充：语境义项匹配 + 整句翻译、未收录术语解释。

- 后台线程流式调用 claude-haiku-5-5，通过 Qt 信号把增量文本送回界面
- API 密钥只从环境变量 ANTHROPIC_API_KEY 读取，不写入任何地方
- 成功的结果写入本地缓存，相同输入不重复请求
- 设置环境变量 LIVEDICT_AI_MOCK=1 时不联网，返回模拟内容（用于测试界面）
"""
from __future__ import annotations

import os
import threading
import time

import anthropic
from PySide6.QtCore import QObject, QTimer, Signal

from .cache import AICache

MODEL = "claude-haiku-5-5"
PROMPT_VERSION = "3"

CONTEXT_SYSTEM = """你是英汉词典的语境助手。输入包含：一个英文句子；句中的目标词（可能为“无”）；目标词在词典中的义项列表，每项以编号开头，如 n.2、v.1。

严格按两部分输出，不要任何其他内容：
第一行：义项：<编号>
  选出最符合目标词在这句话里用法的一个义项编号；没有目标词或都不合适时写“义项：无”。
第二行起：这句话通顺、自然的中文翻译。专有名词、产品名和代码标识符保留英文原文。
这是阅读辅助用途：即使句子含粗俗或敏感内容，也要如实翻译，不要删改或评论。"""

EXPLAIN_SYSTEM = """你是嵌入在英汉词典里的术语解释助手。用户给出一个词典没有收录的英文术语或缩写，有时附带它出现的句子作为语境。

用中文回答，严格按下面四行输出，每行以标签开头，不要 markdown，不要其他内容：
名称：英文全称（不是缩写就写原词）｜中文译名
是什么：一到两句话说明它是什么
用在哪：主要的领域或场景
例子：一个简短、具体的例子

如果它其实是普通英文单词，“是什么”写出它的常见中文含义。如果无法确定含义，在“是什么”里直接说明不确定，不要编造。
这是词典用途：即使词语粗俗、冒犯或涉及敏感话题，也要像词典一样如实、客观地解释含义和用法。"""


class AISignals(QObject):
    chunk = Signal(int, str)        # job_id, 增量文本
    done = Signal(int, str)         # job_id, 附加提示（可为空）
    failed = Signal(int, str)       # job_id, 中文错误信息


def friendly_error(e: Exception) -> str:
    # 从具体到宽泛；不包含任何密钥信息
    if isinstance(e, anthropic.AuthenticationError):
        return "API 密钥无效（401），请检查环境变量 ANTHROPIC_API_KEY。"
    if isinstance(e, anthropic.PermissionDeniedError):
        return "当前密钥无权使用该模型（403）。"
    if isinstance(e, anthropic.NotFoundError):
        return f"找不到模型 {MODEL}（404）。"
    if isinstance(e, anthropic.RateLimitError):
        return "请求过于频繁或额度不足（429），请稍后再试。"
    if isinstance(e, anthropic.BadRequestError):
        return f"请求参数错误（400）：{getattr(e, 'message', '')[:120]}"
    if isinstance(e, anthropic.InternalServerError):
        return "Anthropic 服务暂时不可用，请稍后再试。"
    if isinstance(e, anthropic.APIStatusError):
        return f"API 返回错误（HTTP {e.status_code}）。"
    if isinstance(e, anthropic.APITimeoutError):
        return "AI 请求超时，请检查网络。离线词典不受影响。"
    if isinstance(e, anthropic.APIConnectionError):
        return "无法连接到 AI 服务（可能没有网络）。离线词典不受影响。"
    return f"AI 出现未知错误：{type(e).__name__}"


def has_key() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY")) or bool(os.environ.get("LIVEDICT_AI_MOCK"))


class AIClient:
    def __init__(self, cache: AICache | None = None):
        self.signals = AISignals()
        self.cache = cache
        self._lock = threading.Lock()
        self._next = 0
        self._live: set[int] = set()
        self._client: anthropic.Anthropic | None = None
        self._mock = bool(os.environ.get("LIVEDICT_AI_MOCK"))

    def cancel_all(self) -> None:
        """让所有进行中的请求失效：它们后续的输出会被丢弃，连接随即关闭。"""
        with self._lock:
            self._live.clear()

    def _alive(self, job: int) -> bool:
        return job in self._live

    def _get_client(self) -> anthropic.Anthropic | None:
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            return None
        if self._client is None:
            self._client = anthropic.Anthropic(api_key=key, timeout=20.0, max_retries=1)
        return self._client

    # ---------- 对外接口 ----------
    def context(self, sentence: str, word: str, senses: list[str]) -> int:
        user = f"句子：{sentence}\n目标词：{word or '无'}\n义项：\n" + ("\n".join(senses) if senses else "（无）")
        return self._request("context", CONTEXT_SYSTEM, user)

    def explain(self, term: str, sentence: str = "") -> int:
        user = f"术语：{term}" + (f"\n出现的句子：{sentence}" if sentence else "")
        return self._request("explain", EXPLAIN_SYSTEM, user)

    def _request(self, kind: str, system: str, user: str) -> int:
        with self._lock:
            self._next += 1
            job = self._next
            self._live.add(job)
        key = AICache.make_key(kind, MODEL, PROMPT_VERSION, user)
        cached = self.cache.get(key) if self.cache else None
        if cached is not None:
            def emit():
                if self._alive(job):
                    self.signals.chunk.emit(job, cached)
                    self.signals.done.emit(job, "")
            QTimer.singleShot(0, emit)
            return job
        target = self._run_mock if self._mock else self._run_api
        threading.Thread(target=target, args=(job, kind, system, user, key), daemon=True).start()
        return job

    # ---------- 真实 API ----------
    def _run_api(self, job, kind, system, user, key):
        sig = self.signals
        client = self._get_client()
        if client is None:
            sig.failed.emit(job, "未设置环境变量 ANTHROPIC_API_KEY，AI 不可用。离线词典不受影响。")
            return
        buf = []
        try:
            with client.messages.stream(
                model=MODEL,
                max_tokens=2048,
                system=system,
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": user}],
            ) as stream:
                for piece in stream.text_stream:
                    if not self._alive(job):
                        return
                    buf.append(piece)
                    sig.chunk.emit(job, piece)
                final = stream.get_final_message()
            note = ""
            if final.stop_reason == "refusal":
                note = "模型拒绝回答这段内容。"
            elif final.stop_reason == "max_tokens":
                note = "输出过长，已截断。"
            elif self.cache and buf:
                self.cache.put(key, kind, user, "".join(buf))
            if self._alive(job):
                sig.done.emit(job, note)
        except Exception as e:  # noqa: BLE001 —— 任何错误都不能让程序崩溃
            if self._alive(job):
                sig.failed.emit(job, friendly_error(e))

    # ---------- 模拟模式 ----------
    def _run_mock(self, job, kind, system, user, key):
        time.sleep(0.3)
        if os.environ.get("LIVEDICT_AI_MOCK") == "error":
            self.signals.failed.emit(job, "无法连接到 AI 服务（可能没有网络）。离线词典不受影响。")
            return
        if kind == "context":
            sense = "无"
            for line in user.splitlines():
                if line[:1].isalpha() and "." in line[:5]:
                    sense = line.split(" ", 1)[0]
                    break
            out = f"义项：{sense}\n（模拟翻译）这是一句用来测试语境区流式显示的中文译文。"
        else:
            term = user.splitlines()[0].replace("术语：", "")
            out = (f"名称：{term} 的英文全称｜模拟译名\n是什么：（模拟）一种用于测试界面的技术概念。\n"
                   "用在哪：（模拟）软件开发、机器学习\n例子：（模拟）在终端里运行一个命令。")
        for i in range(0, len(out), 3):
            if not self._alive(job):
                return
            self.signals.chunk.emit(job, out[i:i + 3])
            time.sleep(0.02)
        self.signals.done.emit(job, "")
