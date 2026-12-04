"""The $50,000 natural-person threshold.

FIF rules apply to an individual for a year unless the total cost of their
FIF interests was $50,000 or less at ALL times in that year. Cost here is
rebuilt from the full trade history: purchases add their NZD cost incl.
brokerage; sales remove the cost of the parcels sold, first in first out
(EX 68(1)(a), (2): FIFO where the parcel sold can't be specifically identified).
The same security is pooled across portfolios, as one owner's interest.

Limits: only the broker history on disk is seen (add holdings elsewhere with
--other-fif-cost), and shares received by corporate action carry no cost
(GC 4 would deem them acquired at market value).
"""

from collections import defaultdict, deque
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


def _sell_fifo(parcels: deque, quantity: float) -> tuple[float, float]:
    """Remove `quantity` units from the oldest parcels. Returns (cost removed, units without a parcel)."""
    removed, remaining = 0.0, quantity
    while remaining > 1e-9 and parcels:
        units, cost = parcels[0]
        take = min(units, remaining)
        removed += cost * take / units
        remaining -= take
        if units - take <= 1e-9:
            parcels.popleft()
        else:
            parcels[0] = [units - take, cost * (units - take) / units]
    return removed, max(0.0, remaining)


def cost_history(years: dict[int, tuple[pd.DataFrame, pd.DataFrame]], target_year: int,
                 other_cost: float) -> ThresholdResult:
    """years: {year: (classified holdings, NZD ledger)} for every year up to target_year."""
    parcels = defaultdict(deque)      # (ticker, market) -> [[units, NZD cost], ...] oldest first
    notes = []

    first = min(years)
    if years[first][0]["open_units"].sum() > 0:
        notes.append(f"Holdings already existed at 1 April {first - 1}; their cost is unknown "
                     "and excluded, so the peak cost is understated.")

    def cost(key) -> float:
        return sum(c for _, c in parcels[key])

    for year in sorted(y for y in years if y <= target_year):
        holdings, ledger = years[year]
        fif_keys = set(holdings.loc[holdings["is_fif"], ["ticker", "market"]].itertuples(index=False, name=None))

        def fif_total() -> float:
            return sum(cost(k) for k in fif_keys)

        rows = [{"Date": pd.Timestamp(year - 1, 4, 1), "Event": "Opening", "Ticker": "",
                 "Units": None, "Cost change (NZD)": None, "Total FIF cost (NZD)": fif_total()}]
        for _, t in ledger.iterrows():
            key = (t["ticker"], t["market"])
            if t["side"] == "BUY":
                change = t["net_nzd"]
                parcels[key].append([t["quantity"], t["net_nzd"]])
            else:
                removed, excess = _sell_fifo(parcels[key], t["quantity"])
                change = -removed
                if excess > 1e-6 and key in fif_keys and year == target_year:
                    notes.append(f"{t['ticker']} sale on {t['date_nz']:%d %b %Y} exceeds units with a "
                                 "known cost (corporate action or earlier holding); no cost removed for the excess.")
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
