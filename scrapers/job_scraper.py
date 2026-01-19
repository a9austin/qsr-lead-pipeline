"""
Job Signal Scraper for QSR Lead Generation.

Searches job boards and aggregators for hiring signals that indicate
new store openings, such as:
- "New Store Opening" positions
- "Grand Opening" team member roles
- "Opening Soon" restaurant jobs

Sources:
- Google search results pointing to job boards
- Indeed job listings
- LinkedIn job posts
- Company career pages
"""
import logging
import re
from typing import List, Optional, Dict, Any
from urllib.parse import urlparse, urljoin, quote_plus

from bs4 import BeautifulSoup

import sys
sys.path.insert(0, str(__file__).rsplit("/", 2)[0])
from config import SEARCH_QUERIES, TARGET_CITIES, TARGET_QSR_BRANDS
from .base_scraper import BaseScraper, ScraperResult

logger = logging.getLogger(__name__)


class JobSignalScraper(BaseScraper):
    """
    Scraper for job posting signals indicating new QSR store openings.

    Looks for job posts mentioning:
    - New store opening
    - Grand opening
    - Now hiring / opening soon
    - Pre-opening team
    """

    SIGNAL_TYPE = "job"

    # Keywords that indicate a new store opening
    NEW_STORE_KEYWORDS = [
        "new store opening",
        "grand opening",
        "opening soon",
        "pre-opening",
        "new location",
        "now hiring",
        "coming soon",
        "new restaurant",
        "brand new",
    ]

    # Job title patterns for relevant positions
    JOB_TITLE_PATTERNS = [
        r"(?:general|assistant|shift)\s*manager",
        r"team\s*(?:member|lead|leader)",
        r"crew\s*(?:member|leader)",
        r"(?:opening|launch)\s*team",
        r"store\s*manager",
        r"restaurant\s*manager",
    ]

    def get_search_queries(
        self,
        cities: List[str] = None,
        brands: List[str] = None,
    ) -> List[str]:
        """
        Generate job search queries for new store openings.

        Args:
            cities: List of target cities (defaults to config)
            brands: List of target brands (defaults to config)

        Returns:
            List of search query strings
        """
        cities = cities or TARGET_CITIES
        brands = brands or TARGET_QSR_BRANDS
        queries = []

        # City-based queries
        for city in cities:
            for query_template in SEARCH_QUERIES["job_signals"]:
                if "{city}" in query_template:
                    query = query_template.format(city=city, brand="")
                    query = query.replace('""', "").strip()
                    queries.append(query)

        # Brand-based queries
        for brand in brands[:10]:  # Limit to top 10 brands
            for query_template in SEARCH_QUERIES["job_signals"]:
                if "{brand}" in query_template:
                    for city in cities[:5]:  # Top 5 cities per brand
                        query = query_template.format(city=city, brand=brand)
                        queries.append(query)

        return list(set(queries))  # Remove duplicates

    def scrape(
        self,
        cities: List[str] = None,
        brands: List[str] = None,
        max_queries: int = 20,
    ) -> List[ScraperResult]:
        """
        Scrape job boards for new store opening signals.

        Args:
            cities: Target cities to search
            brands: Target QSR brands
            max_queries: Maximum number of search queries to run

        Returns:
            List of ScraperResult objects
        """
        results = []
        queries = self.get_search_queries(cities, brands)[:max_queries]

        logger.info(f"Running {len(queries)} job signal queries")

        for query in queries:
            try:
                # Search Google for job listings
                for url in self.google_search(query, num_results=10):
                    if self._is_job_board_url(url):
                        page_results = self._scrape_job_page(url, query)
                        results.extend(page_results)

            except Exception as e:
                logger.error(f"Error processing query '{query}': {e}")
                continue

        # Deduplicate by URL
        seen_urls = set()
        unique_results = []
        for r in results:
            if r.source_url not in seen_urls:
                seen_urls.add(r.source_url)
                unique_results.append(r)

        logger.info(f"Found {len(unique_results)} job signal leads")
        return unique_results

    def _is_job_board_url(self, url: str) -> bool:
        """Check if URL is from a job board or relevant source."""
        job_domains = [
            "indeed.com",
            "linkedin.com/jobs",
            "glassdoor.com",
            "ziprecruiter.com",
            "monster.com",
            "careerbuilder.com",
            "simplyhired.com",
            "snagajob.com",
            "poachedjobs.com",
            "careers",  # Company career pages
            "jobs",
        ]
        url_lower = url.lower()
        return any(domain in url_lower for domain in job_domains)

    def _scrape_job_page(self, url: str, query: str) -> List[ScraperResult]:
        """
        Scrape a job listing page for lead information.

        Args:
            url: Job page URL
            query: Original search query (for context)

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

            # Check if page contains new store opening keywords
            if not self._has_new_store_signals(text):
                return results

            # Extract data
            result = ScraperResult(
                source_url=url,
                signal_type=self.SIGNAL_TYPE,
                raw_text=text[:5000],  # Limit raw text
            )

            # Try to identify the brand
            result.qsr_brand = self._extract_brand(soup, text) or "N/A"

            # Extract location
            result.location_address = self._extract_location(soup, text) or "N/A"

            # Extract opening date if mentioned
            result.projected_open_date = self.extract_opening_date(text) or "N/A"

            # Extract company name
            result.company_name = self._extract_company(soup) or "N/A"

            # Calculate confidence
            result.confidence_score = self.calculate_confidence(result)

            # Only include results with minimum data
            if result.qsr_brand != "N/A" or result.location_address != "N/A":
                results.append(result)
                logger.info(f"Found job lead: {result.qsr_brand} at {result.location_address}")

        except Exception as e:
            logger.warning(f"Error scraping job page {url}: {e}")

        return results

    def _has_new_store_signals(self, text: str) -> bool:
        """Check if text contains new store opening signals."""
        text_lower = text.lower()
        return any(keyword in text_lower for keyword in self.NEW_STORE_KEYWORDS)

    def _extract_brand(self, soup: BeautifulSoup, text: str) -> Optional[str]:
        """Extract QSR brand from job posting."""
        # First try to identify from known brands
        brand = self.identify_qsr_brand(text)
        if brand:
            return brand

        # Try to extract from page title
        title = soup.find("title")
        if title:
            brand = self.identify_qsr_brand(title.get_text())
            if brand:
                return brand

        # Try meta tags
        for meta in soup.find_all("meta", {"property": ["og:title", "og:site_name"]}):
            content = meta.get("content", "")
            brand = self.identify_qsr_brand(content)
            if brand:
                return brand

        return None

    def _extract_location(self, soup: BeautifulSoup, text: str) -> Optional[str]:
        """Extract location from job posting."""
        # Try standard address extraction
        addresses = self.extract_addresses(text)
        if addresses:
            return addresses[0]

        # Look for location-specific elements (Indeed, LinkedIn patterns)
        location_selectors = [
            {"class": re.compile(r"location", re.I)},
            {"class": re.compile(r"job-location", re.I)},
            {"data-testid": "job-location"},
            {"itemprop": "jobLocation"},
            {"class": "companyLocation"},
        ]

        for selector in location_selectors:
            elem = soup.find(attrs=selector)
            if elem:
                location_text = elem.get_text(strip=True)
                if location_text:
                    return location_text

        # Try to find city/state pattern
        city_state_pattern = r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?),?\s+([A-Z]{2})"
        match = re.search(city_state_pattern, text)
        if match:
            return f"{match.group(1)}, {match.group(2)}"

        return None

    def _extract_company(self, soup: BeautifulSoup) -> Optional[str]:
        """Extract company name from job posting."""
        # Company name selectors
        company_selectors = [
            {"class": re.compile(r"company", re.I)},
            {"data-testid": "company-name"},
            {"itemprop": "hiringOrganization"},
            {"class": "companyName"},
        ]

        for selector in company_selectors:
            elem = soup.find(attrs=selector)
            if elem:
                company = elem.get_text(strip=True)
                if company and len(company) < 100:
                    return company

        return None

    def scrape_indeed(self, query: str, location: str = "") -> List[ScraperResult]:
        """
        Direct Indeed search (alternative method).

        Args:
            query: Job search query
            location: Location filter

        Returns:
            List of ScraperResult objects
        """
        results = []

        # Build Indeed URL
        base_url = "https://www.indeed.com/jobs"
        params = f"?q={quote_plus(query)}"
        if location:
            params += f"&l={quote_plus(location)}"

        url = base_url + params

        try:
            html = self.fetch_page(url)
            if not html:
                return results

            soup = self.parse_html(html)

            # Find job cards
            job_cards = soup.find_all("div", class_=re.compile(r"job_seen_beacon|jobsearch-SerpJobCard"))

            for card in job_cards[:10]:  # Limit to first 10
                result = self._parse_indeed_card(card, url)
                if result:
                    results.append(result)

        except Exception as e:
            logger.error(f"Error scraping Indeed: {e}")

        return results

    def _parse_indeed_card(self, card, source_url: str) -> Optional[ScraperResult]:
        """Parse an Indeed job card element."""
        try:
            text = card.get_text(separator=" ", strip=True)

            # Check for new store signals
            if not self._has_new_store_signals(text):
                return None

            result = ScraperResult(
                source_url=source_url,
                signal_type=self.SIGNAL_TYPE,
                raw_text=text,
            )

            # Extract job link for more details
            job_link = card.find("a", href=True)
            if job_link:
                result.source_url = urljoin("https://www.indeed.com", job_link["href"])

            # Extract company
            company_elem = card.find(attrs={"data-testid": "company-name"})
            if company_elem:
                result.company_name = company_elem.get_text(strip=True)

            # Extract location
            location_elem = card.find(attrs={"data-testid": "text-location"})
            if location_elem:
                result.location_address = location_elem.get_text(strip=True)

            # Identify brand
            result.qsr_brand = self.identify_qsr_brand(
                f"{result.company_name} {text}"
            ) or "N/A"

            result.confidence_score = self.calculate_confidence(result)

            return result if result.qsr_brand != "N/A" else None

        except Exception as e:
            logger.warning(f"Error parsing Indeed card: {e}")
            return None


# =============================================================================
# CLI Testing
# =============================================================================
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Job Signal Scraper")
    parser.add_argument("--city", default="Austin, TX", help="Target city")
    parser.add_argument("--brand", default=None, help="Target brand")
    parser.add_argument("--max-queries", type=int, default=5, help="Max queries to run")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )

    scraper = JobSignalScraper()

    cities = [args.city] if args.city else None
    brands = [args.brand] if args.brand else None

    print(f"\nSearching for job signals in {args.city}...")
    print("-" * 50)

    results = scraper.scrape(
        cities=cities,
        brands=brands,
        max_queries=args.max_queries,
    )

    print(f"\nFound {len(results)} leads:")
    for r in results:
        print(f"\n  Brand: {r.qsr_brand}")
        print(f"  Location: {r.location_address}")
        print(f"  Company: {r.company_name}")
        print(f"  Open Date: {r.projected_open_date}")
        print(f"  Source: {r.source_url[:60]}...")
        print(f"  Confidence: {r.confidence_score:.1%}")
