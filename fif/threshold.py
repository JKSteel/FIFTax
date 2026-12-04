"""The $50,000 natural-person threshold.

FIF rules apply to an individual for a year unless the total cost of their
FIF interests was $50,000 or less at ALL times in that year. Cost here is
rebuilt from the full trade history: purchases add their NZD cost incl.
brokerage, sales remove the average cost of the shares sold.

Limits: only the broker history on disk is seen (add holdings elsewhere with
--other-fif-cost), and shares received by corporate action carry no cost.
"""

from collections import defaultdict
from dataclasses import dataclass

import pandas as pd

from .config import THRESHOLD_NZD


@dataclass
class ThresholdResult:
    year: int
    peak_cost: float          # broker history only
    other_cost: float         # user-supplied, held elsewhere
    peak_date: pd.Timestamp | None
    events: pd.DataFrame      # this year's running cost, for the workbook
    notes: list[str]

    @property
    def total_peak(self) -> float:
        return self.peak_cost + self.other_cost

    @property
    def fif_applies(self) -> bool:
        return self.total_peak > THRESHOLD_NZD


def cost_history(years: dict[int, tuple[pd.DataFrame, pd.DataFrame]], target_year: int,
                 other_cost: float) -> ThresholdResult:
    """years: {year: (classified holdings, NZD ledger)} for every year up to target_year."""
    units = defaultdict(float)
    cost = defaultdict(float)
    notes = []

    first = min(years)
    opening_units = years[first][0]["open_units"].sum()
    if opening_units > 0:
        notes.append(f"Holdings already existed at 1 April {first - 1}; their cost is unknown "
                     "and excluded, so the peak cost is understated.")

    for year in sorted(y for y in years if y <= target_year):
        holdings, ledger = years[year]
        fif_keys = set(holdings.loc[holdings["is_fif"], ["ticker", "market"]].itertuples(index=False, name=None))

        def fif_total() -> float:
            return sum(c for k, c in cost.items() if k in fif_keys)

        rows = [{"Date": pd.Timestamp(year - 1, 4, 1), "Event": "Opening", "Ticker": "",
                 "Units": None, "Cost change (NZD)": None, "Total FIF cost (NZD)": fif_total()}]
        for _, t in ledger.iterrows():
            key = (t["ticker"], t["market"])
            if t["side"] == "BUY":
                change = t["net_nzd"]
                units[key] += t["quantity"]
            else:
                held = units[key]
                sold = min(t["quantity"], held)
                change = -cost[key] * sold / held if held > 0 else 0.0
                if t["quantity"] - held > 1e-6 and key in fif_keys and year == target_year:
                    notes.append(f"{t['ticker']} sale on {t['date_nz']:%d %b %Y} exceeds units with a "
                                 "known cost (corporate action or earlier holding); no cost removed for the excess.")
                units[key] = held - sold
            cost[key] += change
            if key in fif_keys:
                rows.append({"Date": t["date_nz"], "Event": t["side"], "Ticker": t["ticker"],
                             "Units": t["quantity"], "Cost change (NZD)": change,
                             "Total FIF cost (NZD)": fif_total()})

        if year == target_year:
            events = pd.DataFrame(rows)
            peak_idx = events["Total FIF cost (NZD)"].idxmax()
            return ThresholdResult(year, float(events.at[peak_idx, "Total FIF cost (NZD)"]), other_cost,
                                   events.at[peak_idx, "Date"], events, notes)

    raise ValueError(f"No data for {target_year}")
