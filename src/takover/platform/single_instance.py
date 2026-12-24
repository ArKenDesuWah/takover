"""SingleInstance: one Takover host per user over QLocalServer / QLocalSocket.

On Windows this uses a per-user named pipe to enforce single-instance startup
and forward a wake pulse to the running host.
"""

from __future__ import annotations

import getpass

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

CONNECT_TIMEOUT_MS = 500
ACK_TIMEOUT_MS = 3000


def default_server_name() -> str:
    return f"takover-{getpass.getuser()}"


class SingleInstance(QObject):
    message_received = Signal(str)

    def __init__(self, name: str | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._name = name or default_server_name()
        self._server: QLocalServer | None = None
        self._clients: set[QLocalSocket] = set()

    @property
    def name(self) -> str:
        return self._name

    def acquire(self) -> bool:
        """Return True if this instance now owns the server; False if another runs."""
        probe = QLocalSocket()
        probe.connectToServer(self._name)
        if probe.waitForConnected(CONNECT_TIMEOUT_MS):
            probe.disconnectFromServer()
            return False
        QLocalServer.removeServer(self._name)
        server = QLocalServer(self)
        # Note: on Windows, Qt's default NoOptions uses the current process token's DACL
        # (already scoped to the current user + SYSTEM). Explicit UserAccessOption can fail
        # with Access Denied on multi-instance pipe creation under restricted Windows tokens.
        if not server.listen(self._name):
            server.deleteLater()
            return False
        server.newConnection.connect(self._accept)
        self._server = server
        return True

    def send(self, message: str) -> bool:
        """Deliver a newline-delimited message to the running instance and wait for ACK."""
        socket = QLocalSocket()
        socket.connectToServer(self._name)
        if not socket.waitForConnected(CONNECT_TIMEOUT_MS):
            return False
        socket.write(message.encode("utf-8") + b"\n")
        socket.flush()
        ok = socket.waitForReadyRead(ACK_TIMEOUT_MS) and bytes(socket.readAll()).startswith(b"ok")
        socket.disconnectFromServer()
        return ok

    def release(self) -> None:
        for client in list(self._clients):
            client.blockSignals(True)
            client.abort()
        self._clients.clear()
        if self._server is not None:
            self._server.blockSignals(True)
            self._server.close()
            self._server = None

    def _accept(self) -> None:
        while self._server is not None and self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            if socket is None:
                continue
            self._clients.add(socket)
            buffer = bytearray()

            def read(socket: QLocalSocket = socket, buffer: bytearray = buffer) -> None:
                buffer.extend(bytes(socket.readAll()))
                while b"\n" in buffer:
                    line, _, rest = bytes(buffer).partition(b"\n")
                    buffer[:] = rest
                    socket.write(b"ok\n")
                    socket.flush()
                    self.message_received.emit(line.decode("utf-8", "replace"))

            def on_disconnected(socket: QLocalSocket = socket) -> None:
                self._clients.discard(socket)
                socket.deleteLater()

            socket.readyRead.connect(read)
            socket.disconnected.connect(on_disconnected)
            if socket.bytesAvailable():
                read()
