# StudioMeyer MCP for Python

English | [Deutsch](README.de.md)

Connect local MCP clients to StudioMeyer Memory and StudioMeyer RAG over stdio using `uvx`. Both packages use Python 3.10+ and the standard library. Use version 0.1.1 or later for the StudioMeyer HTTP user-agent.

| Server | PyPI package | MCP Registry name |
| --- | --- | --- |
| StudioMeyer Memory | [studiomeyer-memory-mcp](https://pypi.org/project/studiomeyer-memory-mcp/) | `io.studiomeyer/memory` |
| StudioMeyer RAG | [studiomeyer-rag-mcp](https://pypi.org/project/studiomeyer-rag-mcp/) | `io.studiomeyer/rag` |

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and ensure `uvx` is on your client's PATH. Use a valid StudioMeyer API key for each server you configure.

## Claude Desktop

Open Settings > Developer > Edit Config (`claude_desktop_config.json`). Add either or both server entries to `mcpServers` (preserve any existing entries). Replace the placeholder values locally and restart Claude Desktop.

```json
{
  "mcpServers": {
    "studiomeyer-memory": {
      "command": "uvx",
      "args": [
        "--from",
        "studiomeyer-memory-mcp",
        "studiomeyer-memory-mcp"
      ],
      "env": {
        "STUDIOMEYER_MEMORY_API_KEY": "YOUR_API_KEY"
      }
    },
    "studiomeyer-rag": {
      "command": "uvx",
      "args": [
        "--from",
        "studiomeyer-rag-mcp",
        "studiomeyer-rag-mcp"
      ],
      "env": {
        "STUDIOMEYER_RAG_API_KEY": "YOUR_API_KEY"
      }
    }
  }
}
```

## Cursor

Use the same JSON configuration in `~/.cursor/mcp.json` (global) or `.cursor/mcp.json` (project). In Cursor, open MCP settings to enable the servers. Keep real keys in a private local configuration.

## VS Code

Use `.vscode/mcp.json` in the workspace or run **MCP: Open User Configuration** from the Command Palette for global configuration. VS Code prompts for the keys with masked input.

```json
{
  "inputs": [
    {
      "type": "promptString",
      "id": "studiomeyer-memory-key",
      "description": "StudioMeyer Memory API key",
      "password": true
    },
    {
      "type": "promptString",
      "id": "studiomeyer-rag-key",
      "description": "StudioMeyer RAG API key",
      "password": true
    }
  ],
  "servers": {
    "studiomeyer-memory": {
      "type": "stdio",
      "command": "uvx",
      "args": [
        "--from",
        "studiomeyer-memory-mcp",
        "studiomeyer-memory-mcp"
      ],
      "env": {
        "STUDIOMEYER_MEMORY_API_KEY": "${input:studiomeyer-memory-key}"
      }
    },
    "studiomeyer-rag": {
      "type": "stdio",
      "command": "uvx",
      "args": [
        "--from",
        "studiomeyer-rag-mcp",
        "studiomeyer-rag-mcp"
      ],
      "env": {
        "STUDIOMEYER_RAG_API_KEY": "${input:studiomeyer-rag-key}"
      }
    }
  }
}
```

## CLI and transport behavior

```sh
uvx --from studiomeyer-memory-mcp studiomeyer-memory-mcp --version
uvx --from studiomeyer-rag-mcp studiomeyer-rag-mcp --help
```

Set `STUDIOMEYER_MEMORY_API_KEY` or `STUDIOMEYER_RAG_API_KEY` in the process environment. `--api-key` overrides the environment variable, which is preferred because command-line arguments can be visible locally. `--url` overrides the default HTTPS endpoint (`https://memory.studiomeyer.io/mcp-base` or `https://rag.studiomeyer.io/mcp`). HTTP is accepted only for `localhost` and `127.0.0.1` for testing. Redirects and environment HTTP proxies are disabled.

The bridge forwards individual UTF-8 JSON-RPC messages, handles JSON and POST SSE responses, and sends the negotiated MCP session and protocol headers. SSE server requests and notifications are forwarded during ordinary requests, and client replies are posted separately. Notifications accepted with HTTP 202 produce no stdout response. The connection timeout and socket read timeout are 30 seconds; each response stream is limited to 16 MiB. Only explicitly read-only MCP methods are retried on HTTP 429, 5xx or connection errors before a response stream opens, with up to three attempts and backoff (Retry-After is respected up to 15 seconds). `tools/call` and other potentially state-changing operations are sent once. On uncertain failures, inspect the operation's outcome before retrying.

Standalone GET SSE streams, resumable SSE, automatic session recovery and explicit session DELETE are outside the scope of version 0.1.x. Reconnect the local client after session expiration. The initialization exchange is synchronous; ordinary requests may run concurrently.

## Development

```sh
python -m venv .venv
.venv/bin/python -m pip install pytest build twine
.venv/bin/python -m pip install -e packages/studiomeyer-memory-mcp -e packages/studiomeyer-rag-mcp
.venv/bin/python -m pytest -q
.venv/bin/python -m build --outdir dist packages/studiomeyer-memory-mcp
.venv/bin/python -m build --outdir dist packages/studiomeyer-rag-mcp
.venv/bin/python -m twine check --strict dist/*
```

Each package has an identical transport module so it can be installed independently. A test checks that the two copies remain identical. There are no runtime dependencies. The standard library provides HTTPS, HTTP streaming, JSON and CLI support, keeping cold `uvx` installations small.

[MIT license](LICENSE) | [StudioMeyer](https://studiomeyer.io)
