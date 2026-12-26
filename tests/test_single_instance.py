"""Tests for SingleInstance (QLocalServer / QLocalSocket) across two real processes."""

from __future__ import annotations

import subprocess
import sys
import uuid

from deskwah.platform.single_instance import SingleInstance


def test_single_instance_acquire_send_and_release(qtbot) -> None:
    name = f"deskwah-test-{uuid.uuid4().hex}"
    primary = SingleInstance(name=name)

    try:
        assert primary.acquire() is True

        received: list[str] = []
        primary.message_received.connect(received.append)

        child_code = (
            "from PySide6.QtCore import QCoreApplication; "
            "from deskwah.platform.single_instance import SingleInstance; "
            "app = QCoreApplication([]); "
            f"peer = SingleInstance({name!r}); "
            "acquired = peer.acquire(); "
            "sent = peer.send('wake'); "
            "raise SystemExit(0 if (not acquired and sent) else 1)"
        )

        with qtbot.waitSignal(primary.message_received, timeout=5000):
            proc = subprocess.Popen([sys.executable, "-c", child_code])

        assert proc.wait(timeout=5) == 0
        assert received == ["wake"]
    finally:
        primary.release()

    # Once released, a fresh instance can acquire again
    replacement = SingleInstance(name=name)
    try:
        assert replacement.acquire() is True
    finally:
        replacement.release()
