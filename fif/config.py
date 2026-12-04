"""Paths, statutory constants and tax tables."""

from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent.parent
SHARESIES_DIR = BASE_DIR / "incomeReports" / "Sharesies"
RBNZ_FILE = BASE_DIR / "data" / "hb1-daily.xlsx"
CLASSIFICATIONS_FILE = BASE_DIR / "data" / "classifications.csv"
OUTPUT_DIR = BASE_DIR / "tax"

NZ_TZ = ZoneInfo("Pacific/Auckland")

FDR_RATE = 0.05            # FDR income = 5% of opening market value
THRESHOLD_NZD = 50_000     # natural-person exemption: total FIF cost at all times <= $50k
TREATY_WHT_RATE = 0.15     # usual treaty dividend rate; withholding above it is flagged

# Personal income tax brackets by tax year (year ended 31 March):
# (upper limit of bracket, marginal rate). 2025 uses IRD's composite rates
# for the 31 July 2024 threshold change.
_PRE_2025 = [(14_000, 0.105), (48_000, 0.175), (70_000, 0.30), (180_000, 0.33), (float("inf"), 0.39)]
_FROM_2026 = [(15_600, 0.105), (53_500, 0.175), (78_100, 0.30), (180_000, 0.33), (float("inf"), 0.39)]
TAX_BRACKETS = {
    2022: _PRE_2025,
    2023: _PRE_2025,
    2024: _PRE_2025,
    2025: [(14_000, 0.105), (15_600, 0.1282), (48_000, 0.175), (53_500, 0.2164),
           (70_000, 0.30), (78_100, 0.3099), (180_000, 0.33), (float("inf"), 0.39)],
    2026: _FROM_2026,
    2027: _FROM_2026,
}


class InputError(Exception):
    """A problem with the input files that stops the calculation."""
