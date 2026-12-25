"""A dependency-free stdio to Streamable HTTP MCP transport."""

import argparse
import http.client
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

TIMEOUT = 30
MAX_ATTEMPTS = 3
MAX_RETRY_AFTER = 15
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
# Tool calls can have side effects, even when their names suggest otherwise.
RETRYABLE_METHODS = frozenset({
    "ping", "tools/list", "resources/list", "resources/templates/list",
    "resources/read", "prompts/list", "prompts/get",
})
NETWORK_ERRORS = (OSError, http.client.HTTPException, ValueError)


class BridgeError(Exception):
    """An error containing only safe, locally generated text."""

    def __init__(self, message, code=-32000, status=None):
        super().__init__(message)
        self.code = code
        self.status = status


class SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default error can echo an argument containing a credential.
        super().error("Invalid arguments. See --help.")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_url(url):
    try:
        parsed = urllib.parse.urlsplit(url)
        port = parsed.port
        if (
            not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment
            or any(ord(char) <= 32 or ord(char) >= 127 for char in url)
            or (port is not None and port == 0)
        ):
            raise ValueError
        if parsed.scheme == "https":
            return url
        if parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}:
            return url
    except ValueError:
        pass
    raise BridgeError("Invalid URL. Use HTTPS, or HTTP to localhost/127.0.0.1 for testing.")


def retry_delay(header, attempt, now=None):
    fallback = 0.5 * 2 ** attempt
    if not header:
        return fallback
    try:
        header = header.strip()
        if header.isascii() and header.isdecimal():
            delay = int(header)
        else:
            date = parsedate_to_datetime(header)
            delay = (date - (now or datetime.now(timezone.utc))).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return fallback
    if delay > MAX_RETRY_AFTER:
        raise BridgeError("Server Retry-After exceeds 15 seconds. Retry later.")
    return max(fallback, delay)


def http_error(status, retryable, session_id):
    messages = {
        401: "Invalid or missing API key.",
        403: "Access denied. Check the API key permissions.",
        429: "Rate limit reached. Retry later.",
    }
    if status == 404 and session_id:
        message = "MCP session may have expired. Reconnect the client."
    elif status >= 500:
        message = "StudioMeyer service is temporarily unavailable."
        if not retryable:
            message += " The operation may have succeeded. Check its state before retrying."
    else:
        message = messages.get(status, "Unexpected HTTP response from StudioMeyer.")
    return BridgeError(f"HTTP {status}: {message}", status=status)


def network_error(retryable):
    message = "Network error or timeout contacting StudioMeyer."
    if not retryable:
        message += " The operation may have succeeded. Check its state before retrying."
    return BridgeError(message, code=-32001)


def reject_constant(value):
    raise ValueError("Invalid JSON constant")


def parse_json(data):
    try:
        if isinstance(data, bytes):
            data = data.decode("utf-8")
        return json.loads(data, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        raise BridgeError("Invalid JSON message.", code=-32700) from None


def valid_id(value):
    return value is None or type(value) in (str, int)


def message_kind(message):
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return None
    if "id" in message and not valid_id(message["id"]):
        return None
    if "method" in message:
        if (
            not isinstance(message["method"], str)
            or "result" in message or "error" in message
        ):
            return None
        if "params" in message and not isinstance(message["params"], (dict, list)):
            return None
        return "request" if "id" in message else "notification"
    if "id" in message and (("result" in message) != ("error" in message)):
        if "error" in message:
            error = message["error"]
            if (
                not isinstance(error, dict) or type(error.get("code")) is not int
                or not isinstance(error.get("message"), str)
            ):
                return None
        return "response"
    return None


def sse_messages(response):
    """Read SSE events incrementally, including multiline data and keepalives."""
    data = []
    size = 0
    while True:
        line = response.readline(MAX_RESPONSE_BYTES - size + 1)
        size += len(line)
        if size > MAX_RESPONSE_BYTES:
            raise BridgeError("MCP response exceeded the size limit.")
        if not line:
            break
        line = line.rstrip(b"\r\n")
        if not line:
            if data and any(data):
                yield parse_json(b"\n".join(data))
            data.clear()
        elif line == b"data":
            data.append(b"")
        elif line.startswith(b"data:"):
            data.append(line[5:].removeprefix(b" "))
    if data and any(data):
        yield parse_json(b"\n".join(data))


def response_messages(response):
    media_type = response.headers.get_content_type()
    if media_type == "text/event-stream":
        yield from sse_messages(response)
    elif media_type == "application/json":
        data = response.read(MAX_RESPONSE_BYTES + 1)
        if len(data) > MAX_RESPONSE_BYTES:
            raise BridgeError("MCP response exceeded the size limit.")
        yield parse_json(data)
    else:
        raise BridgeError("Unexpected MCP response content type.")


def redact(value, key):
    if isinstance(value, str):
        return value.replace(key, "[redacted]")
    if isinstance(value, list):
        return [redact(item, key) for item in value]
    if isinstance(value, dict):
        return {name.replace(key, "[redacted]"): redact(item, key) for name, item in value.items()}
    return value


class Bridge:
    def __init__(self, url, api_key, output=None, *, user_agent="StudioMeyer-MCP"):
        self.url = url
        self.api_key = api_key
        self.user_agent = user_agent
        self.output = output if output is not None else sys.stdout.buffer
        self.output_lock = threading.Lock()
        self.session_lock = threading.Lock()
        self.session_id = None
        self.protocol_version = None
        # Explicit URLs only. Redirects and environment proxies are disabled.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def emit(self, message):
        # Keep the JSON-RPC envelope and request ID intact, even for short keys.
        safe = dict(message)
        for field in ("result", "params"):
            if field in safe:
                safe[field] = redact(safe[field], self.api_key)
        if "error" in message:
            # Keep JSON-RPC error field names valid as well.
            safe["error"] = {
                "code": message["error"]["code"],
                "message": redact(message["error"]["message"], self.api_key),
            }
            if "data" in message["error"]:
                safe["error"]["data"] = redact(message["error"]["data"], self.api_key)
        text = json.dumps(safe, ensure_ascii=True, allow_nan=False)
        with self.output_lock:
            self.output.write(text.encode("utf-8") + b"\n")
            self.output.flush()

    def log(self, message):
        print(message.replace(self.api_key, "[redacted]"), file=sys.stderr, flush=True)

    def emit_error(self, request_id, error):
        payload = {"code": error.code, "message": str(error)}
        if error.status is not None:
            payload["data"] = {"httpStatus": error.status}
        self.emit({"jsonrpc": "2.0", "id": request_id, "error": payload})

    def headers(self, initialize):
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": self.user_agent,
        }
        with self.session_lock:
            if initialize:
                self.session_id = None
                self.protocol_version = None
            if self.session_id:
                headers["Mcp-Session-Id"] = self.session_id
            if self.protocol_version:
                headers["MCP-Protocol-Version"] = self.protocol_version
        return headers

    def update_session(self, response, message):
        session_id = response.headers.get("Mcp-Session-Id")
        result = message.get("result")
        if not isinstance(result, dict):
            return
        version = result.get("protocolVersion")
        if session_id and any(not 33 <= ord(char) <= 126 for char in session_id):
            raise BridgeError("Invalid MCP session identifier.")
        if not isinstance(version, str) or not version or any(not 33 <= ord(char) <= 126 for char in version):
            raise BridgeError("Invalid MCP protocol version in initialize response.")
        with self.session_lock:
            self.session_id = session_id
            self.protocol_version = version

    def post(self, message, kind):
        method = message.get("method")
        initialize = method == "initialize"
        retryable = kind == "request" and method in RETRYABLE_METHODS
        headers = self.headers(initialize)
        request = urllib.request.Request(
            self.url, data=json.dumps(message, ensure_ascii=True, allow_nan=False).encode("utf-8"),
            headers=headers, method="POST",
        )
        for attempt in range(MAX_ATTEMPTS):
            try:
                response = self.opener.open(request, timeout=TIMEOUT)
            except urllib.error.HTTPError as error:
                with error:
                    status = error.code
                    retry_after = error.headers.get("Retry-After")
                if retryable and (status == 429 or 500 <= status < 600) and attempt + 1 < MAX_ATTEMPTS:
                    try:
                        delay = retry_delay(retry_after, attempt)
                    except BridgeError as exc:
                        raise BridgeError(f"HTTP {status}: {exc}", status=status) from None
                    time.sleep(delay)
                    continue
                raise http_error(status, retryable, headers.get("Mcp-Session-Id")) from None
            except NETWORK_ERRORS:
                if retryable and attempt + 1 < MAX_ATTEMPTS:
                    time.sleep(retry_delay(None, attempt))
                    continue
                raise network_error(retryable) from None

            # Once a stream is open, a failure may have happened after delivery of
            # server messages. Never replay that POST automatically.
            try:
                with response:
                    if kind != "request":
                        return
                    if response.status == 202:
                        raise BridgeError("HTTP 202 contained no JSON-RPC response.", status=202)
                    for incoming in response_messages(response):
                        incoming_kind = message_kind(incoming)
                        if incoming_kind == "response" and incoming["id"] == message["id"]:
                            if initialize and "result" in incoming:
                                self.update_session(response, incoming)
                            self.emit(incoming)
                            return
                        if incoming_kind in {"notification", "request"}:
                            self.emit(incoming)
                    raise BridgeError("MCP response did not contain the matching JSON-RPC ID.")
            except NETWORK_ERRORS:
                raise network_error(retryable) from None

    def handle(self, message, kind):
        try:
            self.post(message, kind)
        except BridgeError as error:
            if kind == "request":
                self.emit_error(message["id"], error)
            else:
                self.log(str(error))
        except Exception:
            # Never include exceptions, URLs, headers, or remote bodies in logs.
            error = BridgeError("Unexpected MCP transport error.")
            if kind == "request":
                self.emit_error(message["id"], error)
            else:
                self.log(str(error))

    def run(self, source):
        # Initialize synchronously so subsequent requests see the negotiated
        # session. Other requests may stream concurrently with client replies
        # to server-initiated requests and with cancellation notifications.
        with ThreadPoolExecutor(max_workers=4) as requests, ThreadPoolExecutor(max_workers=1) as control:
            for line in source:
                if not line.strip():
                    continue
                try:
                    message = parse_json(line)
                except BridgeError as error:
                    self.emit_error(None, error)
                    continue
                kind = message_kind(message)
                if kind is None:
                    self.emit_error(None, BridgeError("Invalid JSON-RPC message.", code=-32600))
                elif message.get("method") in {"initialize", "notifications/initialized"}:
                    self.handle(message, kind)
                elif kind == "request":
                    requests.submit(self.handle, message, kind)
                else:
                    control.submit(self.handle, message, kind)


def main(display_name, command, default_url, env_var, version):
    parser = SafeArgumentParser(prog=command, description=f"{display_name} MCP stdio bridge.", allow_abbrev=False)
    parser.add_argument("--version", action="version", version=f"{command} {version}")
    parser.add_argument("--url", default=default_url, help="MCP HTTPS endpoint (loopback HTTP for tests).")
    parser.add_argument("--api-key", help=f"API key (prefer the {env_var} environment variable).")
    args = parser.parse_args()
    key = args.api_key if args.api_key is not None else os.environ.get(env_var, "")
    try:
        if not key:
            raise BridgeError(f"API key required. Set {env_var} or pass --api-key.")
        if any(not 33 <= ord(char) <= 126 for char in key):
            raise BridgeError("API key contains invalid characters.")
        url = validate_url(args.url)
        Bridge(url, key, user_agent=f"StudioMeyer-MCP/{version}").run(sys.stdin.buffer)
    except BridgeError as error:
        print(str(error), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    except Exception:
        print("Unexpected MCP transport error.", file=sys.stderr)
        return 1
    return 0
