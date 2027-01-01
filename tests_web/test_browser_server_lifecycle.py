"""Each browser case can finish without leaving a server or waiting half a second."""
import socket
from socketserver import BaseServer
from urllib.request import urlopen

import pytest

from tests_web._server import StaticSubpathServer


def test_stop_waits_for_a_short_poll_without_leaving_the_server_open(tmp_path, monkeypatch):
    root = tmp_path / "virtual-lab"
    root.mkdir()
    (root / "index.html").write_bytes(b"isolated PyDAQ test origin")
    intervals = []
    original_serve = BaseServer.serve_forever

    def observe_poll(server, poll_interval=.5):
        intervals.append(poll_interval)
        return original_serve(server, poll_interval=poll_interval)

    monkeypatch.setattr(BaseServer, "serve_forever", observe_poll)
    with StaticSubpathServer(root) as active:
        with StaticSubpathServer(root) as closing:
            assert active.base_url != closing.base_url
            with urlopen(closing.base_url, timeout=5) as response:
                assert response.read() == b"isolated PyDAQ test origin"
            closed_port = closing.port

        with pytest.raises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.1", closed_port), timeout=1).close()
        with urlopen(active.base_url, timeout=5) as response:
            assert response.read() == b"isolated PyDAQ test origin"

    assert len(intervals) == 2
    assert all(0 < interval <= .05 for interval in intervals)
