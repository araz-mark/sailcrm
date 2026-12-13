"""
Phone Number Formatting Utilities
Formats phone numbers to a universal format for storage
"""

import re
from typing import Optional


def format_phone_number(phone: Optional[str]) -> Optional[str]:
    """
    Format phone number to universal format: 923010441111
    - Removes + and 00 prefixes
    - Ensures 12 digits for Pakistani numbers
    - Country code (92) + Mobile company code (3 digits) + Number (7 digits)

    Args:
        phone: Phone number in any format

    Returns:
        Formatted phone number or None if invalid/empty
    """
    if not phone:
        return None

    # Remove all whitespace
    cleaned = phone.strip()

    # Remove leading + if present
    if cleaned.startswith('+'):
        cleaned = cleaned[1:]

    # Remove leading 00 if present
    if cleaned.startswith('00'):
        cleaned = cleaned[2:]

    # Remove all non-digit characters
    cleaned = re.sub(r'\D', '', cleaned)

    if not cleaned:
        return None

    # For Pakistani numbers, ensure it starts with 92 and has 12 digits
    if cleaned.startswith('92'):
        # Already has country code, take first 12 digits
        return cleaned[:12]
    elif cleaned.startswith('3') and len(cleaned) == 10:
        # Missing country code, add 92
        return '92' + cleaned

    # Return as is if it doesn't match expected pattern
    return cleaned


def is_valid_phone_number(phone: Optional[str]) -> bool:
    """
    Validate if phone number is in correct format

    Args:
        phone: Phone number to validate

    Returns:
        True if valid, False otherwise
    """
    if not phone:
        return False

    formatted = format_phone_number(phone)

    if not formatted:
        return False

    # Check if it's 12 digits and starts with 92
    return bool(re.match(r'^92\d{10}$', formatted))


def format_phone_for_display(phone: Optional[str]) -> str:
    """
    Format phone number for display with separators
    Example: 923010441111 -> 92 301 0441111

    Args:
        phone: Phone number in universal format

    Returns:
        Formatted phone number for display
    """
    if not phone:
        return ''

    formatted = format_phone_number(phone)

    if not formatted:
        return phone

    # Format as: 92 301 0441111
    if len(formatted) == 12 and formatted.startswith('92'):
        return f"{formatted[:2]} {formatted[2:5]} {formatted[5:]}"

    return formatted
