"""Start the server: stdio for a program on the same computer, --http for the web and for others on the network."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from urllib.parse import urlsplit

from reknir_mcp.api import KEY_PREFIX, Reknir
from reknir_mcp.http import http_app
from reknir_mcp.server import create_server


def main() -> None:
    parser = argparse.ArgumentParser(prog="reknir-mcp", description="MCP-server för Reknir")
    parser.add_argument("--http", action="store_true", help="svara på HTTP (/mcp) i stället för stdio")
    args = parser.parse_args()

    api_url = os.environ.get("REKNIR_API_URL", "http://localhost:8000")
    if urlsplit(api_url).scheme not in ("http", "https"):
        sys.exit(f"REKNIR_API_URL ska vara en adress som https://reknir.example.com, inte {api_url!r}")
    api_url = api_url.removesuffix("/").removesuffix("/api")
    # A program on the same computer uses the address people use. In Docker only APP_URL says what that is.
    app_url = os.environ.get("APP_URL") or (None if args.http else api_url)
    reknir = Reknir(api_url, app_url)
    # One line per call to Reknir would put what is searched for in the log
    logging.getLogger("httpx2").setLevel(logging.WARNING)

    if args.http:
        import uvicorn

        app = http_app(reknir, app_url, os.environ.get("MCP_ALLOWED_HOSTS"), os.environ.get("MCP_ALLOWED_ORIGINS"))
        port = int(os.environ.get("MCP_PORT", "8080"))
        uvicorn.run(app, host=os.environ.get("MCP_HOST", "127.0.0.1"), port=port)
        return

    key = os.environ.get("REKNIR_API_KEY", "")
    if not key.startswith(KEY_PREFIX):
        sys.exit(f"REKNIR_API_KEY saknas. Skapa en nyckel under Användare i Reknir. Den börjar med {KEY_PREFIX}.")
    create_server(reknir, key).run()


if __name__ == "__main__":
    main()
