# StudioMeyer Memory

<!-- mcp-name: io.studiomeyer/memory -->

Connect MCP clients to the StudioMeyer Memory knowledge graph. This lightweight wrapper uses the MCP stdio transport locally and Streamable HTTP at `https://memory.studiomeyer.io/mcp-base`. Python 3.10+ and [uv](https://docs.astral.sh/uv/) are supported. There are no runtime dependencies beyond the Python standard library. Use version 0.1.1 or later for the StudioMeyer HTTP user-agent.

## Run with uvx

Configure your MCP client to launch the following command and provide a StudioMeyer API key as the `STUDIOMEYER_MEMORY_API_KEY` environment variable.

```json
{
  "command": "uvx",
  "args": ["--from", "studiomeyer-memory-mcp", "studiomeyer-memory-mcp"],
  "env": {
    "STUDIOMEYER_MEMORY_API_KEY": "YOUR_API_KEY"
  }
}
```

Use `--help` or `--version` to inspect the CLI. `--api-key` overrides the environment variable. Prefer the environment variable so the credential stays out of command-line arguments. `--url` accepts an HTTPS endpoint or loopback HTTP for local testing.

The bridge forwards JSON and POST-based SSE messages, including server requests and notifications. It sends client replies in separate HTTP POSTs, carries the negotiated session and protocol headers, and keeps diagnostic output on stderr. Only known read-only MCP methods are retried on transient HTTP/network failures before a response stream has opened. Tool calls are never automatically retried. Standalone GET streams, SSE resumption, automatic session recovery and explicit session DELETE are outside this wrapper's scope. Reconnect the client when a session expires.

See the [repository](https://github.com/studiomeyer-io/studiomeyer-mcp-python) for Claude Desktop, Cursor and VS Code configurations. The source is available under the MIT license.
