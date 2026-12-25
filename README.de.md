# StudioMeyer MCP für Python

[English](README.md) | Deutsch

Verbinde lokale MCP-Clients über stdio per `uvx` mit StudioMeyer Memory und StudioMeyer RAG. Beide Pakete nutzen Python ab 3.10 und die Standardbibliothek. Verwende mindestens Version 0.1.1 für den StudioMeyer-HTTP-User-Agent.

| Server | PyPI-Paket | MCP-Registry-Name |
| --- | --- | --- |
| StudioMeyer Memory | [studiomeyer-memory-mcp](https://pypi.org/project/studiomeyer-memory-mcp/) | `io.studiomeyer/memory` |
| StudioMeyer RAG | [studiomeyer-rag-mcp](https://pypi.org/project/studiomeyer-rag-mcp/) | `io.studiomeyer/rag` |

Installiere [uv](https://docs.astral.sh/uv/getting-started/installation/) und stelle sicher, dass `uvx` im PATH des Clients verfügbar ist. Für jeden konfigurierten Server brauchst du einen gültigen StudioMeyer-API-Schlüssel.

## Claude Desktop

Öffne Einstellungen > Entwickler > Konfiguration bearbeiten (`claude_desktop_config.json`). Ergänze einen oder beide Server-Einträge unter `mcpServers`. Ersetze die Platzhalter lokal und starte Claude Desktop neu.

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

Verwende dieselbe JSON-Konfiguration in `~/.cursor/mcp.json` (global) oder `.cursor/mcp.json` (Projekt). Aktiviere die Server in den MCP-Einstellungen von Cursor. Bewahre echte Schlüssel nur in einer privaten lokalen Konfiguration auf.

## VS Code

Verwende `.vscode/mcp.json` im Projekt oder öffne die globale Konfiguration über **MCP: Open User Configuration** in der Befehlspalette. VS Code fragt die Schlüssel mit verdeckter Eingabe ab.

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

## CLI und Transport

```sh
uvx --from studiomeyer-memory-mcp studiomeyer-memory-mcp --version
uvx --from studiomeyer-rag-mcp studiomeyer-rag-mcp --help
```

Setze `STUDIOMEYER_MEMORY_API_KEY` oder `STUDIOMEYER_RAG_API_KEY` in der Prozessumgebung. `--api-key` überschreibt die Umgebungsvariable. Sie ist vorzuziehen, weil Kommandozeilenargumente lokal sichtbar sein können. `--url` überschreibt den voreingestellten HTTPS-Endpunkt (`https://memory.studiomeyer.io/mcp-base` oder `https://rag.studiomeyer.io/mcp`). HTTP ist nur für `localhost` und `127.0.0.1` für Tests zulässig. Weiterleitungen und HTTP-Proxys aus der Prozessumgebung sind deaktiviert.

Die Bridge überträgt einzelne UTF-8-JSON-RPC-Nachrichten, verarbeitet JSON- und POST-SSE-Antworten und sendet die ausgehandelten MCP-Session- und Protokoll-Header. Während regulärer Anfragen leitet sie SSE-Serveranfragen und Benachrichtigungen weiter. Die Client-Antworten sendet sie über separate HTTP-POSTs. Benachrichtigungen mit HTTP 202 erzeugen keine stdout-Antwort. Die Zeitlimits für Verbindungsaufbau und Socket-Lesevorgänge betragen 30 Sekunden, die Größenbegrenzung pro Antwortstrom 16 MiB. Bei HTTP 429, 5xx oder Verbindungsproblemen vor Beginn des Antwortstroms wiederholt sie ausschließlich eindeutig lesende MCP-Methoden bis zu dreimal insgesamt, mit Backoff und Beachtung des Retry-After-Headers bis 15 Sekunden. `tools/call` und andere potenziell zustandsändernde Aufrufe werden einmal gesendet. Prüfe bei unklarem Ausgang den Zustand des Vorgangs vor einer Wiederholung.

Eigenständige GET-SSE-Ströme, SSE-Wiederaufnahme, automatische Session-Wiederherstellung und explizites Session-DELETE liegen außerhalb des Umfangs von Version 0.1.x. Verbinde den lokalen Client nach Ablauf einer Session erneut. Die Initialisierung erfolgt synchron, reguläre Anfragen können parallel laufen.

## Entwicklung

Die Installations-, Test- und Build-Befehle stehen im [englischen README](README.md#development). Die Pakete enthalten zwei identische Transportmodule für eine unabhängige Installation. Ein Test prüft die Gleichheit. Die Python-Standardbibliothek bietet HTTPS, HTTP-Streaming, JSON und CLI-Unterstützung und ermöglicht schlanke `uvx`-Installationen ohne zusätzliche Laufzeitabhängigkeiten.

[MIT-Lizenz](LICENSE) | [StudioMeyer](https://studiomeyer.io)
