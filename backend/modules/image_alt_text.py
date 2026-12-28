# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

from typing import List, Dict
from core.soup import soup_for
from database import Database


class ImageAltTextModule:
    """Detect missing or uninformative alt text, excluding explicit decoration."""
    
    def __init__(self, db: Database):
        """
        Initialize the Image Alt Text module.
        
        Args:
            db: Database instance
        """
        self.db = db
    
    def analyze(self, scan_id: int, pages: List[Dict]) -> List[Dict]:
        """
        Analyze website for images without alt attributes.
        
        Args:
            scan_id: Scan ID
            pages: List of pages from crawler
        
        Returns:
            List of image alt text issues found
        """
        issues = []
        
        for page in pages:
            if not page.get('html'):
                continue
                
            url = page['url']
            soup = soup_for(page)
            
            img_tags = soup.find_all('img')
            
            for img in img_tags:
                alt_attr = img.get('alt')
                # An intentionally empty alt is valid for explicitly
                # decorative images. Do not give them an SEO penalty. Keep
                # reporting absent alt and empty alt without a decorative
                # signal: the crawler cannot infer the image's purpose.
                if alt_attr is not None and not alt_attr.strip():
                    role = img.get('role', '').strip().lower()
                    aria_hidden = img.get('aria-hidden', '').strip().lower()
                    if role in {'none', 'presentation'} or aria_hidden == 'true':
                        continue

                if alt_attr is None or not alt_attr.strip():
                    img_src = img.get('src', 'Unknown')
                    
                    issue = {
                        'issue_type': 'missing_alt_text',
                        'url': url,
                        'source_page': url,
                        'description': f'Image without alt attribute: {img_src}',
                        'severity': 'medium'
                    }
                    issues.append(issue)
                    self.db.add_issue(
                        scan_id=scan_id,
                        issue_type='missing_alt_text',
                        url=url,
                        source_page=url,
                        description=issue['description'],
                        severity='medium'
                    )
                elif len(alt_attr.strip()) < 5:  # Very short alt text (might be placeholder)
                    img_src = img.get('src', 'Unknown')
                    
                    issue = {
                        'issue_type': 'short_alt_text',
                        'url': url,
                        'source_page': url,
                        'description': f'Image with very short alt text: {img_src} (alt: "{alt_attr}")',
                        'severity': 'low'
                    }
                    issues.append(issue)
                    self.db.add_issue(
                        scan_id=scan_id,
                        issue_type='short_alt_text',
                        url=url,
                        source_page=url,
                        description=issue['description'],
                        severity='low'
                    )
        
        return issues