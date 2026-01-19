"""
Base Scraper class with common functionality for all scrapers.

Provides:
- HTTP session management with user-agent rotation
- Rate limiting
- Retry logic
- Google search integration
- Common parsing utilities
"""
import logging
import random
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Dict, Any, Generator
from urllib.parse import urlparse, urljoin

import requests
from bs4 import BeautifulSoup
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

try:
    from googlesearch import search as google_search
except ImportError:
    google_search = None

import sys
sys.path.insert(0, str(__file__).rsplit("/", 2)[0])
from config import (
    SCRAPING_CONFIG,
    USER_AGENTS,
    PATTERNS,
    TARGET_QSR_BRANDS,
)

# Configure logging
logger = logging.getLogger(__name__)


@dataclass
class ScraperResult:
    """Container for scraped data from a single source."""

    source_url: str
    signal_type: str  # job, news, permit, location
    raw_text: str = ""
    qsr_brand: str = "N/A"
    location_address: str = "N/A"
    projected_open_date: str = "N/A"
    company_name: str = "N/A"
    llc_name: str = "N/A"
    additional_data: Dict[str, Any] = field(default_factory=dict)
    scraped_at: str = field(default_factory=lambda: datetime.now().isoformat())
    confidence_score: float = 0.0  # 0-1 score for lead quality

    def __repr__(self) -> str:
        return f"ScraperResult(brand={self.qsr_brand}, addr={self.location_address[:30]}...)"


class BaseScraper(ABC):
    """
    Abstract base class for all scrapers.

    Provides common functionality:
    - HTTP requests with user-agent rotation
    - Rate limiting between requests
    - Retry logic for failed requests
    - Google search integration
    - HTML parsing utilities
    """

    def __init__(self):
        self.session = requests.Session()
        self.min_delay = SCRAPING_CONFIG["min_delay"]
        self.max_delay = SCRAPING_CONFIG["max_delay"]
        self.timeout = SCRAPING_CONFIG["request_timeout"]
        self.max_results = SCRAPING_CONFIG["max_search_results"]
        self._last_request_time = 0

    def _get_random_user_agent(self) -> str:
        """Get a random user agent from the pool."""
        return random.choice(USER_AGENTS)

    def _rate_limit(self) -> None:
        """Enforce rate limiting between requests."""
        elapsed = time.time() - self._last_request_time
        delay = random.uniform(self.min_delay, self.max_delay)
        if elapsed < delay:
            sleep_time = delay - elapsed
            logger.debug(f"Rate limiting: sleeping {sleep_time:.2f}s")
            time.sleep(sleep_time)
        self._last_request_time = time.time()

    def _get_headers(self) -> Dict[str, str]:
        """Get request headers with rotated user agent."""
        return {
            "User-Agent": self._get_random_user_agent(),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
            "Accept-Encoding": "gzip, deflate",
            "DNT": "1",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
        }

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((requests.RequestException, ConnectionError)),
    )
    def fetch_page(self, url: str) -> Optional[str]:
        """
        Fetch a page with retry logic and rate limiting.

        Args:
            url: The URL to fetch

        Returns:
            HTML content as string, or None if failed
        """
        self._rate_limit()

        try:
            logger.info(f"Fetching: {url}")
            response = self.session.get(
                url,
                headers=self._get_headers(),
                timeout=self.timeout,
                allow_redirects=True,
            )
            response.raise_for_status()
            return response.text

        except requests.RequestException as e:
            logger.warning(f"Failed to fetch {url}: {e}")
            raise

    def parse_html(self, html: str) -> BeautifulSoup:
        """Parse HTML content into BeautifulSoup object."""
        return BeautifulSoup(html, "lxml")

    def google_search(self, query: str, num_results: int = None) -> Generator[str, None, None]:
        """
        Perform a Google search and yield result URLs.

        Args:
            query: Search query string
            num_results: Maximum number of results (default from config)

        Yields:
            URLs from search results
        """
        if google_search is None:
            logger.error("googlesearch-python not installed")
            return

        num_results = num_results or self.max_results

        try:
            logger.info(f"Google search: {query}")
            self._rate_limit()

            url_count = 0
            for url in google_search(query, num_results=num_results, lang="en"):
                url_count += 1
                logger.debug(f"  Found URL [{url_count}]: {url[:80]}...")
                yield url
                self._rate_limit()

            if url_count == 0:
                logger.warning(f"  No URLs returned from Google search, trying DuckDuckGo...")
                # Fallback to DuckDuckGo
                for url in self._duckduckgo_search(query, num_results):
                    yield url
            else:
                logger.debug(f"  Total URLs from search: {url_count}")

        except Exception as e:
            logger.error(f"Google search failed for '{query}': {e}")

    def _duckduckgo_search(self, query: str, num_results: int = 10) -> Generator[str, None, None]:
        """
        Fallback search using DuckDuckGo HTML.

        Args:
            query: Search query
            num_results: Max results to return

        Yields:
            URLs from search results
        """
        from urllib.parse import quote_plus, urljoin
        import re

        try:
            search_url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
            self._rate_limit()

            response = self.session.get(
                search_url,
                headers=self._get_headers(),
                timeout=self.timeout,
            )
            response.raise_for_status()

            soup = BeautifulSoup(response.text, "lxml")
            url_count = 0

            # Find result links
            for result in soup.find_all("a", class_="result__a"):
                href = result.get("href", "")
                if href and href.startswith("http"):
                    url_count += 1
                    logger.debug(f"  DuckDuckGo URL [{url_count}]: {href[:80]}...")
                    yield href
                    self._rate_limit()
                    if url_count >= num_results:
                        break

            if url_count > 0:
                logger.info(f"  DuckDuckGo returned {url_count} results")

        except Exception as e:
            logger.warning(f"DuckDuckGo search failed: {e}")

    def extract_addresses(self, text: str) -> List[str]:
        """Extract US addresses from text."""
        matches = PATTERNS["address"].findall(text)
        # Clean up and deduplicate
        addresses = list(set(match.strip() for match in matches))
        return addresses

    def extract_opening_date(self, text: str) -> Optional[str]:
        """Extract projected opening date from text."""
        match = PATTERNS["opening_date"].search(text)
        if match:
            groups = match.groups()
            # Construct date string from captured groups
            date_parts = [g for g in groups if g]
            return " ".join(date_parts)
        return None

    def extract_llc(self, text: str) -> Optional[str]:
        """Extract LLC/company name from text."""
        match = PATTERNS["llc"].search(text)
        if match:
            return match.group(1).strip()
        return None

    def extract_email(self, text: str) -> Optional[str]:
        """Extract email address from text."""
        match = PATTERNS["email"].search(text)
        if match:
            return match.group(0)
        return None

    def extract_phone(self, text: str) -> Optional[str]:
        """Extract phone number from text."""
        match = PATTERNS["phone"].search(text)
        if match:
            return match.group(0)
        return None

    def extract_linkedin(self, text: str) -> Optional[str]:
        """Extract LinkedIn URL from text."""
        match = PATTERNS["linkedin"].search(text)
        if match:
            url = match.group(0)
            if not url.startswith("http"):
                url = "https://" + url
            return url
        return None

    def identify_qsr_brand(self, text: str) -> Optional[str]:
        """
        Identify QSR brand mentioned in text.

        Args:
            text: Text to search for brand mentions

        Returns:
            Brand name if found, None otherwise
        """
        text_lower = text.lower()
        for brand in TARGET_QSR_BRANDS:
            if brand.lower() in text_lower:
                return brand
        return None

    def clean_text(self, text: str) -> str:
        """Clean and normalize extracted text."""
        # Remove extra whitespace
        text = " ".join(text.split())
        # Remove common noise
        text = text.replace("\n", " ").replace("\t", " ")
        return text.strip()

    def calculate_confidence(self, result: ScraperResult) -> float:
        """
        Calculate confidence score for a scraped result.

        Higher scores indicate more complete/reliable data.
        """
        score = 0.0

        # Brand identified
        if result.qsr_brand != "N/A":
            score += 0.3

        # Address found
        if result.location_address != "N/A":
            score += 0.3

        # Opening date found
        if result.projected_open_date != "N/A":
            score += 0.2

        # Company/LLC found
        if result.company_name != "N/A" or result.llc_name != "N/A":
            score += 0.2

        return min(score, 1.0)

    @abstractmethod
    def scrape(self, **kwargs) -> List[ScraperResult]:
        """
        Main scraping method - must be implemented by subclasses.

        Returns:
            List of ScraperResult objects
        """
        pass

    @abstractmethod
    def get_search_queries(self, **kwargs) -> List[str]:
        """
        Generate search queries for this scraper type.

        Returns:
            List of search query strings
        """
        pass
