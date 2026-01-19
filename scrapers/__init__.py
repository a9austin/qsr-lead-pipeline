"""
QSR Lead Generation Scrapers Package.

This package contains modular scrapers for different signal types:
- job_scraper: Scrapes job boards for hiring signals
- news_scraper: Scrapes news/PR for franchise announcements
- permit_scraper: Scrapes public records for permits/construction
"""

from .base_scraper import BaseScraper, ScraperResult
from .job_scraper import JobSignalScraper
from .news_scraper import NewsSignalScraper
from .permit_scraper import PermitSignalScraper

__all__ = [
    "BaseScraper",
    "ScraperResult",
    "JobSignalScraper",
    "NewsSignalScraper",
    "PermitSignalScraper",
]
