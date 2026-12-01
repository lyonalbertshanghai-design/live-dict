"""浏览器扩展桥：只监听 127.0.0.1，接收扩展右键菜单发来的选中文字。

安全：
- 只绑定本机回环地址，局域网访问不到
- 每个请求必须带扩展目录里 token.txt 的随机令牌，且 Origin 必须是浏览器扩展；网页读不到令牌，
  跨域请求也会被浏览器预检拦下，所以普通网页无法借此让词典弹窗或触发 AI 请求
"""
from __future__ import annotations

import hmac
import secrets
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QHostAddress, QTcpServer, QTcpSocket

PORT = 52187
MAX_BODY = 20_000
TOKEN_FILE = "token.txt"


def ensure_token(settings, ext_dir: Path) -> str:
    """令牌存在 QSettings 里保持不变；每次启动把它写进扩展目录（重新打包后目录里的文件会被覆盖）。"""
    token = settings.value("ext_token", "")
    if not token:
        token = secrets.token_urlsafe(24)
        settings.setValue("ext_token", token)
    try:
        f = ext_dir / TOKEN_FILE
        if ext_dir.is_dir() and (not f.exists() or f.read_text(encoding="utf-8").strip() != token):
            f.write_text(token, encoding="utf-8")
    except OSError:
        pass
    return token


class Bridge(QObject):
    translate = Signal(str)

    def __init__(self, token: str, parent=None):
        super().__init__(parent)
        self._token = token.encode()
        self._bufs: dict[QTcpSocket, bytearray] = {}
        self.server = QTcpServer(self)
        self.server.newConnection.connect(self._accept)
        self.ok = self.server.listen(QHostAddress(QHostAddress.LocalHost), PORT)

    def _accept(self):
        while self.server.hasPendingConnections():
            s = self.server.nextPendingConnection()
            self._bufs[s] = bytearray()
            s.readyRead.connect(lambda s=s: self._read(s))
            s.disconnected.connect(lambda s=s: self._drop(s))

    def _drop(self, s):
        self._bufs.pop(s, None)
        s.deleteLater()

    def _reply(self, s, code: int, text: str):
        body = text.encode()
        s.write(f"HTTP/1.1 {code} {text}\r\nContent-Type: text/plain\r\nContent-Length: {len(body)}\r\n"
                f"Connection: close\r\n\r\n".encode() + body)
        s.disconnectFromHost()
        self._bufs.pop(s, None)

    def _read(self, s):
        buf = self._bufs.get(s)
        if buf is None:
            return
        buf += bytes(s.readAll())
        if len(buf) > MAX_BODY + 8192:
            return self._reply(s, 413, "Too Large")
        head_end = buf.find(b"\r\n\r\n")
        if head_end < 0:
            return
        lines = bytes(buf[:head_end]).decode("latin-1").split("\r\n")
        parts = lines[0].split(" ")
        headers = {}
        for ln in lines[1:]:
            k, _, v = ln.partition(":")
            headers[k.strip().lower()] = v.strip()
        try:
            length = int(headers.get("content-length", "0"))
        except ValueError:
            return self._reply(s, 400, "Bad Request")
        if length > MAX_BODY:
            return self._reply(s, 413, "Too Large")
        body = buf[head_end + 4:]
        if len(body) < length:
            return                                    # 等剩下的数据
        if len(parts) < 2 or parts[0] != "POST" or parts[1] != "/translate":
            return self._reply(s, 404, "Not Found")
        origin = headers.get("origin", "")
        token = headers.get("x-livedict-token", "").encode()
        if not (origin.startswith("chrome-extension://") or origin.startswith("extension://")) \
                or not hmac.compare_digest(token, self._token):
            return self._reply(s, 403, "Forbidden")
        text = bytes(body[:length]).decode("utf-8", "replace").strip()
        self._reply(s, 200, "OK")
        if text:
            self.translate.emit(text)
