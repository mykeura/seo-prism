# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""robots.txt compliance for the crawler: fetching, parsing and pacing.

robots.txt that is missing or unreachable allows every URL, as is standard
for client errors (RFC 9309, section 2.3.1.3). The file is requested with
the crawler's real User-Agent header, parsed with an in-house RFC 9309
matcher, and the rules are cached per host for the whole crawl.

The matcher implements what urllib.robotparser cannot: '*' wildcards, the
'$' end-of-path anchor, longest-match rule selection with Allow winning
ties, and matching against path + query. Those are the features Shopify
style robots.txt files rely on ("Allow: /" followed by long Disallow
patterns for faceted search URLs), so without them the crawler walked
into URLs every compliant bot skips.
"""

import asyncio
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import aiohttp

_ROBOTS_PATH = '/robots.txt'
# A robots.txt larger than this is truncated rather than grown unchecked.
_MAX_ROBOTS_BYTES = 512 * 1024
# An unresponsive host must not stall the start of the scan.
_ROBOTS_TIMEOUT_SECONDS = 10.0
# Product token of this crawler. The group whose user-agent token equals
# it governs (RFC 9309, section 2.2.1); the '*' group only applies when no
# group names us. The crawler's real token comes from its User-Agent
# profile (see core.user_agents); this constant is the default identity.
_PRODUCT_TOKEN = 'SEO-Prism'

# The product token is the leading run of token characters in the
# user-agent value: 'Googlebot/2.1' -> 'Googlebot'.
_UA_TOKEN_RE = re.compile(r'^[A-Za-z_-]+')

# Characters a percent-encoding in a URL or rule may legally decode to
# (RFC 3986 unreserved marks); everything else stays percent-encoded.
_UNRESERVED = frozenset(
    'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'
    '0123456789-._~')

_HEX = frozenset('0123456789abcdefABCDEF')

HostKey = Tuple[str, str, int]


def host_key(url: str) -> HostKey:
    """(scheme, hostname, effective port) identifying the host of a URL."""
    parsed = urlsplit(url)
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    return (parsed.scheme, (parsed.hostname or '').lower(), port)


def format_host_key(key: HostKey) -> str:
    """Format a HostKey as a valid URL origin (bracketing IPv6 literals)."""
    scheme, hostname, port = key
    host = f'[{hostname}]' if ':' in hostname else hostname
    return f'{scheme}://{host}:{port}'


def _robots_url(key: HostKey) -> str:
    scheme, hostname, port = key
    host = f'[{hostname}]' if ':' in hostname else hostname
    default_port = 443 if scheme == 'https' else 80
    if port == default_port:
        return f'{scheme}://{host}/robots.txt'
    return f'{scheme}://{host}:{port}/robots.txt'


async def read_text_capped(response: aiohttp.ClientResponse,
                           limit: int) -> str:
    """Read up to `limit` bytes and decode as UTF-8 (RFC 9309).

    StreamReader.read(n) returns only what is buffered, so accumulate in
    chunks. errors='replace' keeps a stray non-UTF-8 byte from discarding
    the whole document.
    """
    body = bytearray()
    while len(body) <= limit:
        chunk = await response.content.read(65536)
        if not chunk:
            break
        body.extend(chunk)
    return bytes(body[:limit]).decode('utf-8', errors='replace')


def _normalize_pct_encoding(value: str) -> str:
    """Canonicalize percent-encodings so rule and URL compare equal.

    RFC 9309 section 2.2: octets in the path that are not required to be
    percent-encoded are decoded before matching. In practice this means
    '%xx' is uppercased, and sequences decoding to an unreserved character
    collapse to that character ('%7E' -> '~'). Invalid '%' sequences are
    left untouched so the literal '%' still matches itself.
    """
    out = []
    i = 0
    while i < len(value):
        char = value[i]
        if (char == '%' and i + 2 < len(value)
                and value[i + 1] in _HEX and value[i + 2] in _HEX):
            byte = int(value[i + 1:i + 3], 16)
            if chr(byte) in _UNRESERVED:
                out.append(chr(byte))
            else:
                out.append(f'%{byte:02X}')
            i += 3
        else:
            out.append(char)
            i += 1
    return ''.join(out)


def _rule_pattern_to_regex(pattern: str) -> 're.Pattern':
    """Compile one Allow/Disallow value to a prefix-match regex.

    '*' matches any sequence of characters (including none); a '$' as the
    last character anchors the match to the end of the path (a '$' anywhere
    else is literal). Rules are prefix matches, so no anchor is added when
    the pattern does not end in '$'.
    """
    anchor_end = pattern.endswith('$')
    if anchor_end:
        pattern = pattern[:-1]
    body = '.*'.join(re.escape(part) for part in pattern.split('*'))
    return re.compile(body + ('$' if anchor_end else ''))


def _path_and_query(url: str) -> str:
    """The string robots rules match against: normalized path + query."""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return url
    path = parsed.path or '/'
    if parsed.query:
        path = f'{path}?{parsed.query}'
    return _normalize_pct_encoding(path)


@dataclass
class _Rule:
    """One Allow/Disallow line: its regex plus its specificity length."""
    allow: bool
    length: int
    regex: 're.Pattern'


@dataclass
class _Group:
    """A group of user-agent lines plus the rules that apply to them."""
    agents: List[str] = field(default_factory=list)
    rules: List[_Rule] = field(default_factory=list)
    crawl_delay: Optional[float] = None
    # (requests, seconds); delay = seconds / requests.
    request_rate: Optional[Tuple[int, int]] = None


class _ParsedRobots:
    """Parsed robots.txt reduced to the groups that govern this crawler."""

    def __init__(self, rules: List[_Rule], crawl_delay: Optional[float],
                 request_rate: Optional[Tuple[int, int]]):
        self.rules = rules
        self.crawl_delay = crawl_delay
        self.request_rate = request_rate
        # Set for a 5xx robots.txt answer: unavailable rules mean a full
        # disallow (RFC 9309, section 2.3.1.4), mirroring robotparser's
        # disallow_all flag.
        self.disallow_all = False

    @staticmethod
    def _agent_matches(agent: str, product_token: Optional[str]) -> bool:
        """A group governs when its user-agent token equals our token.

        RFC 9309 section 2.2.1 compares product tokens, not substrings:
        'User-agent: SEO' must not govern a crawler called 'SEO-Prism'
        (a naive substring check let empty or prefix values like 'S'
        match everything). The line's token is the leading run of
        [A-Za-z_-] characters — 'SEO-Prism/1.2' -> 'SEO-Prism'. An empty
        value or a crawler without a product token never matches.
        """
        if not product_token:
            return False
        match = _UA_TOKEN_RE.match(agent.strip())
        token = match.group(0) if match else ''
        return bool(token) and token.lower() == product_token.lower()

    @classmethod
    def parse(cls, text: str,
              product_token: Optional[str] = _PRODUCT_TOKEN
              ) -> '_ParsedRobots':
        """Parse robots.txt text and keep only the governing groups.

        Consecutive user-agent lines share one group; the first rule line
        (allow/disallow/crawl-delay/request-rate) closes the user-agent
        block, so a user-agent after any rule starts a new group. Unknown
        and sitemap lines are ignored without breaking the group, which is
        what real files full of sitemap entries need.
        """
        groups: List[_Group] = []
        agents: List[str] = []
        current: Optional[_Group] = None
        for raw_line in text.splitlines():
            line = raw_line.split('#', 1)[0].strip()
            if not line:
                continue
            field_name, sep, value = line.partition(':')
            if not sep:
                continue
            field_name = field_name.strip().lower()
            value = value.strip()
            if field_name == 'user-agent':
                if current is not None:
                    # A user-agent after rules opens a fresh group.
                    current = None
                    agents = []
                agents.append(value)
                continue
            if field_name not in ('allow', 'disallow',
                                  'crawl-delay', 'request-rate'):
                continue
            if current is None:
                current = _Group(agents=list(agents))
                groups.append(current)
            if field_name == 'allow':
                if value:
                    pattern = _normalize_pct_encoding(value)
                    current.rules.append(_Rule(
                        allow=True, length=len(pattern),
                        regex=_rule_pattern_to_regex(pattern)))
            elif field_name == 'disallow':
                # An empty Disallow allows everything: it is not a rule.
                if value:
                    pattern = _normalize_pct_encoding(value)
                    current.rules.append(_Rule(
                        allow=False, length=len(pattern),
                        regex=_rule_pattern_to_regex(pattern)))
            elif field_name == 'crawl-delay':
                try:
                    delay = float(value)
                except ValueError:
                    continue
                if delay >= 0:
                    current.crawl_delay = delay
            elif field_name == 'request-rate':
                requests, sep, seconds = value.partition('/')
                try:
                    parsed_rate = (int(requests), int(seconds))
                except ValueError:
                    continue
                if parsed_rate[0] > 0 and parsed_rate[1] > 0:
                    current.request_rate = parsed_rate

        governing = cls._governing_groups(groups, product_token)
        rules = [rule for group in governing for rule in group.rules]
        delay = max((group.crawl_delay or 0.0 for group in governing),
                    default=0.0) or None
        # The most restrictive Request-rate is the one with the largest
        # seconds-per-request interval.
        request_rate = max(
            (group.request_rate for group in governing
             if group.request_rate),
            key=lambda rate: rate[1] / rate[0],
            default=None)
        return cls(rules, delay, request_rate)

    @staticmethod
    def _governing_groups(groups: List[_Group],
                          product_token: Optional[str]) -> List[_Group]:
        """Groups that govern us: ones naming our exact token, else '*'.

        When several groups name the same token they merge (their rules
        are all evaluated), which is how RFC 9309 treats repeated groups
        for one agent. With a browser User-Agent (product_token None)
        only the '*' groups apply.
        """
        specific = [group for group in groups
                    if any(_ParsedRobots._agent_matches(agent, product_token)
                           for agent in group.agents)]
        if specific:
            return specific
        return [group for group in groups if '*' in group.agents]

    def can_fetch_path(self, path_query: str) -> bool:
        """True when the governing rules allow path + query.

        The most specific (longest) matching pattern wins; on a tie Allow
        wins over Disallow (RFC 9309, section 2.2.2).
        """
        best_length = -1
        verdict: Optional[bool] = None
        for rule in self.rules:
            if not rule.regex.match(path_query):
                continue
            if rule.length > best_length or (
                    rule.length == best_length and rule.allow):
                best_length = rule.length
                verdict = rule.allow
        return True if verdict is None else verdict

    def delay(self) -> Optional[float]:
        """Most restrictive pacing hint of the governing groups, or None."""
        delay = self.crawl_delay or 0.0
        if self.request_rate:
            requests, seconds = self.request_rate
            delay = max(delay, seconds / requests)
        return delay or None


class RobotRules:
    """Verdicts of one host's robots.txt for the crawler's user agent.

    When the parsed rules are None (robots.txt missing or unreachable)
    every URL is allowed and no pacing applies.
    """

    def __init__(self, rules: Optional[_ParsedRobots],
                 product_token: Optional[str],
                 host: HostKey, server_error_status: Optional[int] = None):
        self.host = host
        self._rules = rules
        self.server_error_status = server_error_status

    @classmethod
    def from_text(cls, text: str, product_token: Optional[str],
                  host: HostKey) -> 'RobotRules':
        """Build rules directly from robots.txt content (also used by tests)."""
        return cls(_ParsedRobots.parse(text, product_token), product_token,
                   host)

    @classmethod
    async def load(cls, session: aiohttp.ClientSession, robots_url: str,
                   user_agent: str, product_token: Optional[str],
                   host: HostKey) -> 'RobotRules':
        """Fetch and parse one host's robots.txt; failures allow everything."""
        try:
            async with session.get(
                robots_url,
                headers={'User-Agent': user_agent},
                timeout=aiohttp.ClientTimeout(total=_ROBOTS_TIMEOUT_SECONDS),
            ) as response:
                # RFC 9309 section 2.3.1.4: a server error means the rules
                # are unavailable, so assume complete disallow.
                if response.status >= 500:
                    rules = _ParsedRobots([], None, None)
                    rules.disallow_all = True
                    return cls(rules, product_token, host,
                               server_error_status=response.status)
                if response.status != 200:
                    return cls(None, product_token, host)
                text = await read_text_capped(response, _MAX_ROBOTS_BYTES)
        except Exception:
            # Deliberate: network errors and timeouts still mean "no rules",
            # so a site that never answers robots.txt stays crawlable.
            return cls(None, product_token, host)

        return cls.from_text(text, product_token, host)

    def can_fetch(self, url: str) -> bool:
        if self._rules is None:
            return True
        path_query = _path_and_query(url)
        # A crawler must always be able to fetch the robots.txt itself.
        if path_query == _ROBOTS_PATH:
            return True
        if self._rules.disallow_all:
            return False
        return self._rules.can_fetch_path(path_query)

    def delay_for(self, url: str) -> Optional[float]:
        """Minimum seconds between requests to `url`'s host, or None.

        Crawl-delay and Request-rate are combined taking the most
        restrictive. None when the URL belongs to another host or this
        host defines no pause.
        """
        if self._rules is None or host_key(url) != self.host:
            return None
        return self._rules.delay()


class RobotsCache:
    """Loads robots.txt once per host and caches the rules for the crawl."""

    def __init__(self, session: aiohttp.ClientSession, user_agent: str,
                 product_token: Optional[str] = _PRODUCT_TOKEN):
        self._session = session
        self._user_agent = user_agent
        self._product_token = product_token
        self._rules: Dict[HostKey, RobotRules] = {}
        self._locks: Dict[HostKey, asyncio.Lock] = {}

    def cached_rules(self, url: str) -> Optional[RobotRules]:
        """Rules already loaded for `url`'s host, or None if not fetched."""
        return self._rules.get(host_key(url))

    async def rules_for(self, url: str) -> RobotRules:
        key = host_key(url)
        cached = self._rules.get(key)
        if cached is not None:
            return cached
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            if key not in self._rules:
                self._rules[key] = await RobotRules.load(
                    self._session, _robots_url(key), self._user_agent,
                    self._product_token, key)
        return self._rules[key]
