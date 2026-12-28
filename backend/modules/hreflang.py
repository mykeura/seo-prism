# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

import re
from typing import List, Dict
from urllib.parse import urlparse, urljoin
from bs4 import BeautifulSoup
from core.soup import soup_for
from core.url_utils import normalize_url
from database import Database


# BCP-47 primary language subtags that are 2 letters. An incomplete list here
# produced false "invalid code" issues for valid languages such as Catalan,
# Galician, Basque, Norwegian Bokmal or Icelandic.
_ISO_639_1 = frozenset("""
aa ab ae af ak am an ar as av ay az ba be bg bh bi bm bn bo br bs ca ce ch co
cr cs cu cv cy da de dv dz ee el en eo es et eu fa ff fi fj fo fr fy ga gd gl
gn gu gv ha he hi ho hr ht hu hy hz ia id ie ig ii ik io is it iu ja jv ka kg
ki kj kk kl km kn ko kr ks ku kv kw ky la lb lg li ln lo lt lu lv mg mh mi mk
ml mn mr ms mt my na nb nd ne ng nl nn no nr nv ny oc oj om or os pa pi pl ps
pt qu rm rn ro ru rw sa sc sd se sg si sk sl sm sn so sq sr ss st su sv sw ta
te tg th ti tk tl tn to tr ts tt tw ty ug uk ur uz ve vi vo wa wo xh yi yo za
zh zu
""".split())

# Deprecated ISO 639-1 codes still found in the wild.
_LEGACY_LANGUAGE_CODES = frozenset({'sh', 'mo', 'iw', 'in', 'ji', 'jw'})

# Primary language (2-3 letters) plus optional alphanumeric subtags of 1-8
# characters (script, region, variants and extensions).
_HREFLANG_SYNTAX = re.compile(r'^[a-z]{2,3}(?:-[a-z0-9]{1,8})*$')


def _rel_is(value, expected: str) -> bool:
    """bs4 passes multi-valued rel attributes to callables token by token."""
    return isinstance(value, str) and value.strip().lower() == expected


def is_valid_hreflang_code(code: str) -> bool:
    """Validate a BCP-47 language tag without rejecting unlisted languages."""
    normalized = (code or '').strip().lower()
    if not normalized:
        return False
    if normalized == 'x-default':
        return True
    # Private-use and grandfathered tags (x-..., i-...).
    if normalized.startswith(('x-', 'i-')):
        return True
    if not _HREFLANG_SYNTAX.match(normalized):
        return False

    primary = normalized.split('-', 1)[0]
    if len(primary) == 2:
        return primary in _ISO_639_1 or primary in _LEGACY_LANGUAGE_CODES
    # Three-letter ISO 639-2/3 codes are valid BCP-47 primary subtags; we
    # accept them instead of maintaining another incomplete whitelist.
    return True


class HreflangModule:
    """Module to validate hreflang tags for international SEO"""
    
    def __init__(self, db: Database):
        """
        Initialize the Hreflang module.
        
        Args:
            db: Database instance
        """
        self.db = db
    
    def analyze(self, scan_id: int, pages: List[Dict]) -> List[Dict]:
        """
        Analyze website for hreflang issues.
        
        Args:
            scan_id: Scan ID
            pages: List of pages from crawler
        
        Returns:
            List of hreflang issues found
        """
        issues = []
        
        for page in pages:
            if not page.get('html'):
                continue
                
            url = page['url']
            soup = soup_for(page)
            
            hreflang_links = soup.find_all('link', attrs={'rel': lambda v: _rel_is(v, 'alternate'), 'hreflang': True})
            
            if not hreflang_links:
                continue
            
            hreflang_data = []
            invalid_hreflangs = []
            for link in hreflang_links:
                # BCP-47 codes are case-insensitive; kept lowercase so
                # 'EN' and 'en' dedupe, match x-default and cross-page
                # return-link lookups instead of comparing bytewise.
                hreflang_value = link.get('hreflang', '').strip().lower()
                href_value = link.get('href', '').strip()

                if not hreflang_value:
                    continue
                if not href_value:
                    invalid_hreflangs.append({'hreflang': hreflang_value, 'href': ''})
                    continue
                try:
                    # Resolved against the effective base like canonical
                    # URLs: a relative href must still match the page
                    # URL for the self-reference/return-link checks.
                    resolved_href = urljoin(page.get('base_url') or url,
                                            href_value)
                except ValueError:
                    invalid_hreflangs.append({'hreflang': hreflang_value, 'href': href_value})
                    continue
                hreflang_data.append({
                    'hreflang': hreflang_value,
                    'href': resolved_href
                })

            # A tag whose href is unusable cannot satisfy a self-reference;
            # only ask for one when at least one annotation is resolvable.
            if hreflang_data:
                issues.extend(self._check_self_referencing(url, hreflang_data))
            issues.extend(self._check_x_default(url, hreflang_data))
            issues.extend(self._check_duplicate_codes(url, hreflang_data))
            # Invalid hrefs must not hide an invalid language code.
            issues.extend(self._check_invalid_codes(
                url, hreflang_data + invalid_hreflangs))
            issues.extend(self._check_return_links(url, hreflang_data, pages))
            issues.extend(self._check_missing_canonical(url, soup))
        
        for issue in issues:
            self.db.add_issue(
                scan_id=scan_id,
                issue_type=issue['issue_type'],
                url=issue['url'],
                source_page=issue['source_page'],
                description=issue['description'],
                severity=issue['severity']
            )
        
        return issues
    
    def _check_self_referencing(self, url: str, hreflang_data: List[Dict]) -> List[Dict]:
        """
        Check if the page references itself with hreflang.
        
        Args:
            url: Current page URL
            hreflang_data: List of hreflang tags
        
        Returns:
            List of issues
        """
        issues = []
        
        normalized_url = normalize_url(url)

        for data in hreflang_data:
            if normalize_url(data['href']) == normalized_url:
                return issues
        
        issues.append({
            'issue_type': 'hreflang_missing_self_reference',
            'url': url,
            'source_page': url,
            'description': 'Page does not reference itself with hreflang tag',
            'severity': 'high'
        })
        
        return issues
    
    def _check_x_default(self, url: str, hreflang_data: List[Dict]) -> List[Dict]:
        """
        Check if x-default is present.
        
        Args:
            url: Current page URL
            hreflang_data: List of hreflang tags
        
        Returns:
            List of issues
        """
        issues = []
        
        has_x_default = any(data['hreflang'].lower() == 'x-default' for data in hreflang_data)
        
        if not has_x_default and len(hreflang_data) > 0:
            issues.append({
                'issue_type': 'hreflang_missing_x_default',
                'url': url,
                'source_page': url,
                'description': 'Missing x-default hreflang tag for non-language-specific version',
                'severity': 'medium'
            })
        
        return issues
    
    def _check_duplicate_codes(self, url: str, hreflang_data: List[Dict]) -> List[Dict]:
        """
        Check for duplicate language codes.
        
        Args:
            url: Current page URL
            hreflang_data: List of hreflang tags
        
        Returns:
            List of issues
        """
        issues = []
        
        seen_codes = {}
        for data in hreflang_data:
            code = data['hreflang']
            # BCP-47 is case-insensitive: 'EN' and 'en' are the same
            # annotation, not two distinct ones.
            key = code.lower()
            if key in seen_codes:
                issues.append({
                    'issue_type': 'hreflang_duplicate_code',
                    'url': url,
                    'source_page': url,
                    'description': f'Duplicate hreflang code "{code}" found. First: {seen_codes[key]}, Second: {data["href"]}',
                    'severity': 'high'
                })
            else:
                seen_codes[key] = data['href']
        
        return issues
    
    def _check_invalid_codes(self, url: str, hreflang_data: List[Dict]) -> List[Dict]:
        """
        Check for invalid language codes.
        
        Args:
            url: Current page URL
            hreflang_data: List of hreflang tags
        
        Returns:
            List of issues
        """
        issues = []
        
        for data in hreflang_data:
            code = data['hreflang']
            
            if not is_valid_hreflang_code(code):
                issues.append({
                    'issue_type': 'hreflang_invalid_code',
                    'url': url,
                    'source_page': url,
                    'description': f'Invalid hreflang code "{code}" found',
                    'severity': 'high'
                })
        
        return issues
    
    def _check_return_links(self, url: str, hreflang_data: List[Dict], pages: List[Dict]) -> List[Dict]:
        """
        Check if hreflang links are bidirectional (return links).
        
        Args:
            url: Current page URL
            hreflang_data: List of hreflang tags
            pages: List of all pages
        
        Returns:
            List of issues
        """
        issues = []
        
        url_to_hreflang = {}
        for page in pages:
            if not page.get('html'):
                continue
            
            soup = soup_for(page)
            hreflang_links = soup.find_all('link', attrs={'rel': lambda v: _rel_is(v, 'alternate'), 'hreflang': True})
            
            page_hreflangs = {}
            page_base = page.get('base_url') or page['url']
            for link in hreflang_links:
                # Lowercased like the caller's hreflang_data so differing
                # case across pages still resolves the same annotation.
                hreflang_value = link.get('hreflang', '').strip().lower()
                href_value = link.get('href', '').strip()
                if hreflang_value and href_value:
                    try:
                        # Resolved against the target page's own base: its
                        # return link may be relative while this page's
                        # was not.
                        page_hreflangs[hreflang_value] = urljoin(page_base, href_value)
                    except ValueError:
                        # Malformed href (e.g. a broken IPv6 literal):
                        # leave the code unmapped so the return-link check
                        # reports it missing instead of crashing the scan.
                        continue
            
            url_to_hreflang[normalize_url(page['url'])] = page_hreflangs

        current_url = normalize_url(url)
        self_codes = {
            data['hreflang'].lower()
            for data in hreflang_data
            if normalize_url(data['href']) == current_url
        }
        # x-default identifies a fallback, not a language. A page that has
        # language self-references and is also the fallback must be checked
        # against its language aliases, regardless of tag ordering. A pure
        # fallback/selector page can still be referenced with x-default.
        current_codes = self_codes - {'x-default'} or self_codes
        if not current_codes:
            return issues

        checked_targets = set()
        expected_codes = ' or '.join(
            f'hreflang="{code}"' for code in sorted(current_codes))
        for data in hreflang_data:
            target_url = normalize_url(data['href'])
            if (target_url == current_url or target_url in checked_targets
                    or target_url not in url_to_hreflang):
                continue
            checked_targets.add(target_url)

            target_hreflangs = url_to_hreflang[target_url]
            # The code alone is not a return link: the target's annotation
            # for an applicable code must actually point back at this page.
            if not any(
                    code in target_hreflangs
                    and normalize_url(target_hreflangs[code]) == current_url
                    for code in current_codes):
                issues.append({
                    'issue_type': 'hreflang_missing_return_link',
                    'url': url,
                    'source_page': url,
                    'description': f'Missing return link: {target_url} does not reference back to {url} with {expected_codes}',
                    'severity': 'high'
                })

        return issues
    
    def _check_missing_canonical(self, url: str, soup: BeautifulSoup) -> List[Dict]:
        """
        Check if canonical tag is present when hreflang is used.
        
        Args:
            url: Current page URL
            soup: BeautifulSoup object
        
        Returns:
            List of issues
        """
        issues = []
        
        has_hreflang = soup.find('link', attrs={'rel': lambda v: _rel_is(v, 'alternate'), 'hreflang': True})
        
        if has_hreflang:
            canonical = soup.find('link', attrs={'rel': lambda v: _rel_is(v, 'canonical')})
            
            if not canonical:
                issues.append({
                    'issue_type': 'hreflang_missing_canonical',
                    'url': url,
                    'source_page': url,
                    'description': 'Page has hreflang tags but missing canonical tag',
                    'severity': 'high'
                })
        
        return issues