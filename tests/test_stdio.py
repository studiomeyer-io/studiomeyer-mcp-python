import json
import os
import secrets
import select
import socket
import subprocess
import sys
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest


@pytest.fixture(params=["memory", "rag"])
def package(request):
    name = request.param
    return Path(sys.executable).parent / f"studiomeyer-{name}-mcp", f"STUDIOMEYER_{name.upper()}_API_KEY"


@pytest.fixture
def key():
    return "mock-only-" + secrets.token_hex(16)


def rpc(method, id=1, **params):
    message = {"jsonrpc": "2.0", "method": method}
    if id is not None:
        message["id"] = id
    if params:
        message["params"] = params
    return message


def result(id, **data):
    return {"jsonrpc": "2.0", "id": id, "result": data}


def lines(*messages):
    return "".join(json.dumps(message) + "\n" for message in messages)


class MockServer:
    def __init__(self, key):
        self.key = key
        self.requests = []
        self.counts = Counter()
        self.replied = threading.Event()
        parent = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def send(self, status, body=b"", content_type="application/json", **headers):
                if isinstance(body, dict):
                    body = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)
                self.wfile.flush()

            def do_POST(self):
                message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                method = message.get("method", "client-response")
                parent.requests.append((method, dict(self.headers.items()), message))
                parent.counts[method] += 1
                if self.headers.get("User-Agent") != "StudioMeyer-MCP/0.1.1":
                    self.send(403, {"error": "Unexpected HTTP user-agent"})
                    return
                if self.headers.get("Authorization") != "Bearer " + parent.key:
                    self.send(401, {"error": "Invalid " + self.headers.get("Authorization", "")})
                    return
                if self.path == "/forbidden":
                    self.send(403, {"error": parent.key})
                    return
                if self.path == "/redirect":
                    self.send(307, Location=parent.url + "/mcp")
                    return
                if self.path == "/unavailable":
                    self.send(503, {"error": parent.key})
                    return
                if self.path == "/rate-limit":
                    self.send(429, {"error": parent.key}, **{"Retry-After": "60"})
                    return
                if self.path == "/retry" and parent.counts[method] < 3:
                    self.send(429 if parent.counts[method] == 1 else 503, **{"Retry-After": "1"})
                    return
                if self.path == "/mismatched-id":
                    self.send(200, result("wrong"))
                    return
                if self.path == "/malformed":
                    self.send(200, b"not json")
                    return
                if method.startswith("notifications/"):
                    self.send(202)
                elif method == "client-response":
                    parent.replied.set()
                    self.send(202)
                elif method == "initialize":
                    self.send(200, result(message["id"], protocolVersion="2025-03-26", capabilities={}, serverInfo={"name": "mock", "version": "1"}), **{"Mcp-Session-Id": "mock-session"})
                elif method == "tools/list":
                    self.send(200, result(message["id"], tools=[]))
                elif method == "resources/list":
                    notice = rpc("notifications/message", None, level="info", data="Grüße\nHello")
                    body = b": keepalive\r\nid: 1\r\ndata:\r\n\r\n"
                    body += f"data: {json.dumps(notice)}\r\n\r\n".encode()
                    body += f"event: message\r\ndata: {json.dumps(result(message['id'], resources=[]))}\r\n\r\n".encode()
                    self.send(200, body, "text/event-stream; charset=utf-8")
                elif method == "tools/call" and self.path == "/server-request":
                    # No Content-Length: keep the response open until the client replies.
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.close_connection = True
                    self.wfile.write(f"data: {json.dumps(rpc('roots/list', 'server-1'))}\n\n".encode())
                    self.wfile.flush()
                    completed = parent.replied.wait(5)
                    self.wfile.write(f"data: {json.dumps(result(message['id'], completed=completed))}\n\n".encode())
                    self.wfile.flush()
                elif method == "tools/call" and self.path == "/rpc-error":
                    self.send(200, {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32015, "message": "Remote error " + parent.key, "data": {"echo": parent.key}}})
                elif method == "tools/call" and self.path == "/echo":
                    self.send(200, result(message["id"], echo=parent.key))
                else:
                    self.send(200, result(message["id"], ok=True))

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()


@pytest.fixture
def mock(key):
    server = MockServer(key)
    yield server
    server.close()


def environment(package, value):
    env = os.environ.copy()
    env.pop("STUDIOMEYER_MEMORY_API_KEY", None)
    env.pop("STUDIOMEYER_RAG_API_KEY", None)
    if value is not None:
        env[package[1]] = value
    return env


def invoke(package, key=None, args=(), messages=""):
    return subprocess.run([str(package[0]), *args], env=environment(package, key), input=messages,
                          text=True, encoding="utf-8", capture_output=True, timeout=15)


def output(process):
    assert process.returncode == 0
    return [json.loads(line) for line in process.stdout.splitlines()]


def test_cli(package):
    version = invoke(package, args=("--version",))
    assert version.returncode == 0
    assert version.stdout.strip() == f"{package[0].name} 0.1.1"
    assert not version.stderr
    help = invoke(package, args=("--help",))
    assert help.returncode == 0
    assert package[1] in help.stdout
    assert "--url" in help.stdout and "--api-key" in help.stdout
    assert not help.stderr


def test_missing_key(package):
    process = invoke(package, messages=lines(rpc("initialize")))
    assert process.returncode == 2
    assert not process.stdout
    assert package[1] in process.stderr


def test_secret_not_in_argument_error(package, key):
    process = invoke(package, args=("--api-key", key, key))
    assert process.returncode == 2
    assert key not in process.stderr + process.stdout


def test_url_validation(package, key):
    process = invoke(package, key, ("--url", "http://example.com/mcp"))
    assert process.returncode == 2
    assert not process.stdout
    assert "HTTPS" in process.stderr


def test_stdio_json_sse_notification_and_session(package, mock):
    process = invoke(package, mock.key, ("--url", mock.url + "/mcp"), lines(
        rpc("initialize", "init", protocolVersion="2025-03-26", capabilities={}, clientInfo={"name": "test", "version": "1"}),
        rpc("notifications/initialized", None), rpc("tools/list", 2), rpc("resources/list", 3)))
    messages = output(process)
    assert len(messages) == 4
    replies = {message["id"]: message for message in messages if "id" in message}
    assert replies["init"]["result"]["protocolVersion"] == "2025-03-26"
    assert replies[2] == result(2, tools=[])
    assert replies[3] == result(3, resources=[])
    assert rpc("notifications/message", None, level="info", data="Grüße\nHello") in messages
    assert not process.stderr
    assert [row[0] for row in mock.requests[:2]] == ["initialize", "notifications/initialized"]
    for method, headers, _ in mock.requests:
        normalized = {name.lower(): value for name, value in headers.items()}
        assert normalized["authorization"] == "Bearer " + mock.key
        assert normalized["accept"] == "application/json, text/event-stream"
        assert normalized["user-agent"] == "StudioMeyer-MCP/0.1.1"
        if method != "initialize":
            assert normalized["mcp-session-id"] == "mock-session"
            assert normalized["mcp-protocol-version"] == "2025-03-26"
        else:
            assert "mcp-session-id" not in normalized


def test_key_override(package, mock):
    process = invoke(package, "invalid-placeholder", ("--url", mock.url + "/mcp", "--api-key", mock.key), lines(rpc("tools/list")))
    assert output(process) == [result(1, tools=[])]


@pytest.mark.parametrize("status,path", [(401, "/mcp"), (403, "/forbidden"), (307, "/redirect")])
def test_http_errors(package, mock, status, path):
    value = mock.key if status != 401 else "invalid-" + mock.key
    process = invoke(package, value, ("--url", mock.url + path), lines(rpc("tools/list", "request-id")))
    messages = output(process)
    assert len(messages) == 1
    error = messages[0]["error"]
    assert error["data"]["httpStatus"] == status
    assert messages[0]["id"] == "request-id"
    assert f"HTTP {status}" in error["message"]
    assert mock.key not in process.stdout + process.stderr
    assert len(mock.requests) == 1


def test_retry_read_only(package, mock):
    start = time.monotonic()
    process = invoke(package, mock.key, ("--url", mock.url + "/retry"), lines(rpc("tools/list")))
    assert output(process) == [result(1, tools=[])]
    assert mock.counts["tools/list"] == 3
    assert time.monotonic() - start >= 2


def test_rate_limit_retry_after_cap(package, mock):
    process = invoke(package, mock.key, ("--url", mock.url + "/rate-limit"), lines(rpc("tools/list")))
    error = output(process)[0]["error"]
    assert error["data"]["httpStatus"] == 429
    assert "Retry-After" in error["message"]
    assert mock.counts["tools/list"] == 1


@pytest.mark.parametrize("path,status", [("/unavailable", 503), ("/rate-limit", 429)])
def test_no_write_retry(package, mock, path, status):
    process = invoke(package, mock.key, ("--url", mock.url + path), lines(rpc("tools/call", 8, name="mock_write")))
    message, = output(process)
    assert message["id"] == 8
    assert message["error"]["data"]["httpStatus"] == status
    assert mock.counts["tools/call"] == 1
    if status == 503:
        assert "may have succeeded" in message["error"]["message"]


def test_retry_exhausted(package, mock):
    process = invoke(package, mock.key, ("--url", mock.url + "/unavailable"), lines(rpc("tools/list", 4)))
    message, = output(process)
    assert message["id"] == 4
    assert message["error"]["data"]["httpStatus"] == 503
    assert mock.counts["tools/list"] == 3


def test_network_error(package, key):
    # Bind without listening to reserve a port that refuses connections.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
        process = invoke(package, key, ("--url", url), lines(rpc("tools/call", 5, name="mock_write")))
    message, = output(process)
    assert message["id"] == 5
    assert message["error"]["code"] == -32001
    assert "may have succeeded" in message["error"]["message"]
    assert key not in process.stdout + process.stderr


@pytest.mark.parametrize("path", ["/rpc-error", "/echo"])
def test_remote_secret_redacted(package, mock, path):
    process = invoke(package, mock.key, ("--url", mock.url + path), lines(rpc("tools/call", 6, name="mock")))
    message, = output(process)
    assert message["id"] == 6
    assert mock.key not in process.stdout + process.stderr
    assert "[redacted]" in process.stdout
    if path == "/rpc-error":
        assert message["error"]["code"] == -32015


def test_failed_notification_no_stdout(package, mock):
    process = invoke(package, mock.key, ("--url", mock.url + "/forbidden"), lines(rpc("notifications/initialized", None)))
    assert output(process) == []
    assert "HTTP 403" in process.stderr
    assert mock.key not in process.stderr


@pytest.mark.parametrize("path", ["/mismatched-id", "/malformed"])
def test_bad_remote_response(package, mock, path):
    process = invoke(package, mock.key, ("--url", mock.url + path), lines(rpc("tools/list", 19)))
    message, = output(process)
    assert message["id"] == 19
    assert "error" in message


def test_malformed_stdin(package, mock):
    process = invoke(package, mock.key, ("--url", mock.url + "/mcp"), "not json\n{}\n")
    assert [message["error"]["code"] for message in output(process)] == [-32700, -32600]
    assert not mock.requests


def test_server_initiated_sse_request_and_client_response(package, mock):
    process = subprocess.Popen([str(package[0]), "--url", mock.url + "/server-request"],
                               env=environment(package, mock.key), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        process.stdin.write(lines(rpc("tools/call", 9, name="mock")))
        process.stdin.flush()
        assert select.select([process.stdout], [], [], 5)[0]
        message = json.loads(process.stdout.readline())
        assert message == rpc("roots/list", "server-1")
        process.stdin.write(lines(result("server-1", roots=[])))
        process.stdin.flush()
        assert select.select([process.stdout], [], [], 5)[0]
        assert json.loads(process.stdout.readline()) == result(9, completed=True)
        process.stdin.close()
        assert process.wait(timeout=5) == 0
        assert process.stderr.read() == ""
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)
        for stream in (process.stdin, process.stdout, process.stderr):
            stream.close()
