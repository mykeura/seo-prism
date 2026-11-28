# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""User-agent profile resolution for the crawler and every request it makes.

Screaming Frog lets the user pick the User-Agent the crawl identifies as;
some sites (Cloudflare-fronted Shopify among them) rate-limit unknown bot
agents while letting a browser agent through. The profile also decides the
robots.txt product token: only a real bot identity has its own group.

Every entry point (CLI, API, MCP, pipeline) resolves the raw option value
exactly once through resolve_user_agent() so validation lives in one place.
"""

import re
from typing import NamedTuple, Optional

from version import __version__


class ResolvedUserAgent(NamedTuple):
    """The header sent on every request plus the robots.txt group token.

    product_token is None for browser profiles: no real site writes a
    'User-agent: Chrome' group, so only the '*' group applies.
    """
    header: str
    product_token: Optional[str]


# Concrete recent Chrome build inside the Googlebot smartphone template.
_GOOGLEBOT_UA = (
    'Mozilla/5.0 (Linux; Android 6.0.1; Nexus 5X Build/MMB29P) '
    'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.6478.126 '
    'Mobile Safari/537.36 (compatible; Googlebot/2.1; '
    '+http://www.google.com/bot.html)')

# A current desktop Chrome on Windows — indistinguishable from a real
# browser's UA at the header level.
_CHROME_UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.6478.126 '
    'Safari/537.36')

_SEO_PRISM_UA = (f'Mozilla/5.0 (compatible; SEO-Prism/{__version__}; '
                 '+https://seo-prism.local)')

_UA_PROFILES = {
    'seo-prism': ResolvedUserAgent(_SEO_PRISM_UA, 'SEO-Prism'),
    'googlebot': ResolvedUserAgent(_GOOGLEBOT_UA, 'Googlebot'),
    'chrome': ResolvedUserAgent(_CHROME_UA, None),
}

_MAX_CUSTOM_UA_LENGTH = 512


def resolve_user_agent(value: Optional[str]) -> ResolvedUserAgent:
    """Resolve a --user-agent option value to header + robots token.

    Args:
        value: None or 'seo-prism' for the default bot identity, a profile
            name ('googlebot', 'chrome'), or a custom User-Agent string
            used verbatim (no robots product token).

    Returns:
        ResolvedUserAgent(header, product_token)

    Raises:
        ValueError: on an empty/whitespace value, control characters or a
            string longer than _MAX_CUSTOM_UA_LENGTH.
    """
    if value is None:
        return _UA_PROFILES['seo-prism']
    profile = _UA_PROFILES.get(value.strip().lower())
    if profile is not None:
        return profile
    stripped = value.strip()
    if not stripped:
        raise ValueError('user agent must not be empty')
    if len(stripped) > _MAX_CUSTOM_UA_LENGTH:
        raise ValueError(
            f'user agent must be at most {_MAX_CUSTOM_UA_LENGTH} characters')
    if re.search(r'[^\x20-\x7e]', stripped):
        raise ValueError('user agent must contain only printable ASCII characters')
    return ResolvedUserAgent(stripped, None)
