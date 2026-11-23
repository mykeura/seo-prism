# AGENTS.md

## Verification

- Backend tests (from `backend/`): `venv/bin/python -m pytest` (full suite ~1 min). Run the narrowest test files first.
- Frontend (from `frontend/`): `pnpm test` (vitest) and `pnpm exec tsc --noEmit`.
- No ruff config in this repo.

## Live scans

- CLI: `cd backend && venv/bin/python cli.py --url <URL> --json > out.json`.
- There is no default page limit. For a quick sample use `--max-pages 50`.
- `--user-agent seo-prism|googlebot|chrome|<custom string>` (default `seo-prism`). Shopify/Cloudflare throttle bot UAs with `429 Retry-After: 60`.
- Always wrap exploratory live scans in `timeout` so they cannot hang a session.
- The crawler trips a per-host circuit breaker on persistent 429s; check `crawl_status` in the JSON output.

## Reference data

- `docs/SP vs SF/` holds raw Screaming Frog vs SEO Prism comparison data. Files are large: do not read them whole; query specific facts.
- The comparison report in that folder was written by a small model; verify its claims against code.

## Codegraph

Proyecto indexado por Codegraph (índice local en `.codegraph/`, gitignored).

- Símbolos, callers, blast radius: MCP `codegraph_explore` pasando
  `projectPath` a esta carpeta (o CLI: `codegraph explore/callers/impact`).
- Antes de editar funciones/clases: `codegraph impact <símbolo>`.
- Índice desactualizado: `codegraph sync` (o `codegraph index` para rebuild).
- Literales, strings de UI, claves de storage: grep normal.
