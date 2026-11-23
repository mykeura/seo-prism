# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

import re
from typing import List, Dict
from core.soup import soup_for
from database import Database


def collect_robots_directives(soup) -> List[str]:
    """Flattened, deduped directives across every robots meta tag.

    Covers <meta name="robots|googlebot|bingbot">; Google's 'none' expands
    to exactly noindex + nofollow. Shared by the meta-robots module and the
    indexability check so 'noindex' means the same thing in both.
    """
    meta_robots = soup.find_all('meta', attrs={
        'name': lambda x: isinstance(x, str)
        and x.strip().lower() in ('robots', 'googlebot', 'bingbot')
    })

    directives = []
    seen = set()
    for meta in meta_robots:
        content = meta.get('content', '').strip().lower()

        if not content:
            continue

        for directive in (d for d in re.split(r'[\s,]+', content) if d):
            expanded = ('noindex', 'nofollow') if directive == 'none' else (directive,)
            for item in expanded:
                if item not in seen:
                    seen.add(item)
                    directives.append(item)
    return directives


class MetaRobotsModule:
    """Module to analyze meta robots directives and detect issues"""
    
    def __init__(self, db: Database):
        """
        Initialize the Meta Robots module.
        
        Args:
            db: Database instance
        """
        self.db = db
    
    def analyze(self, scan_id: int, pages: List[Dict]) -> List[Dict]:
        """
        Analyze website for meta robots directives.
        
        Args:
            scan_id: Scan ID
            pages: List of pages from crawler
        
        Returns:
            List of meta robots issues found
        """
        issues = []
        
        for page in pages:
            if not page.get('html'):
                continue
                
            url = page['url']
            soup = soup_for(page)
            
            directives = collect_robots_directives(soup)
            if not directives:
                continue

            for directive in directives:
                if directive == 'noindex':
                    issue = {
                        'issue_type': 'meta_robots_noindex',
                        'url': url,
                        'source_page': url,
                        'description': 'Page has meta robots noindex directive - will not be indexed by search engines',
                        'severity': 'high'
                    }
                    issues.append(issue)
                    self.db.add_issue(
                        scan_id=scan_id,
                        issue_type='meta_robots_noindex',
                        url=url,
                        source_page=url,
                        description=issue['description'],
                        severity='high'
                    )
                    
                elif directive == 'nofollow':
                    issue = {
                        'issue_type': 'meta_robots_nofollow',
                        'url': url,
                        'source_page': url,
                        'description': 'Page has meta robots nofollow directive - links will not be followed by search engines',
                        'severity': 'medium'
                    }
                    issues.append(issue)
                    self.db.add_issue(
                        scan_id=scan_id,
                        issue_type='meta_robots_nofollow',
                        url=url,
                        source_page=url,
                        description=issue['description'],
                        severity='medium'
                    )
                    
                elif directive == 'nosnippet':
                    issue = {
                        'issue_type': 'meta_robots_nosnippet',
                        'url': url,
                        'source_page': url,
                        'description': 'Page has meta robots nosnippet directive - no snippet will be shown in search results',
                        'severity': 'medium'
                    }
                    issues.append(issue)
                    self.db.add_issue(
                        scan_id=scan_id,
                        issue_type='meta_robots_nosnippet',
                        url=url,
                        source_page=url,
                        description=issue['description'],
                        severity='medium'
                    )
                    
                elif directive == 'noarchive':
                    issue = {
                        'issue_type': 'meta_robots_noarchive',
                        'url': url,
                        'source_page': url,
                        'description': 'Page has meta robots noarchive directive - no cached copy will be stored',
                        'severity': 'info'
                    }
                    issues.append(issue)
                    self.db.add_issue(
                        scan_id=scan_id,
                        issue_type='meta_robots_noarchive',
                        url=url,
                        source_page=url,
                        description=issue['description'],
                        severity='info'
                    )
                    
                elif directive == 'notranslate':
                    issue = {
                        'issue_type': 'meta_robots_notranslate',
                        'url': url,
                        'source_page': url,
                        'description': 'Page has meta robots notranslate directive - no translation will be offered',
                        'severity': 'info'
                    }
                    issues.append(issue)
                    self.db.add_issue(
                        scan_id=scan_id,
                        issue_type='meta_robots_notranslate',
                        url=url,
                        source_page=url,
                        description=issue['description'],
                        severity='info'
                    )
                    
                elif directive == 'noimageindex':
                    issue = {
                        'issue_type': 'meta_robots_noimageindex',
                        'url': url,
                        'source_page': url,
                        'description': 'Page has meta robots noimageindex directive - images will not be indexed',
                        'severity': 'medium'
                    }
                    issues.append(issue)
                    self.db.add_issue(
                        scan_id=scan_id,
                        issue_type='meta_robots_noimageindex',
                        url=url,
                        source_page=url,
                        description=issue['description'],
                        severity='medium'
                    )
                    
                elif directive.startswith('unavailable_after'):
                    issue = {
                        'issue_type': 'meta_robots_unavailable_after',
                        'url': url,
                        'source_page': url,
                        'description': f'Page has meta robots unavailable_after directive: {directive}',
                        'severity': 'info'
                    }
                    issues.append(issue)
                    self.db.add_issue(
                        scan_id=scan_id,
                        issue_type='meta_robots_unavailable_after',
                        url=url,
                        source_page=url,
                        description=issue['description'],
                        severity='info'
                    )
        
        return issues