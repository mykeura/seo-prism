# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""Whether a crawled page can appear in a search index.

Duplicate-content checks (and any comparison that wants to mirror
Screaming Frog) must only run over indexable pages: a noindex or
canonicalised page is not a candidate for ranking, so flagging its title
or H1 as a duplicate is noise.
"""

import re
from typing import Dict, Optional
from urllib.parse import urljoin

from core.soup import soup_for
from core.url_utils import normalize_url
from modules.canonical_tags import CanonicalTagsModule
from modules.meta_robots import collect_robots_directives


# X-Robots-Tag directives that take a parameter: their 'name: value'
# shape must not be mistaken for a bot-scoped 'botname: directives' line.
_DIRECTIVES_WITH_VALUE = frozenset({
    'unavailable_after', 'max-snippet', 'max-image-preview',
    'max-video-preview'})

_AGENT_PREFIX_RE = re.compile(r'^([A-Za-z0-9_*-]+)\s*:\s*(.*)$')


def _x_robots_directives(raw_value, product_token: Optional[str] = None) -> set:
    """Directive names from an X-Robots-Tag value, honouring bot scoping.

    Multiple header lines arrive '\n'-separated (or as a list); a line
    may be scoped to one bot ('googlebot: noindex'), in which case it
    applies only to that bot, '*' or this product's own token.
    """
    applicable = {'*', 'googlebot'}
    if product_token:
        applicable.add(product_token.lower())
    directives = set()
    lines = raw_value.splitlines() if isinstance(raw_value, str) else raw_value
    for line in lines:
        line = line.strip()
        if not line:
            continue
        match = _AGENT_PREFIX_RE.match(line)
        if match and match.group(1).lower() not in _DIRECTIVES_WITH_VALUE:
            if match.group(1).lower() not in applicable:
                continue
            text = match.group(2)
        else:
            text = line
        for clause in text.split(','):
            clause = clause.strip()
            if not clause:
                continue
            name = clause.split(':', 1)[0]
            for token in name.split():
                token = token.strip().lower()
                if token:
                    directives.add(token)
    return directives


def is_indexable(page: Dict, product_token: Optional[str] = None) -> bool:
    """True when `page` can be indexed by a search engine.

    The Screaming Frog definition this mirrors: an HTML page answering a
    final 200, not excluded by meta robots or X-Robots-Tag noindex, and
    either declaring no canonical or canonicalising to itself.
    """
    if page.get('status') != 200:
        return False

    soup = soup_for(page)
    if soup is None:
        return False

    headers = page.get('headers') or {}
    x_robots = headers.get('x-robots-tag', '')
    if isinstance(x_robots, (list, tuple)):
        x_robots = '\n'.join(x_robots)
    x_tokens = _x_robots_directives(x_robots, product_token)
    if x_tokens & {'noindex', 'none'}:
        return False

    if {'noindex', 'none'} & set(collect_robots_directives(soup)):
        return False

    canonical_tag = CanonicalTagsModule._first_canonical(soup)
    if canonical_tag is None:
        return True
    href = canonical_tag.get('href', '').strip()
    if not href:
        # An empty canonical declares nothing: the page stays indexable.
        return True
    url = page.get('url', '')
    base = page.get('base_url') or url
    try:
        canonical = normalize_url(urljoin(base, href))
        page_url = normalize_url(url)
    except ValueError:
        # An unresolvable canonical tells search engines nothing reliable;
        # it cannot point the page's indexation at another URL either.
        return True
    return canonical == page_url
