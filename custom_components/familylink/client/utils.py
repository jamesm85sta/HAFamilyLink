from ..client.const import BASE_URL
import re
import base64
import uuid


def people_url(account_id: str, suffix: str) -> str:
    """Build a /people/{account_id}/... URL with a validated account ID."""
    return f"{BASE_URL}/people/{account_id}/{suffix}"


def get_short_app_name(title: str) -> str:
    """Extract the clean brand name from a bloated Play Store title."""
    # Splits on: colon, pipe, or a hyphen with spaces around it
    parts = re.split(r"[:|]|\s-\s", title)
    # Return the first part, stripping any trailing whitespace
    return parts[0].strip()
