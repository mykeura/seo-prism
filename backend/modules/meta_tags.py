# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

from typing import List, Dict
from core.indexability import is_indexable
from core.soup import page_title, soup_for
from database import Database
from modules.header_hierarchy import analyze_header_hierarchy


class MetaTagsModule:
    """Module to validate meta tags in crawled pages - focused on missing tags only."""
    
    def __init__(self, db: Database):
        """
        Initialize the Meta Tags module.
        
        Args:
            db: Database instance
        """
        self.db = db
    
    def analyze(self, scan_id: int, crawled_pages: List[Dict]) -> List[Dict]:
        """
        Analyze crawled pages for missing meta tags only (not duplicates).
        
        Args:
            scan_id: Scan ID
            crawled_pages: List of crawled page results
        
        Returns:
            List of meta tag issues
        """
        issues = []
        
        h1_texts_by_url = {}
        h1_pages = {}
        h1_display = {}
        indexable_pages = set()
        for page in crawled_pages:
            page_h1_texts = []
            # Duplicate H1s are only compared between indexable pages (the
            # Screaming Frog rule): a noindex or canonicalised page does not
            # compete for a snippet, so it is not a duplicate.
            if is_indexable(page):
                indexable_pages.add(id(page))
            try:
                page_soup = soup_for(page)
                if page_soup:
                    for h1 in page_soup.find_all('h1'):
                        text = h1.get_text(strip=True)
                        if not text:
                            continue
                        normalized = text.lower()
                        page_h1_texts.append(normalized)
                        h1_display.setdefault(normalized, text)
                        if id(page) in indexable_pages:
                            h1_pages.setdefault(normalized, []).append(page['url'])
            except Exception as e:
                print(f"Error extracting H1 on {page['url']}: {str(e)}")
            h1_texts_by_url[page['url']] = page_h1_texts
        
        for page in crawled_pages:
            page_url = page['url']
            html = page.get('html')
            
            if not html:
                continue
            
            soup = soup_for(page)
            
            title = page_title(soup)

            if not title:
                issue = {
                    'issue_type': 'missing_title',
                    'url': page_url,
                    'source_page': page_url,
                    'description': 'Missing or empty <title> tag',
                    'severity': 'high'
                }
                issues.append(issue)
                
                self.db.add_issue(
                    scan_id=scan_id,
                    issue_type='missing_title',
                    url=page_url,
                    source_page=page_url,
                    description='Missing or empty <title> tag',
                    severity='high'
                )
            
            meta_descriptions = soup.find_all(
                'meta', attrs={'name': lambda value: value and value.lower() == 'description'})
            # A leading <meta name="description"> with empty content must
            # not shadow a valid one declared later in the document.
            description = next(
                (tag.get('content', '').strip() for tag in meta_descriptions
                 if tag.get('content', '').strip()),
                '')
            
            if not description:
                issue = {
                    'issue_type': 'missing_description',
                    'url': page_url,
                    'source_page': page_url,
                    'description': 'Missing or empty <meta name="description"> tag',
                    'severity': 'medium'
                }
                issues.append(issue)
                
                self.db.add_issue(
                    scan_id=scan_id,
                    issue_type='missing_description',
                    url=page_url,
                    source_page=page_url,
                    description='Missing or empty <meta name="description"> tag',
                    severity='medium'
                )
            
            h1_elements = soup.find_all('h1')
            
            if len(h1_elements) == 0:
                issue = {
                    'issue_type': 'missing_h1',
                    'url': page_url,
                    'source_page': page_url,
                    'description': 'The page does not contain any H1 header',
                    'severity': 'high'
                }
                issues.append(issue)
                
                self.db.add_issue(
                    scan_id=scan_id,
                    issue_type='missing_h1',
                    url=page_url,
                    source_page=page_url,
                    description='The page does not contain any H1 header',
                    severity='high'
                )
            elif len(h1_elements) > 1:
                issue = {
                    'issue_type': 'multiple_h1_same_page',
                    'url': page_url,
                    'source_page': page_url,
                    'description': f'The page contains {len(h1_elements)} H1 headers',
                    'severity': 'high'
                }
                issues.append(issue)
                
                self.db.add_issue(
                    scan_id=scan_id,
                    issue_type='multiple_h1_same_page',
                    url=page_url,
                    source_page=page_url,
                    description=f'The page contains {len(h1_elements)} H1 headers',
                    severity='high'
                )
            else:
                current_h1 = (h1_texts_by_url.get(page_url) or [''])[0]
                if not current_h1:
                    issue = {
                        'issue_type': 'empty_h1',
                        'url': page_url,
                        'source_page': page_url,
                        'description': 'The page contains an H1 header with no text content',
                        'severity': 'high'
                    }
                    issues.append(issue)
                    self.db.add_issue(
                        scan_id=scan_id,
                        issue_type='empty_h1',
                        url=page_url,
                        source_page=page_url,
                        description=issue['description'],
                        severity='high'
                    )
                other_urls = [] if id(page) not in indexable_pages else list(dict.fromkeys(
                    url for url in h1_pages.get(current_h1, [])
                    if url != page_url
                ))
                
                if other_urls:
                    count = len(other_urls)
                    preview = ', '.join(other_urls[:3])
                    if count > 3:
                        preview += f' and {count - 3} more'
                    display = h1_display.get(current_h1, current_h1)
                    description = (
                        f'Duplicate H1 "{display}" found on {count} other '
                        f'page{"s" if count != 1 else ""}: {preview}'
                    )
                    issue = {
                        'issue_type': 'duplicate_h1',
                        'url': page_url,
                        'source_page': page_url,
                        'description': description,
                        'severity': 'high'
                    }
                    issues.append(issue)

                    self.db.add_issue(
                        scan_id=scan_id,
                        issue_type='duplicate_h1',
                        url=page_url,
                        source_page=page_url,
                        description=description,
                        severity='high'
                    )
            
            header_hierarchy_issues = analyze_header_hierarchy(soup, page_url)
            for issue in header_hierarchy_issues:
                issues.append(issue)
                
                self.db.add_issue(
                    scan_id=scan_id,
                    issue_type=issue['issue_type'],
                    url=issue['url'],
                    source_page=issue['source_page'],
                    description=issue['description'],
                    severity=issue['severity']
                )
        
        return issues