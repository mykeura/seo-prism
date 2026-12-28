# SEO Prism

A comprehensive technical SEO analyzer that crawls HTTP and HTTPS websites to detect and report a wide range of SEO issues. Features analysis of broken links, meta tags, header hierarchy, canonical and hreflang tags, structured data, orphan pages, thin content, and standard file discovery (robots.txt, sitemaps, security.txt, llms.txt). Remote targets respect robots.txt by default (including Crawl-delay); a notice is emitted when a site appears to be JavaScript-rendered (SPA).

Provides logarithmic SEO grading (A-F), bilingual executive PDF and editable PowerPoint reports with white-label branding, a dark crystal web panel with scan history and CSV export, a CLI with JSON output, and a Model Context Protocol (MCP) server for AI development environments.

## Web Interface

SEO Prism features a modern web interface accessible from a browser. The web panel, command-line interface (CLI) and MCP server share the same analysis pipeline. Use the panel for interactive reports, scan history and CSV export; use the CLI for scripting, JSON output and PDF/PowerPoint reports; or connect the MCP server to a compatible AI agent.

![SEO Prism](images/seo-prism.jpg)

## Features

- ✅ Accepts valid HTTP(S) URLs (localhost, production sites, IPv6 and custom ports)
- ✅ Detects broken links and resources (failed requests and verified HTTP errors); reports redirects, robots-blocked URLs and insecure internal HTTP links separately
- ✅ Validates missing meta-tags (`<title>`, `<meta name="description">`)
- ✅ Detects duplicate content (titles, descriptions and H1 headers)
- ✅ Analyzes H1 headers (missing, multiple, duplicate)
- ✅ Validates header hierarchy (proper H1-H6 structure)
- ✅ Checks missing, empty or short image alt text, without penalizing intentionally empty alt text on images explicitly marked as decorative (`role="presentation"`, `role="none"` or `aria-hidden="true"`)
- ✅ Discovers standard files: robots.txt, security.txt (both locations), llms.txt and sitemaps (14 documented name scenarios including Astro `sitemap-index.xml`, WordPress `wp-sitemap.xml` and `.well-known/sitemap.xml`, plus the `Sitemap:` directive in robots.txt)
- ✅ Analyzes meta robots directives (noindex, nofollow, nosnippet, etc.)
- ✅ Validates canonical tags (missing, empty, chains, 404s, redirects, URL variations)
- ✅ Validates hreflang tags (invalid/duplicate codes, self-references, missing return links, x-default), independently of tag order, using one return-link index per scan
- ✅ Preserves distinct non-root paths such as `/docs` and `/docs/` when crawling and checking URLs
- ✅ Analyzes structured data (JSON-LD, Microdata, RDFa)
- ✅ Detects orphan pages and thin content; validates title/meta description lengths
- ✅ Fair SEO grading (A-F) with a logarithmic error-density scale: same error density gives the same score regardless of site size
- ✅ Premium prism-themed web panel (dark crystal UI, Tailwind CSS v4)
- ✅ Bilingual UI (EN/ES): the web panel auto-detects the browser language (Spanish for `es` and its regional variants, English otherwise)
- ✅ CLI with full untruncated output and `--json` mode for AI agents
- ✅ MCP server (`seo_scan` tool) + agent skill for AI agents (Hermes Agent, Claude Code, Codex, Devin, OpenClaw)
- ✅ Executive SEO reports in PDF (Spanish/English, every issue listed with automatic pagination, print-ready) or editable PowerPoint
- ✅ White-label reports: `--brand-name`, `--brand-color` and `--brand-logo` put your own brand on the PDF/PowerPoint cover, headers and footers
- ✅ robots.txt respected by default for remote targets (per-host rules, Crawl-delay/Request-rate pacing, skipped-URL counter); local URLs skip it for speed and `--ignore-robots` overrides it
- ✅ Configurable crawler User-Agent: SEO Prism, Googlebot, Chrome or a custom string (web panel, CLI, API and MCP)
- ✅ SPA notice: a single low-severity warning when the site looks JavaScript-rendered; other findings remain visible and should be interpreted in the context of unrendered HTML
- ✅ Scan history (`GET /scans`) in the web panel — reopen recent completed reports, refreshed after a new scan finishes — and CSV export of each issue section
- ✅ Actionable counts everywhere: info-level notices (`robots.txt found`, `sitemap found`, crawl warnings, ...) stay visible but never inflate the issue total in the panel, history, CLI, API or MCP output
- ✅ Every feature ships in the open-source edition, with no default page-count ceiling or license-based feature gating

## Open source, full potential

Everything in this README is part of the open-source edition: no license-based page caps, pro tiers or feature gating. Operators who host the tool for other people can optionally configure guards through environment variables (see [backend/README.md](backend/README.md)). The crawler also applies the operational safeguards described below. The only paid thing in this project is the annual commercial license — an AGPL exemption for organizations that need to keep their modifications private, invoiced in USD and payable by bank transfer or payment link. See [COMMERCIAL-LICENSE.md](COMMERCIAL-LICENSE.md) for plans and purchase flow.

## SEO Grading

Each issue is weighted by severity (high ×3, medium ×1, low ×0.5) and divided by the number of
analyzed HTML pages to get the error density `d`. The score uses a logarithmic penalty
(`100 · (1 − log10(1+d) / log10(1+10))`), clamped to 0–100 and rounded to a whole number.
Two sites with the same weighted error density get the same score regardless of size.
The letter (A ≥ 90, B ≥ 80, C ≥ 70, D ≥ 60, F below) is derived from the rounded score.

Info-level entries (standard-file confirmations and informational warnings) carry no weight and are excluded from `breakdown.total` and actionable issue counts. They remain in the issue list; scan summaries expose their count separately as `info_notices`.

## Crawl scope and safeguards

SEO Prism analyzes the HTML returned by the server; it does not execute JavaScript or render pages in a browser. It follows discoverable internal links, respects remote robots.txt rules by default, and distinguishes non-root trailing-slash URL variants.

There is no default page-count ceiling, but crawling is bounded by discoverability, network availability, robots.txt and rate limiting. Sustained rate limiting can stop requests to a host; unfetched or HTTP 429 URLs are not treated as confirmed broken links, and such reports can be marked partial. Additional resource verification has separate caps (5,000 internal resources and 500 external links/resources), and HTML bodies are limited to 10 MiB. A completed analysis is not necessarily a complete crawl; consult `crawl_status` for the recorded rate-limit outcome.

## Installation

The backend declares Python 3.10+ support; Python 3.12 is the version used by CI. The frontend uses React, TypeScript, Vite and Tailwind CSS. CI uses Node.js 26 and pnpm 12.15.0; these are recommended versions for a reproducible setup.

### Backend (Python)

```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Frontend (React)

```bash
cd frontend
pnpm install --frozen-lockfile
cp .env.example .env   # optional; only edit for a separate API
```

## Usage

### Start Backend API

```bash
cd backend
source venv/bin/activate
python -m api.main
```

The API will be available at `http://localhost:8000`. In API-only mode, `GET /` returns API information. Interactive API documentation is available at `/docs`.

Set `CORS_ORIGINS` (comma-separated) to allow other frontend origins —
defaults to `http://localhost:5173`:

```bash
CORS_ORIGINS=https://app.example.com python -m api.main
```

**Environment variables (all optional, for deployments):**

| Variable | Default | Purpose |
|---|---|---|
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated origins accepted by the API's CORS middleware. |
| `SEO_PRISM_MAX_PAGES_LIMIT` | unset — **no cap** | Optional operator guard: upper bound on the `max_pages` requested per scan (HTTP API and MCP server). The open-source edition ships with no ceiling; set it (e.g. `100`) only when you host the tool for others. An invalid or non-positive value is ignored with a logged warning. |
| `SEO_PRISM_API_KEY` | unset — API open | When set, the REST scan, history, results and API-info endpoints require the key in an `X-API-Key` request header; a missing or wrong key gets `401`. The bundled panel asks for the key on a 401, keeps it in `sessionStorage` and sends it with API requests; it is never baked into the build. Static panel assets and `/health` do not require the key. |
| `SEO_PRISM_BLOCK_PRIVATE_TARGETS` | unset — disabled | Set to `1` to reject any host that resolves to a loopback, private, link-local, CGNAT or reserved address (including `169.254.169.254`). It is enforced on the scan target and on every redirect, external resource, robots.txt and standard-file request, in the HTTP API, MCP server and CLI; the aiohttp connector validates each connection, including IP literals. It validates at connect time rather than pinning a separate DNS lookup, so a residual DNS-rebinding window remains. Leave unset for local development, where scanning `localhost` is the intended use. |
| `SEO_PRISM_DB_PATH` | `backend/scans.db` | SQLite file holding the scan history; the default is anchored to `backend/` and independent of the working directory. |
| `SEO_PRISM_STATIC_DIR` | unset — API only | Directory containing the compiled frontend; when set, the API serves it at `/` while keeping every API route reachable. |

The full environment-variable reference and public-deployment examples are in [backend/README.md](backend/README.md).

### Start Frontend

```bash
cd frontend
pnpm dev
```

Frontend will be available at `http://localhost:5173` and connects to the
local backend at `http://localhost:8000` by default.

### Serve the production web panel

From the repository root, build the frontend and serve it through the backend:

```bash
cd frontend
pnpm build
cd ../backend
source venv/bin/activate
SEO_PRISM_STATIC_DIR="../frontend/dist" python -m api.main
```

Open `http://localhost:8000/` for the compiled panel. API routes remain
reachable; API information is at `/api`. Browser requests use the panel's own
origin by default. If deploying the frontend and API separately,
set `VITE_API_BASE_URL` to the API URL before building, and configure
`CORS_ORIGINS` on the backend. Remove any old localhost override from the
frontend's `.env` when hosting the panel and API together.

### CLI Usage

```bash
cd backend
source venv/bin/activate
python cli.py --url http://localhost:3000
python cli.py --url https://example.com --max-pages 50
python cli.py --url https://example.com --max-pages 500   # no built-in CLI page ceiling
python cli.py --url https://example.com --user-agent chrome
python cli.py --url https://example.com --ignore-robots   # override robots.txt for a remote target
```

### JSON Output (`--json`)

Add `--json` to get the complete analysis in a single machine-readable document (ideal for AI agents or piping to `jq`). Progress messages go to `stderr` and `stdout` contains ONLY the JSON payload with the keys `scan` (including `total_issues` and `info_notices`), `issues` (every issue, untruncated), `seo_grade` and `resource_analysis`; when `--generate-report` is used, `report_path` is included too. Page HTML is excluded to keep the output compact.

```bash
python cli.py --url https://example.com --json > scan_results.json
python cli.py --url https://example.com --json 2>/dev/null | jq '.scan.total_issues'
```

A target that cannot produce a valid HTML page (unreachable host, timeout, 4xx/5xx root, non-HTML target or a root blocked by robots.txt) is neither graded nor published in history. On a scan failure, the CLI exits with code `1` and, in `--json` mode, writes a single `{"error": "..."}` object to stdout (progress and the human-readable error go to stderr). Successful scans exit `0`. CLI argument-validation errors are handled by Click.

### Generate Professional SEO Report

Generate a professional executive SEO report. The default format is **PDF** (print-ready, every issue listed with automatic pagination). Reports are fully bilingual (`--lang es|en`): category labels, issue descriptions and section texts are all translated. The legacy PowerPoint format is still available as an editable option. Both formats are white-label: your brand name, accent color and logo replace SEO Prism's on the cover, headers and footers.

```bash
cd backend
source venv/bin/activate
python cli.py --url https://example.com --generate-report                       # PDF (default)
python cli.py --url https://example.com --generate-report --report-format pptx  # editable PowerPoint
```

**Available options:**

- `--url` (required): Target URL to scan
- `--max-pages` (optional, minimum 1): Maximum number of pages to crawl (no default page-count limit; other crawl safeguards still apply)
- `--user-agent` (optional): Crawler User-Agent profile (`seo-prism` by default, `googlebot`, `chrome`) or a custom User-Agent string
- `--ignore-robots` (flag): Ignore robots.txt even for remote URLs (local URLs are always scanned without robots.txt)
- `--json` (flag): Print complete scan results as JSON to stdout (progress goes to stderr)
- `--generate-report` (flag): Enable report generation
- `--report-format` (optional, default `pdf`): `pdf` or `pptx`
- `--lang` (optional, default 'en'): Report language - 'es' for Spanish, 'en' for English
- `--output` (optional): Output file path (default: `seo_report.pdf` or `seo_report.pptx` per format)
- `--brand-name` (optional, default `SEO Prism`): Brand name shown on the report cover, headers and footers
- `--brand-color` (optional): Brand accent color as hex (e.g. `#9333EA`); malformed values fall back to the default palette
- `--brand-logo` (optional): Path to a logo image embedded on the report cover (ignored when the file does not exist)

**Examples:**

```bash
# Generate PDF report in Spanish
python cli.py --url https://example.com --generate-report --lang es --output reporte_seo.pdf

# Generate report in English (default PDF)
python cli.py --url https://example.com --generate-report

# Editable PowerPoint version
python cli.py --url https://example.com --generate-report --report-format pptx

# White-label PDF with your own brand
python cli.py --url https://example.com --generate-report --brand-name "Acme" --brand-color "#9333EA" --brand-logo acme.png

# With page limit and Spanish report
python cli.py --url http://localhost:3000 --max-pages 50 --generate-report --lang es
```

## MCP Server (AI Agents)

`backend/mcp_server.py` wraps the scan pipeline as a [Model Context Protocol](https://modelcontextprotocol.io) server. It exposes one tool, `seo_scan(url, max_pages=None, user_agent=None)`, returning `{scan, issues, seo_grade, resource_analysis}` on success. The top-level fields match `cli.py --json`; the MCP scan summary uses `pages_analyzed` in place of the CLI's `total_pages` and includes the project version.

```bash
cd backend
source venv/bin/activate      # or: pip install -r requirements.txt
python mcp_server.py          # stdio transport (what agents launch)

# Optional HTTP transport (binds to 127.0.0.1 by default):
python mcp_server.py --transport streamable-http --port 8080
```

The HTTP transport defaults to loopback; `--host` can change its bind address. The REST API key setting does not authenticate the separate MCP transport. Use appropriate network access controls if exposing MCP beyond your machine.

Register the server in your agent, replacing `/path/to/seo-prism/backend` with the real path (use the venv python so dependencies resolve):

**Hermes Agent** — `~/.hermes/config.yaml`:

```yaml
mcp_servers:
  seo-prism:
    command: "/path/to/seo-prism/backend/venv/bin/python"
    args: ["/path/to/seo-prism/backend/mcp_server.py"]
    cwd: "/path/to/seo-prism/backend"
```

**Claude Code** — from the repo root:

```bash
claude mcp add seo-prism -- /path/to/seo-prism/backend/venv/bin/python /path/to/seo-prism/backend/mcp_server.py
```

**Codex** — `~/.codex/config.toml`:

```toml
[mcp_servers.seo-prism]
command = "/path/to/seo-prism/backend/venv/bin/python"
args = ["/path/to/seo-prism/backend/mcp_server.py"]
```

**Devin** — Settings → MCP servers → custom server, STDIO transport, same command/args as above.

**OpenClaw** — config (`mcp.servers`) or `openclaw mcp add`:

```json5
{
  mcp: {
    servers: {
      seo-prism: {
        command: "/path/to/seo-prism/backend/venv/bin/python",
        args: ["/path/to/seo-prism/backend/mcp_server.py"],
      },
    },
  },
}
```

Agents that can run shells don't need MCP: `cli.py --json` works directly — see [skills/seo-prism/SKILL.md](skills/seo-prism/SKILL.md) for a ready-made agent skill.

## API Endpoints

- `GET /api` - API info (`GET /` is an alias in API-only mode, or the web panel when static serving is enabled)
- `POST /scan` - Run a scan with JSON body containing `url`, optional `max_pages` and optional `user_agent`. Returns `400` for an invalid URL or a target blocked by robots.txt, `422` for an invalid User-Agent, and `502` when the target is unreachable. Returns `total_issues`, `info_notices`, the SEO grade, resource analysis and crawl status on success.
- `GET /scans?limit=50` - List recent completed scans (id, URL, date, grade and actionable issue count per scan). The limit defaults to 50 and is clamped to 1–200. Dates are UTC with an explicit offset (`...T12:34:56+00:00`); timestamps written by older versions are converted on read.
- `GET /results` - Get the latest completed scan results (404 when none exist).
- `GET /results/{scan_id}` - Get a specific completed scan; unknown or unfinished scans return 404.
- `GET /health` - Liveness probe (no authentication)

Scan history is stored in SQLite. Only finalized analysis reports are published: an in-progress or interrupted scan is not shown as a zero-page F report, including after a process restart. Existing successful scans remain accessible when opening an older database; interrupted legacy records are retained but excluded from history. The result contract is unchanged.

When `SEO_PRISM_API_KEY` is set, the listed REST endpoints other than `/health` require the key in an `X-API-Key` request header. The bundled web panel reacts to a `401` by opening an API-key field (stored only in that browser tab's `sessionStorage`); the key is not part of the compiled bundle. `/health` stays unauthenticated so it can be used as a liveness probe.

## Testing

The backend pytest suite covers every analysis module, the CLI, both report
generators, the grading fairness guarantees, the standard-file discovery scenarios
(integration tests with a real HTTP server), robots.txt compliance, SPA detection, the SSRF network guard, slash-sensitive
URLs, bundled-panel routing, SQLite scan publication and crash recovery,
hreflang return-link accuracy and index scaling, and explicitly decorative images.

```bash
cd backend
venv/bin/pytest
```

The frontend has its own suite (Vitest + Testing Library): the full scan flow
against a mocked API, error states, both languages, every report section, and a
guard that fails when the backend emits an issue type that no section displays.

```bash
cd frontend
pnpm test      # unit + component tests
pnpm check     # type check
pnpm build     # type check + production build
```

Continuous integration (`.github/workflows/ci.yml`) runs the backend pytest
suite and the frontend test, type-check and build steps on every push and
pull request to `main`.

## Project Structure

```
seo-prism/
├── backend/
│   ├── core/
│   │   ├── crawler.py
│   │   ├── indexability.py
│   │   ├── issues.py
│   │   ├── net_guard.py
│   │   ├── pipeline.py
│   │   ├── robots.py
│   │   ├── soup.py
│   │   ├── url_utils.py
│   │   └── user_agents.py
│   ├── modules/
│   │   ├── broken_links.py
│   │   ├── canonical_tags.py
│   │   ├── duplicate_content.py
│   │   ├── header_hierarchy.py
│   │   ├── hreflang.py
│   │   ├── image_alt_text.py
│   │   ├── meta_length.py
│   │   ├── meta_robots.py
│   │   ├── meta_tags.py
│   │   ├── orphan_pages.py
│   │   ├── resource_analyzer.py
│   │   ├── response_codes.py
│   │   ├── seo_grade.py
│   │   ├── spa_detection.py
│   │   ├── standard_files.py
│   │   ├── structured_data.py
│   │   ├── thin_content.py
│   │   ├── pdf_report_generator.py
│   │   ├── report_generator.py
│   │   ├── report_translations.py
│   │   └── description_translations.py
│   ├── api/
│   │   └── main.py
│   ├── tests/
│   ├── cli.py
│   ├── limits.py
│   ├── mcp_server.py
│   ├── database.py
│   ├── version.py
│   ├── README.md
│   ├── requirements.txt
│   └── pyproject.toml
├── skills/
│   └── seo-prism/
│       └── SKILL.md
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   │   ├── sections/
│   │   │   └── ui/
│   │   ├── hooks/
│   │   │   ├── usePagination.ts
│   │   │   └── useScanHistory.ts
│   │   ├── i18n/
│   │   │   ├── en.ts
│   │   │   ├── es.ts
│   │   │   └── index.tsx
│   │   ├── lib/
│   │   ├── App.tsx
│   │   ├── index.css
│   │   ├── issueMeta.tsx
│   │   ├── filters.ts
│   │   ├── types.ts
│   │   ├── types_scans.ts
│   │   └── version.ts
│   ├── .env.example
│   ├── package.json
│   ├── pnpm-lock.yaml
│   ├── tsconfig.json
│   └── vite.config.ts
├── .github/
│   └── workflows/
│       └── ci.yml
├── LICENSE
└── README.md
```

## Promotional Video

![SEO Prism Commercial](images/seo-prism-commercial.gif)

## License

SEO Prism is dual-licensed:

- **AGPL-3.0-only** ([LICENSE](LICENSE)): Free and open source. Every source file carries an `SPDX-License-Identifier` header. The open-source edition offers its full potential — no caps, no gating; the optional operator guards above are off by default. The network-use clause means anyone offering SEO Prism as a hosted service must publish their modified source.

- **LicenseRef-SEO-Prism-Commercial** ([COMMERCIAL-LICENSE.md](COMMERCIAL-LICENSE.md)): Annual subscription to an AGPL exemption for organizations that need to keep their modifications private. It unlocks nothing — there are no features behind it — and it is invoiced annually, payable by bank transfer or payment link.
