"""StudioMeyer Memory MCP bridge."""

from .bridge import main as bridge_main

__version__ = "0.1.1"


def main():
    return bridge_main(
        "StudioMeyer Memory",
        "studiomeyer-memory-mcp",
        "https://memory.studiomeyer.io/mcp-base",
        "STUDIOMEYER_MEMORY_API_KEY",
        __version__,
    )
