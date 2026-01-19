#!/usr/bin/env python3
"""
QSR Lead Generation Pipeline - Main Orchestrator

This is the main entry point for the lead generation pipeline.
It coordinates all scrapers, enrichment, and Google Sheets output.

Usage:
    python main.py --cities "Austin, TX" "Dallas, TX" --brands "Taco Bell" "Chick-fil-A"
    python main.py --full-run  # Run all scrapers for all configured cities/brands
    python main.py --job-only  # Run only job signal scraper
    python main.py --dry-run   # Run without writing to Google Sheets
"""
import argparse
import logging
import sys
from datetime import datetime
from typing import List, Optional, Dict, Any
from dataclasses import dataclass, field

# Local imports
from config import (
    TARGET_CITIES,
    TARGET_QSR_BRANDS,
    GOOGLE_SHEETS_CONFIG,
)
from google_sheets import GoogleSheetsClient, Lead, setup_google_sheets, SETUP_INSTRUCTIONS
from scrapers import JobSignalScraper, NewsSignalScraper, PermitSignalScraper, ScraperResult
from enrichment import DataEnricher

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(f"pipeline_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"),
    ],
)
logger = logging.getLogger(__name__)


@dataclass
class PipelineConfig:
    """Configuration for a pipeline run."""
    cities: List[str] = field(default_factory=lambda: TARGET_CITIES)
    brands: List[str] = field(default_factory=lambda: TARGET_QSR_BRANDS)
    run_job_scraper: bool = True
    run_news_scraper: bool = True
    run_permit_scraper: bool = True
    enrich_data: bool = True
    aggressive_enrichment: bool = False
    dry_run: bool = False
    max_queries_per_scraper: int = 20


@dataclass
class PipelineStats:
    """Statistics from a pipeline run."""
    start_time: datetime = field(default_factory=datetime.now)
    end_time: Optional[datetime] = None
    job_leads_found: int = 0
    news_leads_found: int = 0
    permit_leads_found: int = 0
    total_leads_found: int = 0
    leads_enriched: int = 0
    leads_written: int = 0
    duplicates_skipped: int = 0
    errors: List[str] = field(default_factory=list)

    def finalize(self):
        """Mark the run as complete."""
        self.end_time = datetime.now()
        self.total_leads_found = (
            self.job_leads_found +
            self.news_leads_found +
            self.permit_leads_found
        )

    def duration_seconds(self) -> float:
        """Get run duration in seconds."""
        if self.end_time:
            return (self.end_time - self.start_time).total_seconds()
        return 0

    def summary(self) -> str:
        """Generate a summary string."""
        return f"""
================================================================================
PIPELINE RUN SUMMARY
================================================================================
Start Time: {self.start_time.strftime('%Y-%m-%d %H:%M:%S')}
End Time:   {self.end_time.strftime('%Y-%m-%d %H:%M:%S') if self.end_time else 'In Progress'}
Duration:   {self.duration_seconds():.1f} seconds

Leads Found:
  - Job Signals:    {self.job_leads_found}
  - News Signals:   {self.news_leads_found}
  - Permit Signals: {self.permit_leads_found}
  - TOTAL:          {self.total_leads_found}

Processing:
  - Leads Enriched: {self.leads_enriched}
  - Leads Written:  {self.leads_written}
  - Duplicates:     {self.duplicates_skipped}

Errors: {len(self.errors)}
{chr(10).join(f'  - {e}' for e in self.errors[:5]) if self.errors else '  None'}
================================================================================
"""


class QSRLeadPipeline:
    """
    Main pipeline orchestrator for QSR lead generation.

    Coordinates:
    1. Running multiple scrapers (job, news, permit)
    2. Deduplicating results
    3. Enriching lead data
    4. Writing to Google Sheets
    """

    def __init__(self, config: PipelineConfig = None):
        """
        Initialize the pipeline.

        Args:
            config: Pipeline configuration (uses defaults if None)
        """
        self.config = config or PipelineConfig()
        self.stats = PipelineStats()

        # Initialize components
        self.sheets_client: Optional[GoogleSheetsClient] = None
        self.job_scraper = JobSignalScraper()
        self.news_scraper = NewsSignalScraper()
        self.permit_scraper = PermitSignalScraper()
        self.enricher = DataEnricher()

        # Lead storage
        self._raw_results: List[ScraperResult] = []
        self._leads: List[Lead] = []

    def setup(self) -> bool:
        """
        Set up the pipeline (connect to Google Sheets, etc.).

        Returns:
            True if setup successful, False otherwise
        """
        logger.info("Setting up QSR Lead Pipeline...")

        if not self.config.dry_run:
            self.sheets_client = setup_google_sheets()
            if not self.sheets_client:
                logger.error("Failed to connect to Google Sheets")
                print(SETUP_INSTRUCTIONS)
                return False
            logger.info(f"Connected to Google Sheets: {self.sheets_client.get_spreadsheet_url()}")

        return True

    def run(self) -> PipelineStats:
        """
        Execute the full pipeline.

        Returns:
            PipelineStats with run statistics
        """
        logger.info("Starting pipeline run...")
        logger.info(f"  Cities: {self.config.cities}")
        if len(self.config.brands) <= 5:
            logger.info(f"  Brands: {', '.join(self.config.brands)}")
        else:
            logger.info(f"  Brands: {len(self.config.brands)} brands")
        logger.info(f"  Dry run: {self.config.dry_run}")

        # Step 1: Run scrapers
        self._run_scrapers()

        # Step 2: Convert results to leads
        self._convert_to_leads()

        # Step 3: Deduplicate
        self._deduplicate_leads()

        # Step 4: Enrich leads
        if self.config.enrich_data:
            self._enrich_leads()

        # Step 5: Write to Google Sheets
        if not self.config.dry_run:
            self._write_to_sheets()

        # Finalize stats
        self.stats.finalize()
        logger.info(self.stats.summary())

        return self.stats

    def _run_scrapers(self):
        """Run all enabled scrapers."""
        # Job Signal Scraper
        if self.config.run_job_scraper:
            logger.info("Running Job Signal Scraper...")
            try:
                results = self.job_scraper.scrape(
                    cities=self.config.cities,
                    brands=self.config.brands,
                    max_queries=self.config.max_queries_per_scraper,
                )
                self._raw_results.extend(results)
                self.stats.job_leads_found = len(results)
                logger.info(f"  Found {len(results)} job leads")
            except Exception as e:
                error_msg = f"Job scraper error: {e}"
                logger.error(error_msg)
                self.stats.errors.append(error_msg)

        # News Signal Scraper
        if self.config.run_news_scraper:
            logger.info("Running News Signal Scraper...")
            try:
                # Use fallback method that tries Google first, then direct sources
                results = self.news_scraper.scrape_with_fallback(
                    brands=self.config.brands,
                    max_queries=self.config.max_queries_per_scraper,
                    use_google=True,
                )
                self._raw_results.extend(results)
                self.stats.news_leads_found = len(results)
                logger.info(f"  Found {len(results)} news leads")
            except Exception as e:
                error_msg = f"News scraper error: {e}"
                logger.error(error_msg)
                self.stats.errors.append(error_msg)

        # Permit Signal Scraper
        if self.config.run_permit_scraper:
            logger.info("Running Permit Signal Scraper...")
            try:
                results = self.permit_scraper.scrape(
                    cities=self.config.cities,
                    brands=self.config.brands,
                    max_queries=self.config.max_queries_per_scraper,
                )
                self._raw_results.extend(results)
                self.stats.permit_leads_found = len(results)
                logger.info(f"  Found {len(results)} permit leads")
            except Exception as e:
                error_msg = f"Permit scraper error: {e}"
                logger.error(error_msg)
                self.stats.errors.append(error_msg)

    def _convert_to_leads(self):
        """Convert ScraperResults to Lead objects."""
        logger.info(f"Converting {len(self._raw_results)} results to leads...")

        for result in self._raw_results:
            lead = Lead(
                owner_name=getattr(result, "company_name", "N/A") or "N/A",
                location_address=result.location_address or "N/A",
                business_llc=getattr(result, "llc_name", "N/A") or "N/A",
                qsr_brand=result.qsr_brand or "N/A",
                projected_open_date=result.projected_open_date or "N/A",
                source_urls=result.source_url or "N/A",
            )
            lead._signal_type = result.signal_type
            self._leads.append(lead)

    def _deduplicate_leads(self):
        """Deduplicate leads based on address + brand."""
        logger.info("Deduplicating leads...")

        seen_keys: Dict[str, Lead] = {}
        unique_leads = []

        for lead in self._leads:
            key = lead.get_dedup_key()

            if key in seen_keys:
                # Merge with existing lead
                existing = seen_keys[key]
                merged = existing.merge_with(lead)
                seen_keys[key] = merged
            else:
                seen_keys[key] = lead
                unique_leads.append(lead)

        original_count = len(self._leads)
        self._leads = list(seen_keys.values())
        duplicates = original_count - len(self._leads)

        logger.info(f"  Deduplicated: {original_count} -> {len(self._leads)} ({duplicates} duplicates)")

    def _enrich_leads(self):
        """Enrich leads with additional data."""
        logger.info(f"Enriching {len(self._leads)} leads...")

        enriched_count = 0
        for i, lead in enumerate(self._leads):
            logger.info(f"  Enriching {i+1}/{len(self._leads)}: {lead.qsr_brand}")
            try:
                self._leads[i] = self.enricher.enrich_lead(
                    lead,
                    aggressive=self.config.aggressive_enrichment,
                )
                enriched_count += 1
            except Exception as e:
                error_msg = f"Enrichment error for {lead.qsr_brand}: {e}"
                logger.warning(error_msg)
                self.stats.errors.append(error_msg)

        self.stats.leads_enriched = enriched_count

    def _write_to_sheets(self):
        """Write leads to Google Sheets."""
        if not self.sheets_client:
            logger.error("Google Sheets client not initialized")
            return

        logger.info(f"Writing {len(self._leads)} leads to Google Sheets...")

        written = 0
        skipped = 0

        for lead in self._leads:
            if self.sheets_client.append_lead(lead, skip_duplicates=True):
                written += 1
            else:
                skipped += 1

        self.stats.leads_written = written
        self.stats.duplicates_skipped = skipped

        logger.info(f"  Written: {written}, Skipped (duplicates): {skipped}")

    def get_leads(self) -> List[Lead]:
        """Get all collected leads."""
        return self._leads


def main():
    """Main entry point for CLI usage."""
    parser = argparse.ArgumentParser(
        description="QSR Lead Generation Pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py --brand "Taco Bell" --cities "Austin, TX" "Dallas, TX"
  python main.py --brand "Chick-fil-A" --full-run
  python main.py --brands "Taco Bell" "Wendy's" --max-queries 10
  python main.py --list-brands
  python main.py --job-only --dry-run
        """,
    )

    # City/Brand selection
    parser.add_argument(
        "--brand",
        type=str,
        default=None,
        help="Target a single QSR brand for new store openings (e.g., 'Taco Bell')",
    )
    parser.add_argument(
        "--brands",
        nargs="+",
        default=None,
        help="Target multiple QSR brands (default: use config)",
    )
    parser.add_argument(
        "--cities",
        nargs="+",
        default=None,
        help="Target cities (default: use config)",
    )
    parser.add_argument(
        "--list-brands",
        action="store_true",
        help="List all available QSR brands and exit",
    )

    # Scraper selection
    parser.add_argument(
        "--full-run",
        action="store_true",
        help="Run all scrapers with all configured cities/brands",
    )
    parser.add_argument(
        "--job-only",
        action="store_true",
        help="Run only job signal scraper",
    )
    parser.add_argument(
        "--news-only",
        action="store_true",
        help="Run only news signal scraper",
    )
    parser.add_argument(
        "--permit-only",
        action="store_true",
        help="Run only permit signal scraper",
    )

    # Processing options
    parser.add_argument(
        "--no-enrich",
        action="store_true",
        help="Skip data enrichment step",
    )
    parser.add_argument(
        "--aggressive-enrich",
        action="store_true",
        help="Use aggressive enrichment (more requests)",
    )
    parser.add_argument(
        "--max-queries",
        type=int,
        default=20,
        help="Maximum queries per scraper (default: 20)",
    )

    # Output options
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run without writing to Google Sheets",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable verbose logging",
    )

    args = parser.parse_args()

    # Handle --list-brands
    if args.list_brands:
        print("\nAvailable QSR Brands:")
        print("-" * 40)
        for i, brand in enumerate(TARGET_QSR_BRANDS, 1):
            print(f"  {i:2}. {brand}")
        print(f"\nTotal: {len(TARGET_QSR_BRANDS)} brands")
        print("\nUsage: python main.py --brand \"Taco Bell\"")
        sys.exit(0)

    # Set logging level
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # Determine target brands
    if args.brand:
        # Single brand specified
        target_brands = [args.brand]
        # Validate the brand exists in our list (case-insensitive match)
        matched_brand = None
        for known_brand in TARGET_QSR_BRANDS:
            if known_brand.lower() == args.brand.lower():
                matched_brand = known_brand
                break
        if matched_brand:
            target_brands = [matched_brand]
            print(f"\nTargeting brand: {matched_brand}")
        else:
            # Use as-is even if not in our list (might be a new brand)
            print(f"\nTargeting brand: {args.brand} (not in standard list)")
            target_brands = [args.brand]
    elif args.brands:
        target_brands = args.brands
        print(f"\nTargeting brands: {', '.join(target_brands)}")
    else:
        target_brands = TARGET_QSR_BRANDS

    # Build configuration
    config = PipelineConfig(
        cities=args.cities or TARGET_CITIES,
        brands=target_brands,
        run_job_scraper=not (args.news_only or args.permit_only),
        run_news_scraper=not (args.job_only or args.permit_only),
        run_permit_scraper=not (args.job_only or args.news_only),
        enrich_data=not args.no_enrich,
        aggressive_enrichment=args.aggressive_enrich,
        dry_run=args.dry_run,
        max_queries_per_scraper=args.max_queries,
    )

    # Handle single-scraper flags
    if args.job_only:
        config.run_news_scraper = False
        config.run_permit_scraper = False
    elif args.news_only:
        config.run_job_scraper = False
        config.run_permit_scraper = False
    elif args.permit_only:
        config.run_job_scraper = False
        config.run_news_scraper = False

    # Create and run pipeline
    pipeline = QSRLeadPipeline(config)

    if not pipeline.setup():
        logger.error("Pipeline setup failed")
        sys.exit(1)

    stats = pipeline.run()

    # Print summary
    print(stats.summary())

    # Return exit code based on results
    if stats.errors:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
