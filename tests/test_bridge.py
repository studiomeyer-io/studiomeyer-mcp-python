import importlib
import io
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest


@pytest.fixture(params=["memory", "rag"])
def bridge(request):
    return importlib.import_module(f"studiomeyer_{request.param}_mcp.bridge")


def test_transport_copies_match():
    root = Path(__file__).resolve().parents[1] / "packages"
    copies = [(root / f"studiomeyer-{name}-mcp" / "src" / f"studiomeyer_{name}_mcp" / "bridge.py").read_bytes() for name in ("memory", "rag")]
    assert copies[0] == copies[1]


@pytest.mark.parametrize("url", ["https://example.com/mcp", "http://localhost:8000/mcp", "http://127.0.0.1:8000/mcp"])
def test_valid_url(bridge, url):
    assert bridge.validate_url(url) == url


@pytest.mark.parametrize("url", [
    "http://example.com/mcp", "https://user:pass@example.com/mcp", "https://example.com/mcp?token=placeholder",
    "https://example.com/mcp#fragment", "https://example.com:bad/mcp", "https:///mcp",
    "file:///mcp", "http://localhost.example.com/mcp", "https://example.com\r\n/mcp",
])
def test_invalid_url(bridge, url):
    with pytest.raises(bridge.BridgeError):
        bridge.validate_url(url)


def test_retry_after(bridge):
    now = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
    assert bridge.retry_delay(None, 0, now) == 0.5
    assert bridge.retry_delay("nonsense", 1, now) == 1
    assert bridge.retry_delay("2", 0, now) == 2
    assert bridge.retry_delay("Fri, 25 Dec 2026 12:00:04 GMT", 0, now) == 4
    assert bridge.retry_delay("Fri, 25 Dec 2026 11:59:54 GMT", 0, now) == 0.5
    with pytest.raises(bridge.BridgeError):
        bridge.retry_delay("16", 0, now)


def test_sse_multiple_data_lines(bridge):
    stream = io.BytesIO(b': heartbeat\r\nid: 1\r\ndata:\r\n\r\nevent: message\r\ndata: {"jsonrpc":"2.0",\r\ndata: "id":7,"result":{}}\r\n\r\n')
    assert list(bridge.sse_messages(stream)) == [{"jsonrpc": "2.0", "id": 7, "result": {}}]


def test_size_limit(bridge, monkeypatch):
    monkeypatch.setattr(bridge, "MAX_RESPONSE_BYTES", 8)
    with pytest.raises(bridge.BridgeError, match="size limit"):
        list(bridge.sse_messages(io.BytesIO(b"data: 123456789\n\n")))


@pytest.mark.parametrize("raw", [b"{", b"\xff", b'{"x": NaN}'])
def test_invalid_json(bridge, raw):
    with pytest.raises(bridge.BridgeError) as error:
        bridge.parse_json(raw)
    assert error.value.code == -32700


def test_invalid_rpc(bridge):
    for message in ([], {"jsonrpc": "2.0", "id": True, "method": "ping"}, {"jsonrpc": "2.0", "id": 2, "error": {"message": "bad"}}):
        assert bridge.message_kind(message) is None


def test_redaction_preserves_rpc_envelope(bridge):
    output = io.BytesIO()
    transport = bridge.Bridge("https://example.com/mcp", "id", output)
    transport.emit({"jsonrpc": "2.0", "id": "my-id", "error": {"code": -32000, "message": "id", "data": {"id": "id"}}})
    result = json.loads(output.getvalue())
    assert result["id"] == "my-id"
    assert result["error"] == {"code": -32000, "message": "[redacted]", "data": {"[redacted]": "[redacted]"}}
