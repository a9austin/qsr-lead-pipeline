"""
Permit & Public Record Signal Scraper for QSR Lead Generation.

Searches for construction and planning signals:
- Building permits for new restaurants
- Planning commission agendas/minutes
- Site plan approvals
- Zoning variance requests
- Commercial construction permits

Sources:
- City/county planning commission websites
- Building department permit databases
- Public meeting agendas and minutes
"""
import logging
import re
from typing import List, Optional, Dict, Any
from urllib.parse import urlparse, quote_plus

from bs4 import BeautifulSoup

import sys
sys.path.insert(0, str(__file__).rsplit("/", 2)[0])
from config import SEARCH_QUERIES, TARGET_CITIES, TARGET_QSR_BRANDS
from .base_scraper import BaseScraper, ScraperResult

logger = logging.getLogger(__name__)


class PermitSignalScraper(BaseScraper):
    """
    Scraper for permit and public record signals indicating new QSR construction.

    Looks for:
    - Building permits for restaurants
    - Planning commission approvals
    - Site plan applications
    - Drive-thru permits
    - Zoning changes for food service
    """

    SIGNAL_TYPE = "permit"

    # Keywords indicating construction/permit activity
    PERMIT_KEYWORDS = [
        "building permit",
        "site plan",
        "planning commission",
        "zoning",
        "variance",
        "commercial permit",
        "construction permit",
        "drive-thru",
        "drive through",
        "restaurant construction",
        "new build",
        "tenant improvement",
        "change of use",
    ]

    # Document types to look for
    DOCUMENT_TYPES = [
        "agenda",
        "minutes",
        "permit application",
        "site plan",
        "staff report",
        "approval",
    ]

    # Property use keywords
    USE_KEYWORDS = [
        "restaurant",
        "fast food",
        "quick service",
        "food service",
        "drive-thru",
        "eating establishment",
    ]

    def get_search_queries(
        self,
        cities: List[str] = None,
        brands: List[str] = None,
    ) -> List[str]:
        """
        Generate permit/public record search queries.

        Args:
            cities: List of target cities
            brands: List of target brands

        Returns:
            List of search query strings
        """
        cities = cities or TARGET_CITIES
        queries = []

        # City-based permit queries
        for city in cities:
            for query_template in SEARCH_QUERIES["permit_signals"]:
                query = query_template.format(city=city)
                queries.append(query)

            # Add specific permit queries
            queries.extend([
                f'"{city}" building permit restaurant 2025',
                f'"{city}" planning commission restaurant approval',
                f'"{city}" site plan "drive-thru" OR "drive through"',
                f'"{city}" commercial construction restaurant',
            ])

        # Brand-specific permit queries
        for brand in (brands or TARGET_QSR_BRANDS)[:5]:
            for city in cities[:3]:
                queries.append(f'"{brand}" permit "{city}"')
                queries.append(f'"{brand}" site plan "{city}"')

        return list(set(queries))

    def scrape(
        self,
        cities: List[str] = None,
        brands: List[str] = None,
        max_queries: int = 25,
    ) -> List[ScraperResult]:
        """
        Scrape public records for permit signals.

        Args:
            cities: Target cities to search
            brands: Target QSR brands
            max_queries: Maximum number of queries to run

        Returns:
            List of ScraperResult objects
        """
        results = []
        queries = self.get_search_queries(cities, brands)[:max_queries]

        logger.info(f"Running {len(queries)} permit signal queries")

        for query in queries:
            try:
                # Search for permit documents
                for url in self.google_search(query, num_results=10):
                    if self._is_permit_url(url):
                        page_results = self._scrape_permit_page(url, query)
                        results.extend(page_results)

            except Exception as e:
                logger.error(f"Error processing query '{query}': {e}")
                continue

        # Deduplicate
        seen_keys = set()
        unique_results = []
        for r in results:
            key = f"{r.location_address}|{r.qsr_brand}"
            if key not in seen_keys:
                seen_keys.add(key)
                unique_results.append(r)

        logger.info(f"Found {len(unique_results)} permit signal leads")
        return unique_results

    def _is_permit_url(self, url: str) -> bool:
        """Check if URL is likely a permit/public record source."""
        url_lower = url.lower()

        # Government domains
        gov_indicators = [".gov", ".us", "city", "county", "planning", "permits"]
        if any(ind in url_lower for ind in gov_indicators):
            return True

        # Document types
        doc_indicators = ["agenda", "minutes", "permit", "application", "pdf"]
        if any(ind in url_lower for ind in doc_indicators):
            return True

        return False

    def _scrape_permit_page(self, url: str, query: str) -> List[ScraperResult]:
        """
        Scrape a permit/public record page for lead information.

        Args:
            url: Page URL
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

            # Check for restaurant/permit keywords
            if not self._has_permit_signals(text):
                return results

            # Look for individual permit entries or agenda items
            entries = self._find_permit_entries(soup, text)

            for entry in entries:
                result = self._parse_permit_entry(entry, url)
                if result:
                    results.append(result)

            # If no structured entries found, try to parse entire page
            if not entries:
                result = self._parse_permit_page(soup, text, url)
                if result:
                    results.append(result)

        except Exception as e:
            logger.warning(f"Error scraping permit page {url}: {e}")

        return results

    def _has_permit_signals(self, text: str) -> bool:
        """Check if text contains permit-related signals."""
        text_lower = text.lower()

        # Must have permit keyword
        has_permit = any(kw in text_lower for kw in self.PERMIT_KEYWORDS)

        # Should also mention restaurant/food
        has_use = any(kw in text_lower for kw in self.USE_KEYWORDS)

        return has_permit and has_use

    def _find_permit_entries(self, soup: BeautifulSoup, text: str) -> List[Dict[str, Any]]:
        """Find individual permit entries or agenda items."""
        entries = []

        # Look for table rows (common in permit listings)
        tables = soup.find_all("table")
        for table in tables:
            rows = table.find_all("tr")
            for row in rows:
                row_text = row.get_text(separator=" ", strip=True)
                if self._is_restaurant_entry(row_text):
                    entries.append({
                        "element": row,
                        "text": row_text,
                    })

        # Look for list items (common in agendas)
        lists = soup.find_all(["ul", "ol"])
        for lst in lists:
            items = lst.find_all("li")
            for item in items:
                item_text = item.get_text(separator=" ", strip=True)
                if self._is_restaurant_entry(item_text):
                    entries.append({
                        "element": item,
                        "text": item_text,
                    })

        # Look for div/section entries
        for div in soup.find_all(["div", "section", "article"]):
            div_text = div.get_text(separator=" ", strip=True)
            if 50 < len(div_text) < 2000 and self._is_restaurant_entry(div_text):
                # Avoid duplicates from parent elements
                if not any(div_text in e["text"] or e["text"] in div_text for e in entries):
                    entries.append({
                        "element": div,
                        "text": div_text,
                    })

        return entries[:20]  # Limit entries

    def _is_restaurant_entry(self, text: str) -> bool:
        """Check if text entry is about a restaurant."""
        text_lower = text.lower()
        return any(kw in text_lower for kw in self.USE_KEYWORDS)

    def _parse_permit_entry(self, entry: Dict[str, Any], source_url: str) -> Optional[ScraperResult]:
        """Parse a single permit entry."""
        text = entry["text"]

        result = ScraperResult(
            source_url=source_url,
            signal_type=self.SIGNAL_TYPE,
            raw_text=text[:2000],
        )

        # Extract address
        result.location_address = self._extract_permit_address(text) or "N/A"

        # Extract brand
        result.qsr_brand = self.identify_qsr_brand(text) or "N/A"

        # Extract LLC/applicant
        result.llc_name = self._extract_applicant(text) or "N/A"

        # Try to find permit number
        permit_num = self._extract_permit_number(text)
        if permit_num:
            result.additional_data["permit_number"] = permit_num

        # Extract project description
        description = self._extract_description(text)
        if description:
            result.additional_data["description"] = description

        # Calculate confidence
        result.confidence_score = self.calculate_confidence(result)

        # Only return if we have meaningful data
        if result.location_address != "N/A" or result.qsr_brand != "N/A":
            return result

        return None

    def _parse_permit_page(self, soup: BeautifulSoup, text: str, url: str) -> Optional[ScraperResult]:
        """Parse entire permit page when no structured entries found."""
        result = ScraperResult(
            source_url=url,
            signal_type=self.SIGNAL_TYPE,
            raw_text=text[:3000],
        )

        # Extract address
        result.location_address = self._extract_permit_address(text) or "N/A"

        # Extract brand
        result.qsr_brand = self.identify_qsr_brand(text) or "N/A"

        # Extract LLC
        result.llc_name = self.extract_llc(text) or "N/A"

        result.confidence_score = self.calculate_confidence(result)

        if result.location_address != "N/A" or result.qsr_brand != "N/A":
            return result

        return None

    def _extract_permit_address(self, text: str) -> Optional[str]:
        """Extract address from permit text."""
        # Standard address extraction
        addresses = self.extract_addresses(text)
        if addresses:
            return addresses[0]

        # Try parcel/lot patterns common in permits
        parcel_patterns = [
            r"(?:parcel|lot|property)\s+(?:at\s+)?(\d+\s+[\w\s]+(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr))",
            r"(?:located at|site address|property address)[:\s]+([^\n,]+(?:,\s*[A-Z]{2}\s*\d{5})?)",
        ]

        for pattern in parcel_patterns:
            match = re.search(pattern, text, re.I)
            if match:
                return match.group(1).strip()

        return None

    def _extract_applicant(self, text: str) -> Optional[str]:
        """Extract applicant/owner from permit text."""
        patterns = [
            r"(?:applicant|owner|developer)[:\s]+([A-Z][\w\s&'-]+(?:LLC|Inc\.|Corp\.)?)",
            r"(?:submitted by|application by)[:\s]+([A-Z][\w\s&'-]+)",
            r"([A-Z][\w\s&'-]+(?:LLC|L\.L\.C\.|Inc\.))",
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.I)
            if match:
                applicant = match.group(1).strip()
                if len(applicant) > 3 and len(applicant) < 100:
                    return applicant

        return None

    def _extract_permit_number(self, text: str) -> Optional[str]:
        """Extract permit/case number from text."""
        patterns = [
            r"(?:permit|case|application)\s*(?:#|no\.?|number)[:\s]*([A-Z0-9-]+)",
            r"(?:SUP|CUP|ZC|SP|BP)[-\s]?\d{2,4}[-\s]?\d+",
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.I)
            if match:
                return match.group(0) if match.lastindex == 0 else match.group(1)

        return None

    def _extract_description(self, text: str) -> Optional[str]:
        """Extract project description from permit text."""
        patterns = [
            r"(?:project description|proposal|request)[:\s]+([^.]+\.)",
            r"(?:for|to)\s+(?:construct|build|develop|establish)\s+([^.]+\.)",
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.I)
            if match:
                desc = match.group(1).strip()
                if len(desc) > 20:
                    return desc[:200]

        return None


# =============================================================================
# CLI Testing
# =============================================================================
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Permit Signal Scraper")
    parser.add_argument("--city", default="Austin, TX", help="Target city")
    parser.add_argument("--brand", default=None, help="Target brand")
    parser.add_argument("--max-queries", type=int, default=5, help="Max queries to run")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )

    scraper = PermitSignalScraper()

    cities = [args.city] if args.city else None
    brands = [args.brand] if args.brand else None

    print(f"\nSearching for permit signals in {args.city}...")
    print("-" * 50)

    results = scraper.scrape(
        cities=cities,
        brands=brands,
        max_queries=args.max_queries,
    )

    print(f"\nFound {len(results)} leads:")
    for r in results:
        print(f"\n  Brand: {r.qsr_brand}")
        print(f"  Address: {r.location_address}")
        print(f"  Applicant: {r.llc_name}")
        print(f"  Details: {r.additional_data}")
        print(f"  Source: {r.source_url[:60]}...")
        print(f"  Confidence: {r.confidence_score:.1%}")
