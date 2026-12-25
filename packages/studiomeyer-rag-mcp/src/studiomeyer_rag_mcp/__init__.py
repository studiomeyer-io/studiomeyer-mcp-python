"""StudioMeyer RAG MCP bridge."""

from .bridge import main as bridge_main

__version__ = "0.1.0"


def main():
    return bridge_main(
        "StudioMeyer RAG",
        "studiomeyer-rag-mcp",
        "https://rag.studiomeyer.io/mcp",
        "STUDIOMEYER_RAG_API_KEY",
        __version__,
    )
