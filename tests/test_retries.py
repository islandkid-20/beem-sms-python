"""
Tests that one send_sms call never sends an SMS twice

They count the requests a local server receives, because mocking the session
would skip the retry logic.
"""

import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from beem_sms import APIError, BeemSMSClient, NetworkError


class FakeBeem(BaseHTTPRequestHandler):
    """Answers with the queued actions and counts the requests"""

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.received += 1
        action = self.server.actions.pop(0)
        if action == "timeout":
            time.sleep(0.6)
            return
        if action == "drop":
            return
        self.send_response(action)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


@pytest.fixture
def beem(monkeypatch):
    """Run a local stand-in for Beem"""
    monkeypatch.setattr("urllib3.util.retry.Retry.sleep", lambda *args: None)
    server = HTTPServer(("127.0.0.1", 0), FakeBeem)
    server.received = 0
    server.actions = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def send(url, max_retries=3):
    with BeemSMSClient(
        "key", "secret", base_url=url, timeout=0.3, max_retries=max_retries
    ) as client:
        return client.send_sms("TestApp", "+255712345678", "Test message")


def url_of(server):
    return f"http://127.0.0.1:{server.server_port}/"


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_server_error_is_not_repeated(beem, status):
    beem.actions = [status] * 4
    with pytest.raises(APIError, match="may have been sent"):
        send(url_of(beem))
    assert beem.received == 1


def test_timeout_is_not_repeated(beem):
    beem.actions = ["timeout"] * 4
    with pytest.raises(NetworkError, match="timeout.*may have been sent"):
        send(url_of(beem))
    assert beem.received == 1


def test_dropped_connection_is_not_repeated(beem):
    beem.actions = ["drop"] * 4
    with pytest.raises(NetworkError, match="Connection failed"):
        send(url_of(beem))
    assert beem.received == 1


def test_rate_limit_is_repeated(beem):
    beem.actions = [429, 429, 200]
    assert send(url_of(beem)).success is True
    assert beem.received == 3


def test_rate_limit_gives_up(beem):
    beem.actions = [429] * 3
    with pytest.raises(APIError, match="Rate limit exceeded"):
        send(url_of(beem), max_retries=2)
    assert beem.received == 3


def test_failed_connection_is_repeated(beem, monkeypatch):
    """A connection that never opened cannot have sent anything"""
    connect = socket.socket.connect
    attempts = []

    def flaky(self, address):
        attempts.append(address)
        if len(attempts) == 1:
            raise ConnectionRefusedError()
        return connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", flaky)
    beem.actions = [200]
    assert send(url_of(beem)).success is True
    assert len(attempts) == 2
    assert beem.received == 1
