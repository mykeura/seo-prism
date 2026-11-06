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

# One ideograph carries roughly a word of meaning — about 5 latin
# characters including the space — so CJK text needs a fraction of the
# latin character floor to carry the same amount of content.
_CJK_CHARS_PER_WORD = 5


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
            
            word_count, cjk_count = self._count_words(article_content)
            char_count = len(article_content)

            # Mostly-ideograph text is denser per character than latin
            # prose, so it is held to a proportional character floor; an
            # 800-ideograph article is not "thin" just because 800 < 1500.
            min_chars = (self.MIN_CHAR_COUNT // _CJK_CHARS_PER_WORD
                         if cjk_count * 2 > char_count
                         else self.MIN_CHAR_COUNT)

            if word_count < self.MIN_WORD_COUNT or char_count < min_chars:
                severity = 'high' if word_count < 100 else 'medium'

                description = (f'Page has thin content. Word count: {word_count} '
                               f'(minimum: {self.MIN_WORD_COUNT}), Character count: '
                               f'{char_count} (minimum: {min_chars})')
                issue = {
                    'issue_type': 'thin_content',
                    'url': page_url,
                    'source_page': page_url,
                    'description': description,
                    'severity': severity
                }
                issues.append(issue)

                self.db.add_issue(
                    scan_id=scan_id,
                    issue_type='thin_content',
                    url=page_url,
                    source_page=page_url,
                    description=description,
                    severity=severity
                )
        
        return issues
    
    @staticmethod
    def _count_words(text: str) -> tuple[int, int]:
        """
        Approximate word count plus the CJK character count, as a tuple.

        Plain split() counted a full Japanese/Chinese article as a handful
        of 'words' and flagged it as thin content, so every CJK ideograph
        counts as one word. A mixed token like 'word日本' contributes its
        ideographs AND one word for its non-CJK part instead of dropping
        the latin half.
        """
        words = 0
        cjk_chars = 0
        for token in text.split():
            token_cjk = len(_CJK_CHAR_RE.findall(token))
            cjk_chars += token_cjk
            words += token_cjk
            if token_cjk < len(token):
                # The token holds non-CJK text too: one latin-style word.
                words += 1
        return words, cjk_chars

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