# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

from typing import Dict, Optional

from bs4 import BeautifulSoup


def soup_for(page: Dict) -> Optional[BeautifulSoup]:
    """
    Return a BeautifulSoup parse of page['html'], cached on the page dict.

    Analysis modules used to re-parse the same HTML once per module; caching
    the soup under the '_soup' key means each page is parsed at most once
    per scan.

    Args:
        page: Crawled page dict (must have a 'html' key or none)

    Returns:
        BeautifulSoup tree, or None when the page has no HTML
    """
    soup = page.get('_soup')
    if soup is None:
        html = page.get('html')
        if not html:
            return None
        soup = BeautifulSoup(html, 'html.parser')
        page['_soup'] = soup
    return soup


def page_title(soup: BeautifulSoup) -> str:
    """
    Text of the document <title>, or '' when absent.

    Only a <title> inside <head> counts: inline SVG elements carry their
    own <title> children, and soup.find('title') used to pick one up as
    the page title on documents without a real one. Falls back to a
    document-level search for pages with no <head> at all.
    """
    head = soup.find('head')
    tag = head.find('title') if head else soup.find('title')
    return tag.get_text().strip() if tag else ''


def fresh_soup_for(page: Dict) -> Optional[BeautifulSoup]:
    """
    Return a NEW BeautifulSoup parse of page['html'], never the shared cache.

    Use this in consumers that mutate the tree (decompose or extract nodes):
    soup_for() hands out one cached tree shared by every analysis module, so
    mutating it would corrupt the other modules' view of the page.
    """
    html = page.get('html')
    if not html:
        return None
    return BeautifulSoup(html, 'html.parser')
