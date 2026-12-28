# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

import asyncio
import random
from contextlib import asynccontextmanager
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone

import aiohttp
from typing import List, Dict, Set, Optional, Tuple
from urllib.parse import urlparse, urljoin, urlsplit
from bs4 import BeautifulSoup, UnicodeDammit
from version import __version__
from .net_guard import NetworkGuard, build_connector
from .robots import HostKey, RobotsCache, host_key
from .user_agents import ResolvedUserAgent, resolve_user_agent
from .url_utils import parse_target_url, is_local, resolve_relative_url, normalize_url

_USER_AGENT = f'Mozilla/5.0 (compatible; SEO-Prism/{__version__}; +https://seo-prism.local)'

# Cloudflare's browser-integrity check answers a request carrying nothing
# but a bot User-Agent with a hard 403. Every real client sends Accept and
# Accept-Language, so the crawler does too.
_REQUEST_HEADERS = {
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,'
              '*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
}


# Connection limits. aiohttp defaults to 100 total and unlimited per host.
# 25 covers the crawler's batches of 20 pages and 30 resources without
# artificial queuing; 8 per host stays polite with real servers and avoids
# 429/ban bursts; the DNS cache is reused for 5 minutes.
_MAX_CONNECTIONS = 25
_MAX_CONNECTIONS_PER_HOST = 8
_DNS_CACHE_TTL_SECONDS = 300

# Post-crawl verification runs unbounded HEAD batches (30 at a time, 30 s
# timeout each). Without a cap, one page listing thousands of unique
# external URLs keeps the scan running long after the crawl "finished".
_MAX_RESOURCES_TO_VERIFY = 5000
_MAX_EXTERNAL_LINKS_TO_VERIFY = 500

# Rate limiting (HTTP 429) and transient unavailability (HTTP 503) get a
# bounded retry: Retry-After is honored when present, otherwise the wait
# grows exponentially (1, 2, 4, 8 s) plus jitter.
_RATE_LIMIT_STATUSES = (429, 503)
_MAX_RATE_LIMIT_RETRIES = 4
_RETRY_AFTER_MIN_SECONDS = 1.0
_RETRY_AFTER_MAX_SECONDS = 60.0
# Once a host rate-limits us it earns a minimum interval between requests
# that only grows (start 0.25 s, doubled per further 429, capped) — the
# polite crawl the limiter asked for. Hosts that never answer 429 stay
# unpaced, so healthy sites are not slowed down.
_ADAPTIVE_PACE_START_SECONDS = 0.25
_ADAPTIVE_PACE_MAX_SECONDS = 2.0
_RATE_LIMIT_BACKOFF_CAP_SECONDS = 8.0

# Circuit breaker for hostile rate limiters: a host that keeps answering
# every request with a long Retry-After (Shopify answers unknown bot UAs
# with '429 Retry-After: 60' on every hit) would otherwise make the scan
# sleep ~4 min per URL forever. After 5 consecutive requests whose retries
# were exhausted, or 5 minutes of cumulative rate-limit sleep on one host,
# the host is tripped: nothing more is fetched from it for the rest of the
# scan and its remaining URLs are reported as unvisited, not verified.
_RATE_LIMIT_MAX_CONSECUTIVE_EXHAUSTED = 5
_RATE_LIMIT_SLEEP_BUDGET_SECONDS = 300.0

# Response headers worth keeping on each crawled HTML page: x-robots-tag
# already decides indexability; the security headers feed later analysis.
_STORED_RESPONSE_HEADERS = frozenset({
    'x-robots-tag',
    'content-type',
    'referrer-policy',
    'content-security-policy',
    'strict-transport-security',
    'x-content-type-options',
    'x-frame-options',
    'permissions-policy',
})

# response.text() downloaded bodies without any byte cap: a single
# multi-hundred-MB "text/html" payload grew memory unchecked. Anything
# past 10 MB contributes no extra links worth parsing anyway.
_MAX_HTML_BODY_BYTES = 10 * 1024 * 1024

# <link> rels whose href names an origin to warm up, not a fetchable
# resource: fonts.gstatic.com/ answers 404 at its root, so verifying it
# would report a phantom broken_resource.
_NON_RESOURCE_LINK_RELS = frozenset({'preconnect', 'dns-prefetch'})


def _site_key(url: str) -> str:
    """Dedupe key matching _is_same_domain: scheme and leading www ignored."""
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or '').lower()
        if host.startswith('www.'):
            host = host[4:]
        port = parsed.port
        default_port = 443 if parsed.scheme == 'https' else 80
        authority = f'[{host}]' if ':' in host else host
        if port is not None and port != default_port:
            authority = f'{authority}:{port}'
        path = '' if parsed.path == '/' else parsed.path
        return f'{authority}{path}?{parsed.query}'
    except ValueError:
        return url


class _RateLimitTripped(Exception):
    """Raised inside _pace when the host tripped during the cooldown wait."""


class Crawler:
    """Async web crawler for SEO analysis."""
    
    def __init__(self, base_url: str, ignore_robots: bool = False,
                 guard: Optional[NetworkGuard] = None,
                 user_agent: Optional[ResolvedUserAgent] = None):
        """
        Initialize the crawler.

        Args:
            base_url: The starting URL to crawl
            ignore_robots: If True, ignore robots.txt (default for local URLs)
            guard: Optional SSRF guard applied to every HTTP connection
            user_agent: Resolved User-Agent identity (header + robots
                product token); defaults to the SEO-Prism profile
        """
        self.base_url = base_url
        self.ignore_robots = ignore_robots
        self.guard = guard or NetworkGuard(False)
        self.user_agent = user_agent or resolve_user_agent(None)
        
        try:
            self.domain, self.port, self.scheme = parse_target_url(base_url)
        except ValueError as e:
            raise ValueError(f"Invalid base URL: {e}")
        
        self.visited_urls: Set[str] = set()
        self.queued_urls: Set[str] = set()
        self.results: List[Dict] = []
        self._base_normalized = normalize_url(base_url)
        # URLs robots.txt disallowed for this crawler; they are never fetched.
        self.robots_skipped_urls: Set[str] = set()
        # First page that linked each skipped URL, so reports can point at
        # the source instead of listing a bare URL.
        self.robots_skipped_sources: Dict[str, Optional[str]] = {}
        # First page that linked each queued URL (normalized link -> page).
        self._link_sources: Dict[str, str] = {}

        self._robots: Optional[RobotsCache] = None
        self._host_next_allowed: Dict[HostKey, float] = {}
        # Rate-limit state per host: a cooldown timestamp every other
        # request waits on, and a minimum interval that only grows.
        self._host_cooldown_until: Dict[HostKey, float] = {}
        self._host_min_interval: Dict[HostKey, float] = {}
        self._pacing_locks: Dict[HostKey, asyncio.Lock] = {}
        # Circuit breaker state: consecutive exhausted rate-limit retries
        # and cumulative retry sleep per host. A tripped host is never
        # requested again; its remaining URLs land in
        # unvisited_due_to_rate_limit.
        self._host_consecutive_limited: Dict[HostKey, int] = {}
        self._host_rate_limit_sleep: Dict[HostKey, float] = {}
        self.rate_limit_tripped_hosts: Set[HostKey] = set()
        self.unvisited_due_to_rate_limit: Set[str] = set()

        self.session: Optional[aiohttp.ClientSession] = None

    @property
    def robots_skipped_count(self) -> int:
        """How many URLs robots.txt disallowed during the last crawl()."""
        return len(self.robots_skipped_urls)

    @property
    def robots_server_error_status(self) -> Optional[int]:
        """5xx status of the target's robots.txt, when one was answered."""
        if self._robots is None:
            return None
        rules = self._robots.cached_rules(self.base_url)
        return rules.server_error_status if rules is not None else None
    
    async def __aenter__(self):
        """Async context manager entry."""
        connector = build_connector(
            self.guard,
            limit=_MAX_CONNECTIONS,
            limit_per_host=_MAX_CONNECTIONS_PER_HOST,
            ttl_dns_cache=_DNS_CACHE_TTL_SECONDS,
        )
        self.session = aiohttp.ClientSession(connector=connector)
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        if self.session:
            await self.session.close()
    
    @staticmethod
    def _without_www(domain: str) -> str:
        return domain[4:] if domain.startswith('www.') else domain

    def _is_same_domain(self, url: str) -> bool:
        """
        Check if URL belongs to the same domain as base URL.
        
        Args:
            url: URL to check
        
        Returns:
            True if same domain, False otherwise
        """
        try:
            parsed = urlparse(url)
            if not parsed.hostname:
                return False
            
            target_domain, target_port, _ = parse_target_url(url)
            # apex <-> www is the same site for crawl purposes; http/https
            # and default-port differences are already normalized away by
            # parse_target_url.
            return self._without_www(target_domain) == self._without_www(self.domain)
        except Exception:
            return False
    
    async def _filter_allowed(self, urls: List[str], source_of=None) -> List[str]:
        """Drop URLs robots.txt disallows for this crawler, counting each skip.

        Every host treated as internal (apex<->www, http<->https, default
        ports) gets its own robots.txt consulted through the shared cache.
        Third-party hosts pass through untouched so their robots.txt is
        never fetched. `source_of` optionally maps each skipped URL back to
        the page that linked it, for reporting.
        """
        if self._robots is None:
            return urls
        allowed = []
        for url in urls:
            if not self._is_same_domain(url):
                # Third-party URL: no robots.txt is fetched for it.
                allowed.append(url)
                continue
            try:
                rules = await self._robots.rules_for(url)
            except ValueError:
                # Malformed port/host: let the fetch fail on its own
                # instead of aborting the whole scan.
                allowed.append(url)
                continue
            if rules.can_fetch(url):
                allowed.append(url)
            else:
                skipped = normalize_url(url)
                self.robots_skipped_urls.add(skipped)
                if skipped not in self.robots_skipped_sources:
                    self.robots_skipped_sources[skipped] = \
                        source_of(url) if source_of else None
        return allowed

    async def _pace(self, url: str) -> None:
        """Wait so consecutive requests to one host keep its pacing rules.

        Three pacing signals combine: the host's robots.txt Crawl-delay or
        Request-rate (internal hosts only), a cooldown raised while a 429 /
        503 retry sleeps, and the adaptive minimum interval a host earns
        after rate-limiting us. External hosts get the rate-limit pacing
        too — robots.txt pacing stays internal-only. Hosts that never
        rate-limit and define no Crawl-delay take the fast path: unpaced.
        """
        try:
            key = host_key(url)
        except ValueError:
            # Malformed port/host: unpaced; the fetch fails on its own.
            return
        if key in self.rate_limit_tripped_hosts:
            raise _RateLimitTripped
        delay = self._host_min_interval.get(key, 0.0)
        if self._robots is not None and self._is_same_domain(url):
            try:
                robots_delay = (await self._robots.rules_for(url)).delay_for(url)
            except ValueError:
                robots_delay = None
            if robots_delay:
                delay = max(delay, robots_delay)
        loop = asyncio.get_running_loop()
        cooldown = self._host_cooldown_until.get(key, 0.0)
        if not delay and cooldown <= loop.time():
            return
        lock = self._pacing_locks.setdefault(key, asyncio.Lock())
        async with lock:
            wait = max(self._host_next_allowed.get(key, 0.0),
                       self._host_cooldown_until.get(key, 0.0)) - loop.time()
            if wait > 0:
                await asyncio.sleep(wait)
            # The host may have tripped while we waited out its cooldown:
            # bail before issuing the request instead of after it.
            if key in self.rate_limit_tripped_hosts:
                raise _RateLimitTripped
            if delay:
                self._host_next_allowed[key] = loop.time() + delay

    @staticmethod
    def _retry_wait(response, attempt: int) -> float:
        """Seconds to wait before retrying a 429/503 response.

        Retry-After (delta-seconds or an HTTP-date) wins and is clamped to
        a sane range; otherwise exponential backoff plus jitter spreads the
        retries so concurrent workers do not all hammer the host at once.
        """
        retry_after = response.headers.get('Retry-After')
        if retry_after:
            wait: Optional[float] = None
            try:
                wait = float(retry_after.strip())
            except ValueError:
                try:
                    retry_at = parsedate_to_datetime(retry_after.strip())
                    if retry_at.tzinfo is None:
                        retry_at = retry_at.replace(tzinfo=timezone.utc)
                    wait = (retry_at - datetime.now(timezone.utc)
                            ).total_seconds()
                except (TypeError, ValueError):
                    wait = None
            if wait is not None:
                return min(max(wait, _RETRY_AFTER_MIN_SECONDS),
                           _RETRY_AFTER_MAX_SECONDS)
        backoff = min(2 ** attempt, _RATE_LIMIT_BACKOFF_CAP_SECONDS)
        return backoff + random.uniform(0.0, 0.5)

    def _penalize_host(self, url: str, status: int, wait: float) -> None:
        """Record that a host rate-limited us and for how long.

        The cooldown makes every pending request to the host wait out the
        same window. A 429 also earns the host a permanent minimum interval
        that doubles on each further 429 (never shrinking during the crawl).
        """
        try:
            key = host_key(url)
        except ValueError:
            return
        loop = asyncio.get_running_loop()
        until = loop.time() + wait
        if until > self._host_cooldown_until.get(key, 0.0):
            self._host_cooldown_until[key] = until
        if status == 429:
            current = self._host_min_interval.get(key, 0.0)
            self._host_min_interval[key] = min(
                max(current * 2, _ADAPTIVE_PACE_START_SECONDS),
                _ADAPTIVE_PACE_MAX_SECONDS)

    def _rate_limit_tripped(self, url: str) -> bool:
        """True when this URL's host was cut off by the circuit breaker."""
        try:
            return host_key(url) in self.rate_limit_tripped_hosts
        except ValueError:
            return False

    def _register_rate_limit_exhausted(self, key: HostKey) -> None:
        """Record one request whose 429/503 retries were all exhausted.

        Consecutive exhausted requests trip the host at the threshold; a
        real response (any non-429/503 status) resets the counter. The
        cumulative sleep budget never resets — politeness already paid is
        spent for the whole scan.
        """
        consecutive = self._host_consecutive_limited.get(key, 0) + 1
        self._host_consecutive_limited[key] = consecutive
        slept = self._host_rate_limit_sleep.get(key, 0.0)
        if (consecutive >= _RATE_LIMIT_MAX_CONSECUTIVE_EXHAUSTED
                or slept >= _RATE_LIMIT_SLEEP_BUDGET_SECONDS):
            self.rate_limit_tripped_hosts.add(key)

    @staticmethod
    def _rate_limited_result(url: str, is_resource: bool = False) -> Dict:
        """Entry for an in-flight request cut off by a tripped host."""
        result = {
            'url': url,
            'status': 429,
            'links': [],
            'resources': [],
            'html': None,
            'rate_limited': True,
        }
        if is_resource:
            result['is_resource'] = True
        return result

    @asynccontextmanager
    async def _request(self, opener, url: str):
        """Run one request, retrying 429/503, and yield (response, limited).

        `opener` is a zero-arg callable returning a session.get/head async
        context manager (kept lazy so each attempt issues a fresh request).
        `limited` is True when the final response is still 429 or 503 after
        exhausting the retries: the URL could not be verified, which is not
        the same thing as broken. When the host trips mid-retry the loop
        stops early and yields (None, True).
        """
        key: Optional[HostKey] = None
        try:
            key = host_key(url)
        except ValueError:
            pass
        for attempt in range(_MAX_RATE_LIMIT_RETRIES + 1):
            if key is not None and key in self.rate_limit_tripped_hosts:
                # Tripped while we slept: stop hammering the host. The
                # caller must tolerate response=None.
                yield None, True
                return
            async with opener() as response:
                if (response.status not in _RATE_LIMIT_STATUSES
                        or attempt >= _MAX_RATE_LIMIT_RETRIES):
                    limited = response.status in _RATE_LIMIT_STATUSES
                    if key is not None:
                        if limited:
                            self._register_rate_limit_exhausted(key)
                        else:
                            # Any real response resets the strike count.
                            self._host_consecutive_limited[key] = 0
                    yield response, limited
                    return
                wait = self._retry_wait(response, attempt)
                self._penalize_host(url, response.status, wait)
                if key is not None:
                    self._host_rate_limit_sleep[key] = (
                        self._host_rate_limit_sleep.get(key, 0.0) + wait)
            await asyncio.sleep(wait)

    async def _fetch_resource(self, url: str) -> Optional[Dict]:
        """
        Fetch a single resource (image, script, stylesheet) and verify its status.
        
        Args:
            url: URL to fetch
        
        Returns:
            Dictionary with resource info or None if failed
        """
        if not self.session:
            return None

        try:
            normalized_url = normalize_url(url)
        except ValueError as e:
            # Unparseable URL (e.g. a broken IPv6 literal): unreachable by
            # definition, so report it as failed instead of letting the
            # exception escape into asyncio.gather() and abort the scan.
            return {
                'url': url,
                'status': 0,  # Connection error
                'links': [],
                'resources': [],
                'html': None,
                'error': str(e),
                'is_resource': True
            }

        if normalized_url in self.visited_urls:
            return None

        self.visited_urls.add(normalized_url)

        if self._rate_limit_tripped(url):
            # Queued before its host tripped: never fetched, and no result
            # entry is fabricated for it — the URL is simply unvisited.
            self.unvisited_due_to_rate_limit.add(normalized_url)
            return None

        try:
            await self._pace(url)
        except _RateLimitTripped:
            return self._rate_limited_result(normalized_url, is_resource=True)

        try:
            headers = {
                'User-Agent': self.user_agent.header,
                **_REQUEST_HEADERS,
            }

            # Prefer HEAD for resources (faster, doesn't download content).
            # Redirects are followed so the reported status is the final
            # hop's — a 301 to a dead URL must count as broken, like pages.
            async with self._request(
                    lambda: self.session.head(
                        url, headers=headers,
                        timeout=aiohttp.ClientTimeout(total=30),
                        allow_redirects=True),
                    url) as (response, rate_limited):
                if response is None:
                    return self._rate_limited_result(
                        normalized_url, is_resource=True)
                status = response.status

            # Some servers don't implement HEAD (405/501) and many WAFs
            # answer 403 to HEAD/bot requests even though the resource
            # loads fine over GET; retry so healthy resources aren't
            # reported as broken. Only the GET status is used.
            if status in (403, 405, 501):
                try:
                    await self._pace(url)
                except _RateLimitTripped:
                    return self._rate_limited_result(
                        normalized_url, is_resource=True)
                async with self._request(
                        lambda: self.session.get(
                            url, headers=headers,
                            timeout=aiohttp.ClientTimeout(total=30),
                            allow_redirects=True),
                        url) as (get_response, rate_limited):
                    if get_response is None:
                        return self._rate_limited_result(
                            normalized_url, is_resource=True)
                    status = get_response.status

            result = {
                'url': normalized_url,
                'status': status,
                'links': [],
                'resources': [],
                'html': None,
                'is_resource': True
            }
            if rate_limited:
                # Retries exhausted on 429/503: unverifiable, not broken.
                result['rate_limited'] = True
            return result
        
        except asyncio.TimeoutError:
            return {
                'url': normalized_url,
                'status': 408,  # Request Timeout
                'links': [],
                'resources': [],
                'html': None,
                'is_resource': True
            }
        except Exception as e:
            return {
                'url': normalized_url,
                'status': 0,  # Connection error
                'links': [],
                'resources': [],
                'html': None,
                'error': str(e),
                'is_resource': True
            }
    
    @staticmethod
    def _redirect_only_result(requested_url: str, final_url: str,
                              redirect_status: Optional[int],
                              final_status: int,
                              redirect_chain: List[str]) -> Dict:
        """Result for a URL that redirects somewhere we will not analyse."""
        return {
            'url': requested_url,
            'status': redirect_status if redirect_status is not None else final_status,
            'links': [],
            'resources': [],
            'html': None,
            'is_redirect': True,
            'requested_url': requested_url,
            'final_url': final_url,
            'redirect_status': redirect_status,
            'final_status': final_status,
            'redirect_chain': redirect_chain,
        }

    async def _fetch_page(self, url: str) -> Optional[Dict]:
        """
        Fetch a single page and extract links.
        
        Args:
            url: URL to fetch
        
        Returns:
            Dictionary with page info or None if failed
        """
        if not self.session:
            return None
        
        normalized_url = normalize_url(url)
        
        if normalized_url in self.visited_urls:
            return None
        
        self.visited_urls.add(normalized_url)

        if self._rate_limit_tripped(url):
            # Queued before its host tripped: counted as unvisited, not as
            # a fetched page.
            self.unvisited_due_to_rate_limit.add(normalized_url)
            return None

        try:
            await self._pace(url)
        except _RateLimitTripped:
            return self._rate_limited_result(normalized_url)

        try:
            headers = {
                'User-Agent': self.user_agent.header,
                **_REQUEST_HEADERS,
            }

            async with self._request(
                    lambda: self.session.get(
                        url, headers=headers,
                        timeout=aiohttp.ClientTimeout(total=30)),
                    url) as (response, rate_limited):
                if response is None:
                    return self._rate_limited_result(normalized_url)
                status = response.status
                final_url_raw = str(getattr(response, 'url', None) or url)
                final_url = normalize_url(final_url_raw)
                history = tuple(getattr(response, 'history', ()) or ())
                redirect_status = (
                    getattr(history[0], 'status', None) if history else None
                )
                redirected = bool(history) and final_url != normalized_url
                redirect_chain = []
                if history:
                    redirect_chain = [
                        normalize_url(str(hop_url))
                        for hop_url in (getattr(hop, 'url', None) for hop in history)
                        if hop_url
                    ]
                    redirect_chain.append(final_url)

                is_scan_root = normalized_url == self._base_normalized

                # Internal links that redirect to another host point outside
                # the scanned site: record the hop, but never analyse the
                # external document as if it belonged to the site.
                if redirected and not is_scan_root and not self._is_same_domain(final_url):
                    self.visited_urls.add(final_url)
                    result = self._redirect_only_result(
                        normalized_url, final_url, redirect_status, status,
                        redirect_chain)
                    if rate_limited:
                        result['rate_limited'] = True
                    return result

                if redirected:
                    if final_url in self.visited_urls:
                        result = self._redirect_only_result(
                            normalized_url, final_url, redirect_status, status,
                            redirect_chain)
                        if rate_limited:
                            result['rate_limited'] = True
                        return result
                    self.visited_urls.add(final_url)

                content_type = response.headers.get(
                    'Content-Type', '').lower()
                if ('text/html' not in content_type
                        and 'application/xhtml+xml' not in content_type):
                    result = {
                        'url': final_url,
                        'status': status,
                        'links': [],
                        'resources': [],
                        'html': None
                    }
                    if redirected:
                        result.update({
                            'requested_url': normalized_url,
                            'final_url': final_url,
                            'redirect_status': redirect_status,
                            'final_status': status,
                            'redirect_chain': redirect_chain,
                        })
                    if rate_limited:
                        result['rate_limited'] = True
                    return result
                
                # StreamReader.read(n) returns only what is buffered at that
                # instant; it does not wait for n bytes or EOF. Accumulate in
                # chunks so a page larger than one socket chunk is not
                # truncated (links near the end would otherwise be lost).
                body = bytearray()
                while len(body) <= _MAX_HTML_BODY_BYTES:
                    chunk = await response.content.read(65536)
                    if not chunk:
                        break
                    body.extend(chunk)
                raw_body = bytes(body[:_MAX_HTML_BODY_BYTES])

                # The scan root may legitimately redirect to another origin
                # (http -> https, apex -> www, a moved site): adopt the final
                # origin so its links are still crawled as internal.
                if is_scan_root and redirected:
                    try:
                        self.domain, self.port, self.scheme = parse_target_url(final_url)
                    except ValueError:
                        pass
                    if self._robots is not None:
                        # Warm the rules cache for the adopted origin.
                        await self._robots.rules_for(final_url)
                
                # Decoding and BeautifulSoup parsing are CPU-bound; a
                # multi-MB page would stall the whole event loop (including
                # /health) if done inline, so they run in a worker thread.
                html, internal_links, all_resources, link_base = await asyncio.to_thread(
                    self._decode_and_extract_links,
                    raw_body,
                    response.charset,
                    final_url_raw)
                
                result = {
                    'url': final_url,
                    'status': status,
                    'links': internal_links,
                    'resources': all_resources,
                    'html': html,
                    # Raw effective base (final URL + <base href>): modules
                    # must resolve relative URLs against the document's base.
                    'base_url': link_base,
                    # A small allowlist of response headers: x-robots-tag
                    # feeds indexability now, the security headers later
                    # phases. Analysis modules read the in-memory list; the
                    # DB simply ignores the extra key.
                    'headers': {
                        name: '\n'.join(response.headers.getall(name))
                        if hasattr(response.headers, 'getall')
                        else response.headers[name]
                        for name in _STORED_RESPONSE_HEADERS
                        if name in response.headers
                    },
                }
                if redirected:
                    result.update({
                        'requested_url': normalized_url,
                        'final_url': final_url,
                        'redirect_status': redirect_status,
                        'final_status': status,
                        'redirect_chain': redirect_chain,
                    })
                if rate_limited:
                    result['rate_limited'] = True
                return result
        
        except asyncio.TimeoutError:
            return {
                'url': normalized_url,
                'status': 408,  # Request Timeout
                'links': [],
                'resources': [],
                'html': None
            }
        except Exception as e:
            return {
                'url': normalized_url,
                'status': 0,  # Connection error
                'links': [],
                'resources': [],
                'html': None,
                'error': str(e)
            }
    
    def _decode_and_extract_links(self, raw_body: bytes,
                                  charset: Optional[str], base_url: str):
        """Decode a page body and extract its links (runs off the loop).

        Relative links resolve against the raw final URL and any HTML
        base href, not a deduplication key.
        """
        dammit = UnicodeDammit(
            raw_body,
            known_definite_encodings=[charset] if charset else [],
            is_html=True,
        )
        html = dammit.unicode_markup or ''
        soup = BeautifulSoup(html, 'html.parser')
        link_base = self._document_base(soup, base_url)
        internal_links, all_resources = self._extract_links(soup, link_base)
        return html, internal_links, all_resources, link_base

    @staticmethod
    def _document_base(soup: BeautifulSoup, base_url: str) -> str:
        """Effective base URL: <base href> overrides the document URL."""
        base_tag = soup.find('base', href=True)
        if base_tag:
            try:
                return resolve_relative_url(base_url, base_tag['href'].strip())
            except ValueError:
                # A malformed <base href> (e.g. a broken IPv6 literal) is
                # ignored like a browser ignores it: keep the document URL
                # instead of failing extraction for the whole page.
                pass
        return base_url

    def _extract_links(self, soup: BeautifulSoup, base_url: str) -> tuple[List[str], List[Dict]]:
        """
        Extract all links and resources from a BeautifulSoup object.
        
        Args:
            soup: BeautifulSoup object
            base_url: Base URL for resolving relative links
        
        Returns:
            Tuple of (internal_links, all_resources)
            internal_links: Links to same domain pages for crawling
            all_resources: All resources found (a, img, link, script) with metadata
        """
        internal_links: Dict[str, str] = {}
        all_resources = []

        for link in soup.find_all('a', href=True):
            href = link['href'].strip()

            if not href or href.startswith('#') or href.startswith('javascript:') or href.startswith('mailto:'):
                continue

            try:
                absolute_url = resolve_relative_url(base_url, href)
            except ValueError:
                # A malformed href (e.g. a broken IPv6 literal) must not
                # abort extraction of every other link on the page.
                continue

            all_resources.append({
                'url': absolute_url,
                'type': 'anchor',
                'source': base_url
            })

            try:
                normalized_link = normalize_url(absolute_url)
            except ValueError:
                # Unnormalizable: it stays in all_resources so the
                # verification fetch reports it failed on its own.
                continue

            if self._is_same_domain(absolute_url):
                internal_links.setdefault(normalized_link, absolute_url)
        
        for img in soup.find_all('img', src=True):
            src = img['src'].strip()
            if src:
                try:
                    absolute_url = resolve_relative_url(base_url, src)
                except ValueError:
                    continue
                alt = img.get('alt', '').strip()
                all_resources.append({
                    'url': absolute_url,
                    'type': 'image',
                    'source': base_url,
                    'alt': alt
                })
        
        for link_tag in soup.find_all('link', href=True):
            href = link_tag['href'].strip()
            if href:
                try:
                    absolute_url = resolve_relative_url(base_url, href)
                except ValueError:
                    continue
                rel_tokens = [token.lower()
                              for token in (link_tag.get('rel') or [])]
                if rel_tokens and all(
                        token in _NON_RESOURCE_LINK_RELS
                        for token in rel_tokens):
                    continue
                all_resources.append({
                    'url': absolute_url,
                    'type': rel_tokens[0] if rel_tokens else 'link',
                    'source': base_url
                })
        
        for script in soup.find_all('script', src=True):
            src = script['src'].strip()
            if src:
                try:
                    absolute_url = resolve_relative_url(base_url, src)
                except ValueError:
                    continue
                all_resources.append({
                    'url': absolute_url,
                    'type': 'script',
                    'source': base_url
                })
        
        return list(internal_links.values()), all_resources
    
    async def crawl(self, max_pages: Optional[int] = None) -> List[Dict]:
        """
        Crawl the website starting from base URL.

        Args:
            max_pages: Maximum number of pages to crawl, or None for no
                limit (the tool imposes no default ceiling). The budget
                counts page-fetch results: URLs skipped by robots.txt and
                URLs never fetched because their host's rate-limit circuit
                breaker tripped do not consume it.

        Returns:
            List of page results. When robots.txt is respected
            (ignore_robots=False) URLs it disallows for this crawler's
            user agent are never fetched; their count is exposed as
            robots_skipped_count / robots_skipped_urls. Hosts cut off by
            the rate-limit circuit breaker are in
            rate_limit_tripped_hosts; their unfetched URLs are in
            unvisited_due_to_rate_limit.
        """
        if not self.session:
            raise RuntimeError("Crawler must be used as async context manager")

        if max_pages is not None:
            max_pages = max(1, max_pages)
        results = []
        urls_to_visit = [self.base_url]
        self.queued_urls.add(normalize_url(self.base_url))
        # _is_same_domain treats http/https and apex/www as one site, but
        # visited_urls keeps the scheme. Without this extra key the same page
        # linked in both schemes is fetched twice.
        site_keys_seen: Set[str] = {_site_key(self.base_url)}
        resources_to_verify: Dict[str, str] = {}
        resource_sources: Dict[str, str] = {}
        external_links_to_verify: Dict[str, str] = {}

        if not self.ignore_robots:
            # Fetched once per host and cached; a missing or unreachable
            # robots.txt yields allow-all rules, so the scan proceeds.
            self._robots = RobotsCache(self.session, self.user_agent.header,
                                       self.user_agent.product_token)
            await self._robots.rules_for(self.base_url)

        while urls_to_visit and (max_pages is None or len(results) < max_pages):
            # Never request more pages than the remaining budget: the old
            # fixed 20-item batch overshot max_pages whenever a page exposed
            # twenty or more links (e.g. max_pages=5 crawled 21 pages).
            batch_size = 20 if max_pages is None else min(20, max_pages - len(results))
            current_batch = urls_to_visit[:batch_size]
            urls_to_visit = urls_to_visit[batch_size:]

            current_batch = await self._filter_allowed(
                current_batch, source_of=self._link_sources.get)

            tasks = [self._fetch_page(url) for url in current_batch]
            page_results = await asyncio.gather(*tasks)
            
            for result in page_results:
                if result:
                    results.append(result)
                    
                    if result['links']:
                        # Keep the resolved anchor URL for the HTTP request,
                        # while storing normalized link identities for analysis.
                        # A non-root trailing slash is part of the identity.
                        normalized_links = []
                        for raw_link in result['links']:
                            link = normalize_url(raw_link)
                            normalized_links.append(link)
                            if link not in self.visited_urls and link not in self.queued_urls:
                                key = _site_key(link)
                                if key in site_keys_seen:
                                    continue
                                site_keys_seen.add(key)
                                self.queued_urls.add(link)
                                self._link_sources.setdefault(raw_link, result['url'])
                                urls_to_visit.append(raw_link)
                        result['links'] = normalized_links
                    
                    if result.get('resources'):
                        for resource in result['resources']:
                            try:
                                # visited_urls is keyed by normalized URLs,
                                # so dedupe in the same space; fragments and
                                # redundant ports must not burn extra slots.
                                dedupe_key = normalize_url(resource['url'])
                            except ValueError:
                                # Unparseable: keep the raw string; the
                                # fetch reports it as failed on its own.
                                dedupe_key = resource['url']

                            # Keep the raw URL for the request, rather than
                            # using the deduplication key as a request target.
                            if (self._is_same_domain(dedupe_key)
                                    and dedupe_key not in self.visited_urls
                                    and len(resources_to_verify) < _MAX_RESOURCES_TO_VERIFY):
                                resources_to_verify[dedupe_key] = resource['url']
                                resource_sources.setdefault(
                                    dedupe_key, resource.get('source'))
                            # External resources — anchors as well as images,
                            # scripts and stylesheets — are verified too.
                            elif (not self._is_same_domain(dedupe_key)
                                    and dedupe_key not in self.visited_urls
                                    and len(external_links_to_verify) < _MAX_EXTERNAL_LINKS_TO_VERIFY):
                                external_links_to_verify[dedupe_key] = resource['url']
        
        # Same-host resources and anchors are HEAD-verified too; a robots.txt
        # disallow means no request at all, so they are filtered as well.
        allowed_keys = await self._filter_allowed(
            list(resources_to_verify), source_of=resource_sources.get)

        if allowed_keys:
            resource_list = [resources_to_verify[key] for key in allowed_keys]
            batch_size = 30
            
            for i in range(0, len(resource_list), batch_size):
                current_batch = resource_list[i:i + batch_size]
                tasks = [self._fetch_resource(url) for url in current_batch]
                resource_results = await asyncio.gather(*tasks)
                
                for resource_result in resource_results:
                    if resource_result:
                        results.append(resource_result)
        
        if external_links_to_verify:
            external_links_list = list(external_links_to_verify.values())
            batch_size = 30
            
            for i in range(0, len(external_links_list), batch_size):
                current_batch = external_links_list[i:i + batch_size]
                tasks = [self._fetch_resource(url) for url in current_batch]
                external_link_results = await asyncio.gather(*tasks)
                
                for external_link_result in external_link_results:
                    if external_link_result:
                        results.append(external_link_result)
        
        self.results = results
        return results