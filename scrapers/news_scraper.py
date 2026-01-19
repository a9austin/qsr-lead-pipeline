"""
News & PR Signal Scraper for QSR Lead Generation.

Searches news outlets and press release sites for franchise signals:
- Signed franchise agreements
- Development agreements
- Multi-unit franchise deals
- Expansion announcements
- New franchisee announcements

Sources:
- Google News
- PR Newswire
- Business Wire
- QSR Magazine
- Nation's Restaurant News
- Franchise Times
- Local business journals
"""
import logging
import re
from typing import List, Optional, Dict, Any
from urllib.parse import urlparse, quote_plus
from datetime import datetime, timedelta

from bs4 import BeautifulSoup

import sys
sys.path.insert(0, str(__file__).rsplit("/", 2)[0])
from config import SEARCH_QUERIES, TARGET_QSR_BRANDS
from .base_scraper import BaseScraper, ScraperResult

logger = logging.getLogger(__name__)


class NewsSignalScraper(BaseScraper):
    """
    Scraper for news and PR signals indicating QSR franchise activity.

    Looks for articles mentioning:
    - Franchise agreements
    - Development deals
    - Multi-unit expansions
    - New franchisee announcements
    """

    SIGNAL_TYPE = "news"

    # News/PR domains to prioritize
    NEWS_DOMAINS = [
        "prnewswire.com",
        "businesswire.com",
        "qsrmagazine.com",
        "nrn.com",  # Nation's Restaurant News
        "franchisetimes.com",
        "franchising.com",
        "restaurantbusinessonline.com",
        "bizjournals.com",
        "franchisewire.com",
        "1851franchise.com",
        "bluemaumau.org",
        "franchisehelp.com",
    ]

    # Keywords indicating franchise deals
    FRANCHISE_KEYWORDS = [
        "franchise agreement",
        "development agreement",
        "multi-unit",
        "area developer",
        "franchise deal",
        "new franchisee",
        "signed agreement",
        "franchise expansion",
        "opening new locations",
        "restaurant expansion",
        "unit deal",
        "franchise rights",
    ]

    # Patterns for extracting deal details
    DEAL_PATTERNS = {
        "units": re.compile(r"(\d+)[-\s]*(?:unit|location|restaurant|store)s?", re.I),
        "market": re.compile(r"(?:in|across|throughout)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?(?:,\s*[A-Z]{2})?)", re.I),
        "franchisee": re.compile(r"(?:franchisee|operator|owner)\s+([A-Z][a-z]+\s+[A-Z][a-z]+)", re.I),
    }

    def get_search_queries(
        self,
        brands: List[str] = None,
        days_back: int = 90,
    ) -> List[str]:
        """
        Generate news search queries for franchise signals.

        Args:
            brands: List of target brands
            days_back: How far back to search (for date filtering)

        Returns:
            List of search query strings
        """
        brands = brands or TARGET_QSR_BRANDS
        queries = []

        for brand in brands:
            for query_template in SEARCH_QUERIES["news_signals"]:
                query = query_template.format(brand=brand)
                queries.append(query)

        # Add generic franchise deal queries
        queries.extend([
            '"signed franchise agreement" restaurant 2025',
            '"development agreement" QSR 2025',
            '"multi-unit franchise" deal restaurant',
            '"area developer" "quick service"',
            '"franchise expansion" "new locations" restaurant',
        ])

        return list(set(queries))

    def scrape(
        self,
        brands: List[str] = None,
        max_queries: int = 30,
    ) -> List[ScraperResult]:
        """
        Scrape news sources for franchise signals.

        Args:
            brands: Target QSR brands to search
            max_queries: Maximum number of search queries to run

        Returns:
            List of ScraperResult objects
        """
        results = []
        queries = self.get_search_queries(brands)[:max_queries]

        logger.info(f"Running {len(queries)} news signal queries")

        for query in queries:
            try:
                # Search Google for news articles
                for url in self.google_search(query, num_results=10):
                    if self._is_relevant_url(url):
                        page_results = self._scrape_news_page(url, query)
                        results.extend(page_results)

            except Exception as e:
                logger.error(f"Error processing query '{query}': {e}")
                continue

        # Deduplicate
        seen_urls = set()
        unique_results = []
        for r in results:
            if r.source_url not in seen_urls:
                seen_urls.add(r.source_url)
                unique_results.append(r)

        logger.info(f"Found {len(unique_results)} news signal leads")
        return unique_results

    def _is_relevant_url(self, url: str) -> bool:
        """Check if URL is from a relevant news source."""
        url_lower = url.lower()

        # Skip obvious non-content URLs
        skip_domains = ["google.com", "youtube.com", "facebook.com", "twitter.com", "instagram.com", "linkedin.com/company", "yelp.com", "tripadvisor.com"]
        if any(skip in url_lower for skip in skip_domains):
            logger.debug(f"  Skipping social/review URL: {url[:60]}...")
            return False

        # Prioritize known news domains
        for domain in self.NEWS_DOMAINS:
            if domain in url_lower:
                logger.debug(f"  Accepting news domain: {url[:60]}...")
                return True

        # Accept general news/content sites (loosened criteria)
        news_indicators = ["news", "press", "pr", "article", "story", "franchise", "business", "restaurant", "qsr", "food", "blog", "media", "wire", ".com/2"]
        if any(ind in url_lower for ind in news_indicators):
            logger.debug(f"  Accepting URL with indicator: {url[:60]}...")
            return True

        # Accept any URL that's not obviously wrong (very permissive)
        logger.debug(f"  Accepting URL (permissive mode): {url[:60]}...")
        return True

    def _scrape_news_page(self, url: str, query: str) -> List[ScraperResult]:
        """
        Scrape a news article for franchise deal information.

        Args:
            url: Article URL
            query: Original search query

        Returns:
            List of ScraperResult objects
        """
        results = []

        try:
            html = self.fetch_page(url)
            if not html:
                return results

            soup = self.parse_html(html)
            text = soup.get_text(separator=" ", strip=True)

            # Check for franchise keywords
            if not self._has_franchise_signals(text):
                return results

            # Extract article content
            article_text = self._extract_article_text(soup)

            result = ScraperResult(
                source_url=url,
                signal_type=self.SIGNAL_TYPE,
                raw_text=article_text[:5000],
            )

            # Extract brand
            result.qsr_brand = self._extract_brand(soup, article_text) or "N/A"

            # Extract franchisee name
            franchisee = self._extract_franchisee(article_text)
            if franchisee:
                result.company_name = franchisee

            # Extract LLC if mentioned
            result.llc_name = self.extract_llc(article_text) or "N/A"

            # Extract location/market
            result.location_address = self._extract_market(article_text) or "N/A"

            # Extract opening date if mentioned
            result.projected_open_date = self.extract_opening_date(article_text) or "N/A"

            # Extract deal details
            result.additional_data = self._extract_deal_details(article_text)

            # Calculate confidence
            result.confidence_score = self.calculate_confidence(result)

            # Add if we have meaningful data
            if result.qsr_brand != "N/A":
                results.append(result)
                logger.info(
                    f"Found news lead: {result.qsr_brand} - "
                    f"{result.additional_data.get('units', 'N/A')} units in {result.location_address}"
                )

        except Exception as e:
            logger.warning(f"Error scraping news page {url}: {e}")

        return results

    def _has_franchise_signals(self, text: str) -> bool:
        """Check if text contains franchise-related signals."""
        text_lower = text.lower()
        return any(keyword in text_lower for keyword in self.FRANCHISE_KEYWORDS)

    def _extract_article_text(self, soup: BeautifulSoup) -> str:
        """Extract main article text from page."""
        # Try common article content selectors
        article_selectors = [
            "article",
            {"class": re.compile(r"article|content|story|post", re.I)},
            {"itemprop": "articleBody"},
            {"role": "article"},
            "main",
        ]

        for selector in article_selectors:
            if isinstance(selector, str):
                elem = soup.find(selector)
            else:
                elem = soup.find(attrs=selector)

            if elem:
                # Remove script/style elements
                for script in elem.find_all(["script", "style", "nav", "footer"]):
                    script.decompose()
                return elem.get_text(separator=" ", strip=True)

        # Fallback to body text
        return soup.get_text(separator=" ", strip=True)

    def _extract_brand(self, soup: BeautifulSoup, text: str) -> Optional[str]:
        """Extract QSR brand from article."""
        # Check text for known brands
        brand = self.identify_qsr_brand(text)
        if brand:
            return brand

        # Check title
        title = soup.find("title")
        if title:
            brand = self.identify_qsr_brand(title.get_text())
            if brand:
                return brand

        # Check h1
        h1 = soup.find("h1")
        if h1:
            brand = self.identify_qsr_brand(h1.get_text())
            if brand:
                return brand

        return None

    def _extract_franchisee(self, text: str) -> Optional[str]:
        """Extract franchisee/owner name from article."""
        match = self.DEAL_PATTERNS["franchisee"].search(text)
        if match:
            return match.group(1)

        # Look for other patterns
        patterns = [
            r"([A-Z][a-z]+\s+[A-Z][a-z]+),?\s+(?:a|the)\s+(?:local|experienced)?\s*(?:franchisee|operator)",
            r"(?:franchisee|owner|operator)\s+([A-Z][a-z]+\s+[A-Z][a-z]+)",
            r"([A-Z][a-z]+\s+[A-Z][a-z]+)\s+(?:has signed|signed|acquired)",
        ]

        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return match.group(1)

        return None

    def _extract_market(self, text: str) -> Optional[str]:
        """Extract target market/location from article."""
        match = self.DEAL_PATTERNS["market"].search(text)
        if match:
            return match.group(1)

        # Try standard address extraction
        addresses = self.extract_addresses(text)
        if addresses:
            return addresses[0]

        # Look for city mentions
        city_pattern = r"(?:in|throughout|across)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?),?\s+([A-Z]{2})"
        match = re.search(city_pattern, text)
        if match:
            return f"{match.group(1)}, {match.group(2)}"

        return None

    def _extract_deal_details(self, text: str) -> Dict[str, Any]:
        """Extract additional deal details from article."""
        details = {}

        # Number of units
        match = self.DEAL_PATTERNS["units"].search(text)
        if match:
            details["units"] = int(match.group(1))

        # Look for timeline
        timeline_patterns = [
            r"(?:over|within|in)\s+(?:the\s+)?(?:next\s+)?(\d+)\s+years?",
            r"by\s+(20\d{2})",
        ]
        for pattern in timeline_patterns:
            match = re.search(pattern, text)
            if match:
                details["timeline"] = match.group(1)
                break

        # Look for investment amount
        investment_pattern = r"\$(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:million|M|k|thousand)?"
        match = re.search(investment_pattern, text, re.I)
        if match:
            details["investment"] = match.group(0)

        return details

    def scrape_pr_newswire(self, brand: str) -> List[ScraperResult]:
        """
        Direct PR Newswire search for franchise news.

        Args:
            brand: QSR brand to search

        Returns:
            List of ScraperResult objects
        """
        results = []
        url = f"https://www.prnewswire.com/search/news/?keyword={quote_plus(brand + ' franchise')}"

        try:
            html = self.fetch_page(url)
            if not html:
                return results

            soup = self.parse_html(html)

            # Find news items
            news_items = soup.find_all("div", class_=re.compile(r"news-item|card"))

            for item in news_items[:10]:
                text = item.get_text(separator=" ", strip=True)
                if self._has_franchise_signals(text):
                    # Get link
                    link = item.find("a", href=True)
                    item_url = link["href"] if link else url

                    result = ScraperResult(
                        source_url=item_url,
                        signal_type=self.SIGNAL_TYPE,
                        raw_text=text[:2000],
                        qsr_brand=brand,
                    )
                    results.append(result)

        except Exception as e:
            logger.error(f"Error scraping PR Newswire: {e}")

        return results

    def scrape_direct_sources(self, brand: str) -> List[ScraperResult]:
        """
        Directly scrape known franchise news sources (fallback when Google is blocked).

        Args:
            brand: QSR brand to search

        Returns:
            List of ScraperResult objects
        """
        results = []
        brand_slug = brand.lower().replace("'", "").replace(" ", "-")
        brand_query = quote_plus(brand)

        # Direct URLs to scrape (verified working sources)
        direct_sources = [
            # Franchise Chatter - great source for franchise news
            f"https://www.franchisechatter.com/?s={brand_query}",
            # Restaurant Business
            f"https://www.restaurantbusinessonline.com/search?query={brand_query}",
            # Franchise Times
            f"https://www.franchisetimes.com/?s={brand_query}",
            # 1851 Franchise
            f"https://1851franchise.com/?s={brand_query}+franchise",
            # Brand's own franchise page (if exists)
            f"https://www.{brand_slug}.com/franchise",
            f"https://www.{brand_slug}.com/own-a-{brand_slug}",
        ]

        for url in direct_sources:
            try:
                logger.info(f"Scraping direct source: {url[:60]}...")
                html = self.fetch_page(url)
                if not html:
                    continue

                soup = self.parse_html(html)

                # Find article links (pass base_url for relative URL resolution)
                article_links = self._find_article_links(soup, brand, base_url=url)
                logger.info(f"  Found {len(article_links)} potential article links")

                for link_url, title in article_links[:5]:  # Limit per source
                    # Fetch the article
                    article_results = self._scrape_news_page(link_url, brand)
                    results.extend(article_results)

            except Exception as e:
                logger.warning(f"Error scraping {url}: {e}")
                continue

        logger.info(f"Direct source scraping found {len(results)} total results")
        return results

    def _find_article_links(self, soup: BeautifulSoup, brand: str, base_url: str = "") -> List[tuple]:
        """Find article links from a search results page."""
        links = []
        brand_lower = brand.lower()
        seen_urls = set()

        # Get base domain for relative URLs
        from urllib.parse import urlparse, urljoin
        parsed_base = urlparse(base_url)
        base_domain = f"{parsed_base.scheme}://{parsed_base.netloc}" if base_url else ""

        # Common article link patterns
        for a in soup.find_all("a", href=True):
            href = a.get("href", "")
            text = a.get_text(strip=True)
            text_lower = text.lower()

            # Skip non-article links
            if not href or href.startswith("#") or "javascript:" in href:
                continue
            if len(text) < 10:  # Skip very short link text
                continue

            # Make absolute URL
            if href.startswith("/"):
                if base_domain:
                    href = urljoin(base_domain, href)
                else:
                    continue
            elif not href.startswith("http"):
                continue

            # Skip duplicates
            if href in seen_urls:
                continue
            seen_urls.add(href)

            # Look for links that mention the brand or franchise keywords
            keywords = ["franchise", "opening", "expansion", "new location", "development", "agreement", "deal"]
            if brand_lower in text_lower or brand_lower in href.lower() or any(kw in text_lower for kw in keywords):
                links.append((href, text))
                logger.debug(f"  Found article link: {text[:50]}...")

        return links[:15]  # Limit results

    def scrape_with_fallback(
        self,
        brands: List[str] = None,
        max_queries: int = 30,
        use_google: bool = True,
    ) -> List[ScraperResult]:
        """
        Scrape with fallback to direct sources if Google is blocked.

        Args:
            brands: Target QSR brands
            max_queries: Maximum queries for Google search
            use_google: Whether to try Google first

        Returns:
            List of ScraperResult objects
        """
        results = []
        brands = brands or TARGET_QSR_BRANDS

        # Try Google search first
        if use_google:
            google_results = self.scrape(brands=brands, max_queries=max_queries)
            results.extend(google_results)

        # If Google returned nothing, use direct sources
        if len(results) == 0:
            logger.info("Google search returned no results, trying direct sources...")
            for brand in brands[:5]:  # Limit brands for direct scraping
                direct_results = self.scrape_direct_sources(brand)
                results.extend(direct_results)

        return results


# =============================================================================
# CLI Testing
# =============================================================================
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="News Signal Scraper")
    parser.add_argument("--brand", default=None, help="Target brand")
    parser.add_argument("--max-queries", type=int, default=5, help="Max queries to run")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )

    scraper = NewsSignalScraper()

    brands = [args.brand] if args.brand else None

    print(f"\nSearching for news/PR signals...")
    print("-" * 50)

    results = scraper.scrape(
        brands=brands,
        max_queries=args.max_queries,
    )

    print(f"\nFound {len(results)} leads:")
    for r in results:
        print(f"\n  Brand: {r.qsr_brand}")
        print(f"  Company: {r.company_name}")
        print(f"  LLC: {r.llc_name}")
        print(f"  Market: {r.location_address}")
        print(f"  Details: {r.additional_data}")
        print(f"  Source: {r.source_url[:60]}...")
        print(f"  Confidence: {r.confidence_score:.1%}")
