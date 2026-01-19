"""
Configuration settings for the QSR Lead Generation Pipeline.
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# =============================================================================
# PROJECT PATHS
# =============================================================================
BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
CREDENTIALS_DIR = BASE_DIR / "credentials"

# Create directories if they don't exist
DATA_DIR.mkdir(exist_ok=True)
CREDENTIALS_DIR.mkdir(exist_ok=True)

# =============================================================================
# GOOGLE SHEETS CONFIGURATION
# =============================================================================
GOOGLE_SHEETS_CONFIG = {
    # Path to service account credentials JSON file
    "credentials_file": CREDENTIALS_DIR / "google_service_account.json",
    # The name of your Google Sheet (must be shared with service account email)
    "spreadsheet_name": os.getenv("GOOGLE_SHEET_NAME", "QSR Leads Pipeline"),
    # Worksheet name within the spreadsheet
    "worksheet_name": os.getenv("GOOGLE_WORKSHEET_NAME", "Leads"),
    # Column headers (in exact order as specified)
    "headers": [
        "Name of Franchisee/Owner",
        "Location Address",
        "Business LLC",
        "QSR Brand",
        "Projected Open Date",
        "Source URLs",
        "Email Address",
        "Cell/Phone",
        "LinkedIn Profile URL",
    ],
}

# =============================================================================
# SCRAPING CONFIGURATION
# =============================================================================
SCRAPING_CONFIG = {
    # Rate limiting (seconds between requests)
    "min_delay": 2.0,
    "max_delay": 5.0,
    # Request timeout in seconds
    "request_timeout": 30,
    # Maximum retries per request
    "max_retries": 3,
    # Maximum results per search query
    "max_search_results": 20,
    # Headless browser mode
    "headless": True,
}

# =============================================================================
# TARGET QSR BRANDS
# =============================================================================
TARGET_QSR_BRANDS = [
    "McDonald's",
    "Subway",
    "Starbucks",
    "Chick-fil-A",
    "Taco Bell",
    "Wendy's",
    "Burger King",
    "Dunkin'",
    "Domino's",
    "Panera Bread",
    "Chipotle",
    "Popeyes",
    "Panda Express",
    "Sonic Drive-In",
    "KFC",
    "Arby's",
    "Jack in the Box",
    "Whataburger",
    "Five Guys",
    "Jersey Mike's",
    "Jimmy John's",
    "Wingstop",
    "Raising Cane's",
    "Zaxby's",
    "Culver's",
]

# =============================================================================
# TARGET CITIES / REGIONS
# =============================================================================
TARGET_CITIES = [
    "Austin, TX",
    "Dallas, TX",
    "Houston, TX",
    "Phoenix, AZ",
    "Denver, CO",
    "Atlanta, GA",
    "Nashville, TN",
    "Charlotte, NC",
    "Tampa, FL",
    "Orlando, FL",
]

# =============================================================================
# SEARCH QUERY TEMPLATES
# =============================================================================
SEARCH_QUERIES = {
    # Job signal queries
    "job_signals": [
        '"{city}" "restaurant" "new store opening"',
        '"{city}" "grand opening" "hiring" restaurant',
        '"{brand}" "now hiring" "new location" "{city}"',
        '"{brand}" "opening soon" "hiring"',
    ],
    # News/PR signal queries
    "news_signals": [
        '"{brand}" "signed franchise agreement"',
        '"{brand}" "opening new locations"',
        '"{brand}" "development agreement"',
        '"{brand}" "multi-unit franchise" deal',
        '"franchise expansion" "{brand}" 2025',
        '"{brand}" "new franchisee"',
    ],
    # Permit/Construction signal queries
    "permit_signals": [
        '"{city}" "planning commission agenda" restaurant',
        '"{city}" "commercial permit" "new build" restaurant',
        '"{city}" "building permit" "drive-thru"',
        '"{city}" site plan approval restaurant',
        '"{city}" zoning variance fast food',
    ],
    # Location signals
    "location_signals": [
        '"{brand}" "coming soon" "{city}"',
        '"{brand}" "under construction" "{city}"',
        '"{brand}" "new location" "{city}" 2025',
    ],
}

# =============================================================================
# DATA ENRICHMENT QUERIES
# =============================================================================
ENRICHMENT_QUERIES = {
    "find_llc": [
        '"{address}" owner property',
        '"{address}" tax record',
        '"{brand}" "{city}" LLC owner',
    ],
    "find_owner": [
        '"{llc_name}" registered agent',
        '"{llc_name}" principal owner',
        '"{llc_name}" secretary of state',
    ],
    "find_contact": [
        '"{owner_name}" LinkedIn',
        '"{owner_name}" "{city}" email',
        '"{owner_name}" franchisee contact',
    ],
}

# =============================================================================
# USER AGENT ROTATION
# =============================================================================
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
]

# =============================================================================
# REGEX PATTERNS FOR DATA EXTRACTION
# =============================================================================
import re

PATTERNS = {
    # Address pattern (US format)
    "address": re.compile(
        r"\d{1,5}\s+[\w\s]+(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|Way|Court|Ct|Circle|Cir|Place|Pl)\.?\s*,?\s*[\w\s]+,\s*[A-Z]{2}\s*\d{5}(?:-\d{4})?",
        re.IGNORECASE,
    ),
    # Opening date patterns
    "opening_date": re.compile(
        r"(?:opening|opens?|launch(?:ing)?|debut(?:ing)?)\s+(?:in\s+)?(?:(?:early|late|mid)?\s*)?(?:Q[1-4]\s+)?(January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|Spring|Summer|Fall|Winter)?\s*,?\s*(20\d{2})",
        re.IGNORECASE,
    ),
    # LLC/Company name
    "llc": re.compile(
        r"([A-Z][\w\s&'-]+(?:LLC|L\.L\.C\.|Inc\.|Corp\.|Corporation|Company|Co\.|LP|L\.P\.|LLP|Limited))",
        re.IGNORECASE,
    ),
    # Email pattern
    "email": re.compile(
        r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
        re.IGNORECASE,
    ),
    # Phone pattern
    "phone": re.compile(
        r"(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}",
    ),
    # LinkedIn URL
    "linkedin": re.compile(
        r"(?:https?://)?(?:www\.)?linkedin\.com/in/[\w-]+/?",
        re.IGNORECASE,
    ),
}
