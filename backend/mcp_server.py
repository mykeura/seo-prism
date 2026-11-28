# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""MCP server exposing the SEO Prism scan pipeline to AI agents.

Usage:
    python mcp_server.py                          # stdio (default, for MCP clients)
    python mcp_server.py --transport streamable-http --port 8080
"""

import argparse
import logging
import sys
from typing import Any, Callable

from mcp.server.mcpserver import MCPServer

from core.issues import count_actionable_issues
from core.net_guard import NetworkGuard
from core.pipeline import ScanError, run_scan_pipeline
from core.url_utils import is_local, validate_url
from core.user_agents import resolve_user_agent
from database import Database
from limits import get_max_pages_limit
from version import __version__

logger = logging.getLogger(__name__)

# CLI defaults for the streamable-http transport.
_DEFAULT_HOST = "127.0.0.1"
_DEFAULT_PORT = 8080


def build_server() -> tuple[MCPServer, Callable[..., Any]]:
    # host/port are transport options in mcp SDK v2 and belong to run(), not
    # to the constructor; the CLI defaults in _DEFAULT_HOST/_DEFAULT_PORT are
    # only baked in when the server is started from main().
    server = MCPServer(
        name="seo-prism",
        instructions=(
            "SEO audit tool: call seo_scan with a public URL and it returns the "
            "crawled issues, the SEO grade and the resource analysis. Issues are "
            "English-only; fields are issue_type, url, source_page, description, severity."
        ),
        # MCPServer drops the SDK version into serverInfo by default. Propagate
        # ours so clients see the SEO Prism release.
        version=__version__,
    )

    @server.tool(
        name="seo_scan",
        description=(
            "Run a full SEO audit on a website: crawls the site and reports broken "
            "links/resources, meta tag issues, header hierarchy, canonical/hreflang, "
            "meta robots, structured data, thin content, orphan pages and standard "
            "files (robots.txt, sitemap, security.txt, llms.txt). Returns the issue "
            "list, the A-F SEO grade and a resource analysis summary."
        ),
    )
    async def seo_scan(url: str, max_pages: int | None = None,
                       user_agent: str | None = None) -> dict:
        if not validate_url(url):
            return {"error": f"Invalid URL: {url}"}

        try:
            resolve_user_agent(user_agent)
        except ValueError as exc:
            return {"error": f"Invalid user_agent: {exc}"}

        guard = NetworkGuard.from_env()
        try:
            await guard.check_url(url)
        except ValueError as exc:
            return {"error": str(exc)}

        # max_pages >= 1 when given; None means no crawl limit. An upper
        # bound applies only when the operator set SEO_PRISM_MAX_PAGES_LIMIT.
        if max_pages is not None:
            max_pages = max(1, max_pages)
        limit = get_max_pages_limit()
        if limit is not None:
            max_pages = limit if max_pages is None else min(max_pages, limit)
        db = Database()
        try:
            result = await run_scan_pipeline(
                db, url, max_pages, ignore_robots=is_local(url), guard=guard,
                user_agent=user_agent
            )
        except ScanError as exc:
            return {"error": str(exc)}
        except Exception:
            logger.exception("Unexpected error during MCP scan of %s", url)
            return {"error": "Internal error during scan"}
        finally:
            db.close()

        total_issues = count_actionable_issues(result["issues"])
        return {
            "scan": {
                "id": result["scan_id"],
                "url": url,
                "pages_analyzed": result["html_page_count"],
                "total_issues": total_issues,
                "info_notices": len(result["issues"]) - total_issues,
                "version": __version__,
                "crawl_status": result.get("crawl_status"),
            },
            "issues": result["issues"],
            "seo_grade": result["seo_grade"],
            "resource_analysis": result["resource_analysis"],
        }

    return server, seo_scan


# Module-level handle so the tool can be called directly (programmatic use and
# tests) without going through the MCP transport.
server, seo_scan = build_server()


def main() -> None:
    parser = argparse.ArgumentParser(description="SEO Prism MCP server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default="stdio",
        help="MCP transport (default: stdio)",
    )
    parser.add_argument("--host", default=_DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=_DEFAULT_PORT)
    args = parser.parse_args()

    server, _seo_scan = build_server()

    if args.transport == "streamable-http":
        server.run(transport="streamable-http", host=args.host, port=args.port)
    else:
        server.run(transport="stdio")


if __name__ == "__main__":
    sys.exit(main())
