"""发音。

- 单词：优先播放 Wiktionary 上的真人录音（Wikimedia Commons，英式/美式），首次联网下载后缓存在本地
- 没有录音、下载失败或“完全离线”时：用系统自带的英文语音（QtTextToSpeech：Windows 语音 / macOS 语音）
- 句子：用系统英文语音朗读
- 录音播放：Windows 用 MCI（winmm），macOS 用系统自带的 afplay
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

from PySide6.QtCore import QLocale, QObject, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest

from .i18n import tr

COMMONS = "https://upload.wikimedia.org/wikipedia/commons/"
USER_AGENT = "LiveDict/1.0 (offline English dictionary; plays Wiktionary pronunciation recordings)"
MAX_AUDIO = 2_000_000

IS_WIN = sys.platform == "win32"
if IS_WIN:
    import ctypes
    _winmm = ctypes.WinDLL("winmm")
    _winmm.mciSendStringW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]


def _mci(cmd: str) -> int:
    return _winmm.mciSendStringW(cmd, None, 0, None)


def _looks_like_mp3(data: bytes) -> bool:
    """ID3 标签或 MPEG 帧头；挡掉出错时服务器返回的网页之类。"""
    return data[:3] == b"ID3" or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0)


class Speaker(QObject):
    """notice(str)：需要在界面上提示的信息（例如改用了美式语音、下载失败）。"""
    notice = Signal(str)

    def __init__(self, cache_dir: str | None = None):
        super().__init__()
        self._tts = None
        self._voices: dict[str, object] = {}
        self._cache = cache_dir
        self._net = QNetworkAccessManager(self)
        self._pending = None
        self._mci_open = False
        self._player: subprocess.Popen | None = None      # macOS：afplay 进程
        try:
            from PySide6.QtTextToSpeech import QTextToSpeech
            available = QTextToSpeech.availableEngines()
            preferred = ["winrt", "sapi", "darwin", "macos"]
            engines = [e for e in preferred if e in available] + \
                [e for e in available if e not in preferred and e != "mock"]
            for engine in engines:
                tts = QTextToSpeech(engine)
                voices = {}
                # availableVoices() 只列出当前语言的语音（本机是中文），要先切到各个英文 locale 再列
                for loc in tts.availableLocales():
                    if loc.language() != QLocale.English:
                        continue
                    tts.setLocale(loc)
                    vs = tts.availableVoices()
                    if vs:
                        key = "uk" if loc.territory() == QLocale.UnitedKingdom else "us"
                        voices.setdefault(key, vs[0])
                if voices:
                    self._tts, self._voices = tts, voices
                    break
        except Exception:  # noqa: BLE001 —— 语音不可用不能影响查词
            self._tts = None

    @property
    def available(self) -> bool:
        return self._tts is not None

    @property
    def has_uk_voice(self) -> bool:
        return "uk" in self._voices

    # ---------- 系统语音 ----------
    def say(self, text: str, accent: str = "us") -> bool:
        if not self._tts:
            return False
        self._stop_audio()
        v = self._voices.get(accent) or self._voices.get("us") or next(iter(self._voices.values()))
        self._tts.stop()
        self._tts.setLocale(v.locale())
        self._tts.setVoice(v)
        self._tts.say(text)
        return True

    # ---------- 真人录音 ----------
    def speak_word(self, word: str, accent: str, audio: dict | None, online: bool) -> bool:
        """返回 False 表示既没有录音可放、也没有英文语音。"""
        path = (audio or {}).get(accent)
        if path and self._cache:
            local = os.path.join(self._cache, re.sub(r"[^A-Za-z0-9._-]", "_", path.rsplit("/", 1)[-1]))
            if os.path.exists(local):
                if self._play(local):
                    return True
                try:
                    os.remove(local)                   # 损坏的缓存：删掉，下次重新下载
                except OSError:
                    pass
                return self._fallback(word, accent)
            if online:
                self._download(path, local, word, accent)
                return True
        return self._fallback(word, accent)

    def _fallback(self, word: str, accent: str) -> bool:
        if accent == "uk" and not self.has_uk_voice and self._tts:
            self.notice.emit(tr("这个词没有英式录音，本机也没有英式语音，已用美式语音朗读。"))
        return self.say(word, accent)

    def _download(self, path: str, local: str, word: str, accent: str):
        if self._pending is not None:
            self._pending.abort()
        req = QNetworkRequest(QUrl(COMMONS + path))
        req.setRawHeader(b"User-Agent", USER_AGENT.encode())
        req.setTransferTimeout(6000)
        reply = self._net.get(req)
        self._pending = reply

        def done():
            if self._pending is reply:
                self._pending = None
            data = bytes(reply.readAll()) if reply.error() == reply.NetworkError.NoError else b""
            reply.deleteLater()
            if reply.error() == reply.NetworkError.OperationCanceledError:
                return
            if data and len(data) < MAX_AUDIO and _looks_like_mp3(data):
                try:
                    os.makedirs(self._cache, exist_ok=True)
                    with open(local, "wb") as f:
                        f.write(data)
                    if self._play(local):
                        return
                except OSError:
                    pass
            self.notice.emit(tr("真人录音下载失败，已改用系统语音。"))
            self._fallback(word, accent)
        reply.finished.connect(done)

    def _play(self, local: str) -> bool:
        self._stop_audio()
        if self._tts:
            self._tts.stop()
        if not IS_WIN:
            try:
                with open(local, "rb") as f:
                    if not _looks_like_mp3(f.read(4)):
                        return False
                self._player = subprocess.Popen(["afplay", local], stdin=subprocess.DEVNULL,
                                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except OSError:
                return False
        if _mci(f'open "{local}" type mpegvideo alias livedict_snd') != 0:
            return False
        self._mci_open = True
        return _mci("play livedict_snd") == 0

    def _stop_audio(self):
        if self._player is not None:
            if self._player.poll() is None:
                self._player.terminate()
            self._player = None
        if self._mci_open:
            _mci("close livedict_snd")
            self._mci_open = False
