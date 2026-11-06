# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

from typing import List, Dict
from bs4 import BeautifulSoup
from core.soup import fresh_soup_for
from database import Database
import re

# Hiragana/Katakana and CJK ideographs: Japanese and Chinese text uses no
# spaces, so each character counts as one "word" unit.
_CJK_CHAR_RE = re.compile(
    '[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]')


class ThinContentModule:
    """Module to detect pages with thin content (little content)."""
    
    MIN_WORD_COUNT = 300
    
    MIN_CHAR_COUNT = 1500
    
    def __init__(self, db: Database):
        """
        Initialize the Thin Content module.
        
        Args:
            db: Database instance
        """
        self.db = db
    
    def analyze(self, scan_id: int, crawled_pages: List[Dict]) -> List[Dict]:
        """
        Analyze crawled pages for thin content issues.
        
        Args:
            scan_id: Scan ID
            crawled_pages: List of crawled page results
        
        Returns:
            List of thin content issues
        """
        issues = []
        
        for page in crawled_pages:
            page_url = page['url']
            html = page.get('html')
            
            if not html:
                continue
            
            soup = fresh_soup_for(page)
            
            article_content = self._extract_article_content(soup)
            
            word_count = self._count_words(article_content)
            char_count = len(article_content)
            
            if word_count < self.MIN_WORD_COUNT or char_count < self.MIN_CHAR_COUNT:
                severity = 'high' if word_count < 100 else 'medium'
                
                issue = {
                    'issue_type': 'thin_content',
                    'url': page_url,
                    'source_page': page_url,
                    'description': f'Page has thin content. Word count: {word_count} (minimum: {self.MIN_WORD_COUNT}), Character count: {char_count} (minimum: {self.MIN_CHAR_COUNT})',
                    'severity': severity
                }
                issues.append(issue)
                
                self.db.add_issue(
                    scan_id=scan_id,
                    issue_type='thin_content',
                    url=page_url,
                    source_page=page_url,
                    description=f'Page has thin content. Word count: {word_count} (minimum: {self.MIN_WORD_COUNT}), Character count: {char_count} (minimum: {self.MIN_CHAR_COUNT})',
                    severity=severity
                )
        
        return issues
    
    @staticmethod
    def _count_words(text: str) -> int:
        """
        Approximate word count: whitespace-separated tokens plus each CJK
        ideograph. Plain split() counted a full Japanese/Chinese article
        as a handful of 'words' and flagged it as thin content.
        """
        cjk = _CJK_CHAR_RE.findall(text)
        latin_words = [t for t in text.split() if not _CJK_CHAR_RE.search(t)]
        return len(latin_words) + len(cjk)

    def _extract_article_content(self, soup: BeautifulSoup) -> str:
        """
        Extract article content from HTML, excluding title and non-content elements.
        
        Args:
            soup: BeautifulSoup object
        
        Returns:
            Cleaned article content text
        """
        for element in soup.find_all(['nav', 'header', 'footer', 'aside', 'script', 'style', 
                                      'noscript', 'iframe', 'svg', 'form', 'button', 'input',
                                      'textarea', 'select', 'option', 'label', 'fieldset']):
            element.decompose()
        
        for element in soup.find_all(['title', 'h1']):
            element.decompose()
        
        main_content = (
            soup.find('main') or 
            soup.find('article') or 
            soup.find('div', {'class': re.compile(r'content|article|post|entry', re.I)}) or
            soup.find('div', {'id': re.compile(r'content|article|post|entry', re.I)}) or
            soup.body
        )
        
        if main_content:
            text = main_content.get_text(separator=' ', strip=True)
        else:
            text = soup.get_text(separator=' ', strip=True)
        
        text = self._clean_text(text)
        
        return text
    
    def _clean_text(self, text: str) -> str:
        """
        Clean extracted text by removing extra whitespace and special characters.
        
        Args:
            text: Raw text
        
        Returns:
            Cleaned text
        """
        text = re.sub(r'\s+', ' ', text)
        
        text = text.strip()
        
        return text