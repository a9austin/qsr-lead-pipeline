"""
Google Sheets integration module for the QSR Lead Generation Pipeline.

This module handles:
- Authentication with Google Sheets API using service account credentials
- Creating/accessing the leads spreadsheet
- Appending new leads with duplicate detection
- Reading existing leads for deduplication
"""
import logging
from typing import Optional, List, Dict, Any
from dataclasses import dataclass, field, asdict
from datetime import datetime

import gspread
from google.oauth2.service_account import Credentials

from config import GOOGLE_SHEETS_CONFIG

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Google Sheets API scopes
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


@dataclass
class Lead:
    """Data class representing a QSR lead."""

    owner_name: str = "N/A"
    location_address: str = "N/A"
    business_llc: str = "N/A"
    qsr_brand: str = "N/A"
    projected_open_date: str = "N/A"
    source_urls: str = "N/A"
    email_address: str = "N/A"
    phone: str = "N/A"
    linkedin_url: str = "N/A"

    # Internal tracking fields (not written to sheet)
    _created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    _signal_type: str = ""  # job, news, permit, location

    def to_row(self) -> List[str]:
        """Convert lead to a row for Google Sheets (in correct column order)."""
        return [
            self.owner_name,
            self.location_address,
            self.business_llc,
            self.qsr_brand,
            self.projected_open_date,
            self.source_urls,
            self.email_address,
            self.phone,
            self.linkedin_url,
        ]

    def get_dedup_key(self) -> str:
        """Generate a unique key for deduplication based on address and brand."""
        # Normalize for comparison
        addr = self.location_address.lower().strip()
        brand = self.qsr_brand.lower().strip()
        return f"{brand}|{addr}"

    def merge_with(self, other: "Lead") -> "Lead":
        """Merge another lead into this one, filling in missing data."""
        merged = Lead(
            owner_name=self.owner_name if self.owner_name != "N/A" else other.owner_name,
            location_address=self.location_address if self.location_address != "N/A" else other.location_address,
            business_llc=self.business_llc if self.business_llc != "N/A" else other.business_llc,
            qsr_brand=self.qsr_brand if self.qsr_brand != "N/A" else other.qsr_brand,
            projected_open_date=self.projected_open_date if self.projected_open_date != "N/A" else other.projected_open_date,
            email_address=self.email_address if self.email_address != "N/A" else other.email_address,
            phone=self.phone if self.phone != "N/A" else other.phone,
            linkedin_url=self.linkedin_url if self.linkedin_url != "N/A" else other.linkedin_url,
        )
        # Merge source URLs
        urls = set()
        if self.source_urls != "N/A":
            urls.update(self.source_urls.split(", "))
        if other.source_urls != "N/A":
            urls.update(other.source_urls.split(", "))
        merged.source_urls = ", ".join(sorted(urls)) if urls else "N/A"
        return merged


class GoogleSheetsClient:
    """Client for interacting with Google Sheets."""

    def __init__(
        self,
        credentials_file: Optional[str] = None,
        spreadsheet_name: Optional[str] = None,
        worksheet_name: Optional[str] = None,
    ):
        """
        Initialize the Google Sheets client.

        Args:
            credentials_file: Path to service account JSON credentials
            spreadsheet_name: Name of the Google Sheet to use
            worksheet_name: Name of the worksheet within the spreadsheet
        """
        self.credentials_file = credentials_file or str(GOOGLE_SHEETS_CONFIG["credentials_file"])
        self.spreadsheet_name = spreadsheet_name or GOOGLE_SHEETS_CONFIG["spreadsheet_name"]
        self.worksheet_name = worksheet_name or GOOGLE_SHEETS_CONFIG["worksheet_name"]
        self.headers = GOOGLE_SHEETS_CONFIG["headers"]

        self._client: Optional[gspread.Client] = None
        self._spreadsheet: Optional[gspread.Spreadsheet] = None
        self._worksheet: Optional[gspread.Worksheet] = None
        self._existing_keys: set = set()

    def connect(self) -> bool:
        """
        Establish connection to Google Sheets.

        Returns:
            True if connection successful, False otherwise
        """
        try:
            logger.info(f"Connecting to Google Sheets with credentials: {self.credentials_file}")

            # Load credentials
            credentials = Credentials.from_service_account_file(
                self.credentials_file,
                scopes=SCOPES,
            )

            # Create gspread client
            self._client = gspread.authorize(credentials)
            logger.info("Successfully authenticated with Google Sheets API")

            # Open or create spreadsheet
            self._open_or_create_spreadsheet()

            # Load existing leads for deduplication
            self._load_existing_keys()

            return True

        except FileNotFoundError:
            logger.error(
                f"Credentials file not found: {self.credentials_file}\n"
                "Please download your service account credentials from Google Cloud Console "
                "and save them to the credentials directory."
            )
            return False
        except Exception as e:
            logger.error(f"Failed to connect to Google Sheets: {e}")
            return False

    def _open_or_create_spreadsheet(self) -> None:
        """Open existing spreadsheet or create a new one."""
        try:
            # Try to open existing spreadsheet
            self._spreadsheet = self._client.open(self.spreadsheet_name)
            logger.info(f"Opened existing spreadsheet: {self.spreadsheet_name}")
        except gspread.SpreadsheetNotFound:
            # Create new spreadsheet
            self._spreadsheet = self._client.create(self.spreadsheet_name)
            logger.info(f"Created new spreadsheet: {self.spreadsheet_name}")

        # Get or create worksheet
        try:
            self._worksheet = self._spreadsheet.worksheet(self.worksheet_name)
            logger.info(f"Opened existing worksheet: {self.worksheet_name}")
        except gspread.WorksheetNotFound:
            self._worksheet = self._spreadsheet.add_worksheet(
                title=self.worksheet_name,
                rows=1000,
                cols=len(self.headers),
            )
            logger.info(f"Created new worksheet: {self.worksheet_name}")

        # Ensure headers are set
        self._ensure_headers()

    def _ensure_headers(self) -> None:
        """Ensure the worksheet has the correct headers."""
        try:
            first_row = self._worksheet.row_values(1)
            if first_row != self.headers:
                # Set headers if missing or incorrect
                self._worksheet.update("A1", [self.headers])
                logger.info("Updated worksheet headers")
        except Exception:
            # Empty sheet, add headers
            self._worksheet.update("A1", [self.headers])
            logger.info("Added worksheet headers")

    def _load_existing_keys(self) -> None:
        """Load existing lead keys for deduplication."""
        try:
            # Get all data (skip header row)
            all_data = self._worksheet.get_all_values()[1:]

            for row in all_data:
                if len(row) >= 4:  # Need at least address and brand columns
                    address = row[1].lower().strip() if row[1] else ""
                    brand = row[3].lower().strip() if row[3] else ""
                    if address or brand:
                        key = f"{brand}|{address}"
                        self._existing_keys.add(key)

            logger.info(f"Loaded {len(self._existing_keys)} existing leads for deduplication")

        except Exception as e:
            logger.warning(f"Could not load existing keys: {e}")
            self._existing_keys = set()

    def is_duplicate(self, lead: Lead) -> bool:
        """
        Check if a lead already exists in the sheet.

        Args:
            lead: The lead to check

        Returns:
            True if duplicate, False otherwise
        """
        key = lead.get_dedup_key()
        return key in self._existing_keys

    def append_lead(self, lead: Lead, skip_duplicates: bool = True) -> bool:
        """
        Append a new lead to the Google Sheet.

        Args:
            lead: The lead to append
            skip_duplicates: If True, skip leads that already exist

        Returns:
            True if lead was appended, False if skipped or error
        """
        if not self._worksheet:
            logger.error("Not connected to Google Sheets")
            return False

        # Check for duplicates
        if skip_duplicates and self.is_duplicate(lead):
            logger.info(f"Skipping duplicate lead: {lead.qsr_brand} at {lead.location_address}")
            return False

        try:
            # Append the row
            row = lead.to_row()
            self._worksheet.append_row(row, value_input_option="USER_ENTERED")

            # Add to existing keys
            self._existing_keys.add(lead.get_dedup_key())

            logger.info(f"Appended lead: {lead.qsr_brand} at {lead.location_address}")
            return True

        except Exception as e:
            logger.error(f"Failed to append lead: {e}")
            return False

    def append_leads(self, leads: List[Lead], skip_duplicates: bool = True) -> int:
        """
        Append multiple leads to the Google Sheet.

        Args:
            leads: List of leads to append
            skip_duplicates: If True, skip leads that already exist

        Returns:
            Number of leads successfully appended
        """
        appended = 0
        for lead in leads:
            if self.append_lead(lead, skip_duplicates):
                appended += 1
        return appended

    def get_all_leads(self) -> List[Lead]:
        """
        Retrieve all leads from the Google Sheet.

        Returns:
            List of Lead objects
        """
        if not self._worksheet:
            logger.error("Not connected to Google Sheets")
            return []

        try:
            all_data = self._worksheet.get_all_values()[1:]  # Skip header
            leads = []

            for row in all_data:
                if len(row) >= 9:
                    lead = Lead(
                        owner_name=row[0] or "N/A",
                        location_address=row[1] or "N/A",
                        business_llc=row[2] or "N/A",
                        qsr_brand=row[3] or "N/A",
                        projected_open_date=row[4] or "N/A",
                        source_urls=row[5] or "N/A",
                        email_address=row[6] or "N/A",
                        phone=row[7] or "N/A",
                        linkedin_url=row[8] or "N/A",
                    )
                    leads.append(lead)

            return leads

        except Exception as e:
            logger.error(f"Failed to get leads: {e}")
            return []

    def get_spreadsheet_url(self) -> Optional[str]:
        """Get the URL of the spreadsheet."""
        if self._spreadsheet:
            return self._spreadsheet.url
        return None


def setup_google_sheets() -> Optional[GoogleSheetsClient]:
    """
    Factory function to set up and return a connected Google Sheets client.

    Returns:
        Connected GoogleSheetsClient or None if connection failed
    """
    client = GoogleSheetsClient()
    if client.connect():
        logger.info(f"Google Sheets ready: {client.get_spreadsheet_url()}")
        return client
    return None


# =============================================================================
# SETUP INSTRUCTIONS
# =============================================================================
SETUP_INSTRUCTIONS = """
================================================================================
GOOGLE SHEETS SETUP INSTRUCTIONS
================================================================================

1. CREATE A GOOGLE CLOUD PROJECT:
   - Go to: https://console.cloud.google.com/
   - Create a new project or select an existing one

2. ENABLE THE GOOGLE SHEETS API:
   - Go to: APIs & Services > Library
   - Search for "Google Sheets API" and enable it
   - Also enable "Google Drive API"

3. CREATE A SERVICE ACCOUNT:
   - Go to: APIs & Services > Credentials
   - Click "Create Credentials" > "Service Account"
   - Give it a name (e.g., "qsr-leads-pipeline")
   - Click "Create and Continue" (skip optional steps)
   - Click "Done"

4. DOWNLOAD THE CREDENTIALS:
   - Click on the service account you just created
   - Go to the "Keys" tab
   - Click "Add Key" > "Create new key"
   - Select "JSON" format
   - Download the file and save it as:
     {credentials_path}

5. SHARE YOUR GOOGLE SHEET:
   - Create a new Google Sheet (or use an existing one)
   - Name it: "{spreadsheet_name}"
   - Click "Share" in the top right
   - Add the service account email (found in your JSON file as "client_email")
   - Give it "Editor" access

6. SET ENVIRONMENT VARIABLES (optional):
   Create a .env file in the project root with:

   GOOGLE_SHEET_NAME=QSR Leads Pipeline
   GOOGLE_WORKSHEET_NAME=Leads

================================================================================
""".format(
    credentials_path=GOOGLE_SHEETS_CONFIG["credentials_file"],
    spreadsheet_name=GOOGLE_SHEETS_CONFIG["spreadsheet_name"],
)


if __name__ == "__main__":
    # Print setup instructions if credentials don't exist
    import os
    if not os.path.exists(GOOGLE_SHEETS_CONFIG["credentials_file"]):
        print(SETUP_INSTRUCTIONS)
    else:
        # Test connection
        client = setup_google_sheets()
        if client:
            print(f"\n✓ Successfully connected to Google Sheets!")
            print(f"  Spreadsheet URL: {client.get_spreadsheet_url()}")

            # Test with a sample lead
            test_lead = Lead(
                owner_name="Test Owner",
                location_address="123 Test St, Austin, TX 78701",
                business_llc="Test Holdings LLC",
                qsr_brand="Test Brand",
                projected_open_date="Q1 2025",
                source_urls="https://example.com",
            )
            print(f"\n  Sample lead row: {test_lead.to_row()}")
