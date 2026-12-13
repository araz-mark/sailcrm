"""Currency constants for the tenant company profile.

The company currency is a display value only: it is printed on invoices and
product prices and never used for FX conversion.
"""

from __future__ import annotations

# Used until the tenant saves a currency on its company profile.
DEFAULT_CURRENCY = "USD"
