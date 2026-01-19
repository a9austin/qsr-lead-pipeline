"""
Data Enrichment Layer for QSR Lead Generation Pipeline.

The "Detective" layer that fills in missing data gaps:
- Find LLC/legal entity from address
- Find owner name from LLC
- Find contact info (LinkedIn, email) from owner name

Uses OSINT techniques with public data sources:
- Secretary of State business registries
- Property tax records
- LinkedIn searches
- Public business directories
"""
import logging
import re
import time
import random
from typing import Optional, Dict, List, Any
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup

try:
    from googlesearch import search as google_search
except ImportError:
    google_search = None

from config import (
    SCRAPING_CONFIG,
    USER_AGENTS,
    PATTERNS,
    ENRICHMENT_QUERIES,
)
from google_sheets import Lead

logger = logging.getLogger(__name__)


class DataEnricher:
    """
    Enriches lead data by searching for missing information.

    Attempts to fill gaps in:
    - Business LLC/legal entity
    - Owner/franchisee name
    - Contact information (email, phone, LinkedIn)
    """

    def __init__(self):
        self.session = requests.Session()
        self.min_delay = SCRAPING_CONFIG["min_delay"]
        self.max_delay = SCRAPING_CONFIG["max_delay"]
        self.timeout = SCRAPING_CONFIG["request_timeout"]
        self._last_request_time = 0

    def _rate_limit(self) -> None:
        """Enforce rate limiting."""
        elapsed = time.time() - self._last_request_time
        delay = random.uniform(self.min_delay, self.max_delay)
        if elapsed < delay:
            time.sleep(delay - elapsed)
        self._last_request_time = time.time()

    def _get_headers(self) -> Dict[str, str]:
        """Get request headers with random user agent."""
        return {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
        }

    def _google_search(self, query: str, num_results: int = 5) -> List[str]:
        """Perform a Google search and return URLs."""
        if google_search is None:
            return []

        try:
            self._rate_limit()
            return list(google_search(query, num_results=num_results, lang="en"))
        except Exception as e:
            logger.warning(f"Google search failed for '{query}': {e}")
            return []

    def _fetch_page(self, url: str) -> Optional[str]:
        """Fetch a page with rate limiting."""
        self._rate_limit()
        try:
            response = self.session.get(
                url,
                headers=self._get_headers(),
                timeout=self.timeout,
            )
            response.raise_for_status()
            return response.text
        except Exception as e:
            logger.warning(f"Failed to fetch {url}: {e}")
            return None

    def enrich_lead(self, lead: Lead, aggressive: bool = False) -> Lead:
        """
        Enrich a lead with missing data.

        Args:
            lead: The Lead object to enrich
            aggressive: If True, try harder to find data (more requests)

        Returns:
            Enriched Lead object
        """
        logger.info(f"Enriching lead: {lead.qsr_brand} at {lead.location_address}")

        # Step 1: Find LLC if missing
        if lead.business_llc == "N/A" and lead.location_address != "N/A":
            llc = self.find_llc(lead.location_address, lead.qsr_brand)
            if llc:
                lead.business_llc = llc
                logger.info(f"  Found LLC: {llc}")

        # Step 2: Find owner if LLC found
        if lead.owner_name == "N/A" and lead.business_llc != "N/A":
            owner = self.find_owner(lead.business_llc)
            if owner:
                lead.owner_name = owner
                logger.info(f"  Found owner: {owner}")

        # Step 3: Find contact info if owner found
        if lead.owner_name != "N/A":
            contact_info = self.find_contact_info(
                lead.owner_name,
                lead.location_address,
                aggressive=aggressive,
            )

            if contact_info.get("linkedin") and lead.linkedin_url == "N/A":
                lead.linkedin_url = contact_info["linkedin"]
                logger.info(f"  Found LinkedIn: {contact_info['linkedin']}")

            if contact_info.get("email") and lead.email_address == "N/A":
                lead.email_address = contact_info["email"]
                logger.info(f"  Found email: {contact_info['email']}")

            if contact_info.get("phone") and lead.phone == "N/A":
                lead.phone = contact_info["phone"]
                logger.info(f"  Found phone: {contact_info['phone']}")

        return lead

    def find_llc(self, address: str, brand: str = "") -> Optional[str]:
        """
        Find the LLC/legal entity for a property address.

        Args:
            address: Property address
            brand: QSR brand name (for context)

        Returns:
            LLC name if found, None otherwise
        """
        # Try different search strategies
        queries = [
            f'"{address}" owner property record',
            f'"{address}" LLC',
            f'{brand} "{self._extract_city(address)}" LLC franchisee',
        ]

        for query in queries:
            urls = self._google_search(query, num_results=5)

            for url in urls:
                llc = self._extract_llc_from_url(url)
                if llc:
                    return llc

        return None

    def _extract_llc_from_url(self, url: str) -> Optional[str]:
        """Extract LLC name from a URL."""
        html = self._fetch_page(url)
        if not html:
            return None

        soup = BeautifulSoup(html, "lxml")
        text = soup.get_text(separator=" ", strip=True)

        # Look for LLC pattern
        match = PATTERNS["llc"].search(text)
        if match:
            llc = match.group(1).strip()
            # Validate it looks like an LLC name
            if self._is_valid_llc_name(llc):
                return llc

        return None

    def _is_valid_llc_name(self, name: str) -> bool:
        """Validate LLC name looks legitimate."""
        if len(name) < 5 or len(name) > 100:
            return False

        # Should contain LLC or similar suffix
        suffixes = ["LLC", "L.L.C.", "Inc", "Corp", "LP", "LLP"]
        has_suffix = any(suffix.lower() in name.lower() for suffix in suffixes)

        # Should not be common false positives
        false_positives = ["the llc", "an llc", "your llc", "my llc"]
        is_false_positive = any(fp in name.lower() for fp in false_positives)

        return has_suffix and not is_false_positive

    def find_owner(self, llc_name: str) -> Optional[str]:
        """
        Find the owner/registered agent for an LLC.

        Args:
            llc_name: The LLC/business name

        Returns:
            Owner name if found, None otherwise
        """
        queries = [
            f'"{llc_name}" registered agent',
            f'"{llc_name}" owner principal',
            f'"{llc_name}" secretary of state filing',
        ]

        for query in queries:
            urls = self._google_search(query, num_results=5)

            for url in urls:
                owner = self._extract_owner_from_url(url, llc_name)
                if owner:
                    return owner

        return None

    def _extract_owner_from_url(self, url: str, llc_name: str) -> Optional[str]:
        """Extract owner name from a URL."""
        html = self._fetch_page(url)
        if not html:
            return None

        soup = BeautifulSoup(html, "lxml")
        text = soup.get_text(separator=" ", strip=True)

        # Look for owner/agent patterns
        patterns = [
            r"(?:registered agent|principal|owner|manager|member)[:\s]+([A-Z][a-z]+\s+[A-Z][a-z]+)",
            r"([A-Z][a-z]+\s+[A-Z][a-z]+)\s+(?:is the|serves as)\s+(?:owner|principal|manager)",
            r"(?:organizer|incorporator)[:\s]+([A-Z][a-z]+\s+[A-Z][a-z]+)",
        ]

        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                name = match.group(1).strip()
                if self._is_valid_person_name(name):
                    return name

        return None

    def _is_valid_person_name(self, name: str) -> bool:
        """Validate that string looks like a person's name."""
        parts = name.split()
        if len(parts) < 2:
            return False

        # Each part should be capitalized
        if not all(part[0].isupper() for part in parts):
            return False

        # Should not be common false positives
        false_positives = ["the owner", "registered agent", "not available"]
        if name.lower() in false_positives:
            return False

        # Should not contain business terms
        business_terms = ["llc", "inc", "corp", "company", "associates"]
        if any(term in name.lower() for term in business_terms):
            return False

        return True

    def find_contact_info(
        self,
        owner_name: str,
        location: str = "",
        aggressive: bool = False,
    ) -> Dict[str, Optional[str]]:
        """
        Find contact information for a person.

        Args:
            owner_name: Person's name
            location: Location for context
            aggressive: If True, try more search queries

        Returns:
            Dict with linkedin, email, phone fields
        """
        contact_info = {
            "linkedin": None,
            "email": None,
            "phone": None,
        }

        # Find LinkedIn
        linkedin = self._find_linkedin(owner_name, location)
        if linkedin:
            contact_info["linkedin"] = linkedin

        # If aggressive mode, try to find email/phone
        if aggressive:
            email, phone = self._find_email_phone(owner_name, location)
            if email:
                contact_info["email"] = email
            if phone:
                contact_info["phone"] = phone

        return contact_info

    def _find_linkedin(self, name: str, location: str = "") -> Optional[str]:
        """Find LinkedIn profile URL for a person."""
        query = f'site:linkedin.com/in "{name}"'
        if location:
            city = self._extract_city(location)
            if city:
                query += f" {city}"

        urls = self._google_search(query, num_results=3)

        for url in urls:
            # Validate it's a LinkedIn profile URL
            if "linkedin.com/in/" in url.lower():
                # Clean up URL
                match = re.search(r"https?://(?:www\.)?linkedin\.com/in/[\w-]+", url, re.I)
                if match:
                    return match.group(0)

        return None

    def _find_email_phone(self, name: str, location: str = "") -> tuple:
        """
        Attempt to find email and phone for a person.

        Note: This is best-effort and may not always find results.
        Returns (email, phone) tuple.
        """
        email = None
        phone = None

        queries = [
            f'"{name}" email contact',
            f'"{name}" franchisee contact information',
        ]

        if location:
            city = self._extract_city(location)
            if city:
                queries.append(f'"{name}" "{city}" contact')

        for query in queries[:2]:  # Limit queries
            urls = self._google_search(query, num_results=3)

            for url in urls:
                html = self._fetch_page(url)
                if not html:
                    continue

                text = BeautifulSoup(html, "lxml").get_text()

                # Extract email
                if not email:
                    email_match = PATTERNS["email"].search(text)
                    if email_match:
                        found_email = email_match.group(0)
                        # Basic validation
                        if self._is_valid_email(found_email):
                            email = found_email

                # Extract phone
                if not phone:
                    phone_match = PATTERNS["phone"].search(text)
                    if phone_match:
                        phone = phone_match.group(0)

                if email and phone:
                    break

        return email, phone

    def _is_valid_email(self, email: str) -> bool:
        """Validate email looks legitimate."""
        # Filter out common non-personal emails
        invalid_patterns = [
            "example.com",
            "test.com",
            "noreply",
            "no-reply",
            "donotreply",
            "info@",
            "contact@",
            "support@",
            "sales@",
            "admin@",
        ]
        return not any(pattern in email.lower() for pattern in invalid_patterns)

    def _extract_city(self, address: str) -> Optional[str]:
        """Extract city from address string."""
        # Try to match "City, ST" pattern
        match = re.search(r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?),?\s+[A-Z]{2}", address)
        if match:
            return match.group(1)
        return None

    def enrich_leads(self, leads: List[Lead], aggressive: bool = False) -> List[Lead]:
        """
        Enrich multiple leads.

        Args:
            leads: List of Lead objects
            aggressive: If True, try harder to find data

        Returns:
            List of enriched Lead objects
        """
        enriched = []
        for i, lead in enumerate(leads):
            logger.info(f"Enriching lead {i+1}/{len(leads)}")
            enriched_lead = self.enrich_lead(lead, aggressive=aggressive)
            enriched.append(enriched_lead)
        return enriched


# =============================================================================
# Standalone enrichment functions
# =============================================================================

def enrich_from_scraper_result(result, enricher: DataEnricher = None) -> Lead:
    """
    Convert a ScraperResult to an enriched Lead.

    Args:
        result: ScraperResult object from scrapers
        enricher: DataEnricher instance (creates new if None)

    Returns:
        Enriched Lead object
    """
    from scrapers.base_scraper import ScraperResult

    if enricher is None:
        enricher = DataEnricher()

    # Create initial Lead from ScraperResult
    lead = Lead(
        owner_name=result.company_name if result.company_name != "N/A" else "N/A",
        location_address=result.location_address,
        business_llc=result.llc_name if hasattr(result, "llc_name") else "N/A",
        qsr_brand=result.qsr_brand,
        projected_open_date=result.projected_open_date,
        source_urls=result.source_url,
    )

    # Enrich the lead
    return enricher.enrich_lead(lead)


# =============================================================================
# CLI Testing
# =============================================================================
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Data Enrichment Testing")
    parser.add_argument("--address", help="Address to look up LLC for")
    parser.add_argument("--llc", help="LLC name to find owner for")
    parser.add_argument("--name", help="Person name to find contact info for")
    parser.add_argument("--brand", default="", help="QSR brand for context")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s"
    )

    enricher = DataEnricher()

    if args.address:
        print(f"\nSearching for LLC at: {args.address}")
        llc = enricher.find_llc(args.address, args.brand)
        print(f"  Found LLC: {llc or 'Not found'}")

    if args.llc:
        print(f"\nSearching for owner of: {args.llc}")
        owner = enricher.find_owner(args.llc)
        print(f"  Found owner: {owner or 'Not found'}")

    if args.name:
        print(f"\nSearching for contact info: {args.name}")
        contact = enricher.find_contact_info(args.name, aggressive=True)
        print(f"  LinkedIn: {contact.get('linkedin') or 'Not found'}")
        print(f"  Email: {contact.get('email') or 'Not found'}")
        print(f"  Phone: {contact.get('phone') or 'Not found'}")

    # Example full lead enrichment
    if not any([args.address, args.llc, args.name]):
        print("\nExample: Enriching a sample lead...")
        sample_lead = Lead(
            qsr_brand="Taco Bell",
            location_address="123 Main St, Austin, TX 78701",
        )
        enriched = enricher.enrich_lead(sample_lead, aggressive=True)
        print(f"\n  Brand: {enriched.qsr_brand}")
        print(f"  Address: {enriched.location_address}")
        print(f"  LLC: {enriched.business_llc}")
        print(f"  Owner: {enriched.owner_name}")
        print(f"  LinkedIn: {enriched.linkedin_url}")
        print(f"  Email: {enriched.email_address}")
        print(f"  Phone: {enriched.phone}")
