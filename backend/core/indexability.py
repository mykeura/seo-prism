# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""Whether a crawled page can appear in a search index.

Duplicate-content checks (and any comparison that wants to mirror
Screaming Frog) must only run over indexable pages: a noindex or
canonicalised page is not a candidate for ranking, so flagging its title
or H1 as a duplicate is noise.
"""

from typing import Dict
from urllib.parse import urljoin

from core.soup import soup_for
from core.url_utils import normalize_url
from modules.canonical_tags import CanonicalTagsModule
from modules.meta_robots import collect_robots_directives


def is_indexable(page: Dict) -> bool:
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
    x_tokens = {token.strip().lower()
                for token in x_robots.replace(',', ' ').split()
                if token.strip()}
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
