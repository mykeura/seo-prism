# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

import asyncio
from typing import List, Dict
from database import Database
from core.indexability import is_indexable
from core.soup import page_title, soup_for


def _text_key(text: str) -> str:
    """Case/whitespace-insensitive key; the original is kept for messages."""
    return ' '.join(text.split()).casefold()


class DuplicateContentModule:
    """Module to detect duplicate titles and descriptions across pages"""
    
    def __init__(self, db: Database):
        """
        Initialize the Duplicate Content module.
        
        Args:
            db: Database instance
        """
        self.db = db
    
    def analyze(self, scan_id: int, pages: List[Dict]) -> List[Dict]:
        """
        Analyze website for duplicate titles and descriptions.
        
        Args:
            scan_id: Scan ID
            pages: List of pages from crawler
        
        Returns:
            List of duplicate content issues found
        """
        issues = []
        
        titles = {}
        descriptions = {}
        title_display = {}
        desc_display = {}
        
        for page in pages:
            if not page.get('html'):
                continue
            # Only indexable pages compete for a snippet: a noindex page or
            # one canonicalising elsewhere is not a duplicate in Google's
            # eyes (same rule Screaming Frog applies).
            if not is_indexable(page):
                continue

            url = page['url']

            soup = soup_for(page)

            title_match = page_title(soup) or None

            meta_descs = soup.find_all(
                'meta', attrs={'name': lambda value: value and value.lower() == 'description'})
            desc_match = next(
                (tag.get('content', '').strip() for tag in meta_descs
                 if tag.get('content', '').strip()),
                None)
            
            if title_match:
                key = _text_key(title_match)
                titles.setdefault(key, []).append(url)
                title_display.setdefault(key, title_match)

            if desc_match:
                key = _text_key(desc_match)
                descriptions.setdefault(key, []).append(url)
                desc_display.setdefault(key, desc_match)

        for key, urls in titles.items():
            if len(urls) > 1:
                title = title_display[key]
                for url in urls:
                    issue = {
                        'issue_type': 'duplicate_title',
                        'url': url,
                        'source_page': url,
                        'description': f'Duplicate title found across {len(urls)} pages: "{title[:50]}{"..." if len(title) > 50 else ""}"',
                        'severity': 'medium'
                    }
                    issues.append(issue)
                    self.db.add_issue(
                        scan_id=scan_id,
                        issue_type='duplicate_title',
                        url=url,
                        source_page=url,
                        description=issue['description'],
                        severity='medium'
                    )
        
        for key, urls in descriptions.items():
            if len(urls) > 1:
                desc = desc_display[key]
                for url in urls:
                    issue = {
                        'issue_type': 'duplicate_description',
                        'url': url,
                        'source_page': url,
                        'description': f'Duplicate meta description found across {len(urls)} pages: "{desc[:50]}{"..." if len(desc) > 50 else ""}"',
                        'severity': 'medium'
                    }
                    issues.append(issue)
                    self.db.add_issue(
                        scan_id=scan_id,
                        issue_type='duplicate_description',
                        url=url,
                        source_page=url,
                        description=issue['description'],
                        severity='medium'
                    )
        
        return issues