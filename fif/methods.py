"""FIF income under the FDR and CV methods (Income Tax Act 2007 ss EX 51-EX 52, IR461).

Exchange rates:
- FDR opening value: start of the year, 1 April rate.
- CV opening value: the previous year's closing value, previous 31 March rate (EX 51).
- Closing value: 31 March rate. Trades: rate on the NZ trade date.
- Dividends and withholding: Sharesies gives annual totals only, so the
  tax-year average of daily rates.
"""

from dataclasses import dataclass

import pandas as pd

from .config import FDR_RATE, TREATY_WHT_RATE
from .rates import RbnzRates


def _as_float(t: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    """Keep computed columns numeric even when there are no rows (e.g. a year with no FIFs)."""
    t[cols] = t[cols].astype(float)
    return t


# ---------------------------------------------------------------------------
# Step A: value every FIF holding in NZD
# ---------------------------------------------------------------------------

def add_dividends(rows: pd.DataFrame, rates: RbnzRates, year: int) -> pd.DataFrame:
    """Gross dividends, foreign withholding and NZ RWT in NZD, at the year's average rates.

    All foreign withholding columns count (US, AU and 'foreign' e.g. ADR
    or US-domiciled ETFs cross-listed on the ASX), but only up to the treaty
    rate: tax withheld above it is reclaimable abroad, not creditable here.
    """
    start, end = pd.Timestamp(year - 1, 4, 1), pd.Timestamp(year, 3, 31)
    t = rows.copy()
    avg = {c: rates.average(start, end, c) for c in set(t["currency"]) | {"USD", "AUD"}}
    t["dividends_nzd"] = t["dividends"] / t["currency"].map(avg)
    t["foreign_wht_nzd"] = ((t["wht_us_usd"] + t["wht_foreign_usd"]) / avg["USD"]
                            + t["wht_au_aud"] / avg["AUD"])
    t["creditable_wht_nzd"] = t["foreign_wht_nzd"].clip(upper=TREATY_WHT_RATE * t["dividends_nzd"])
    return _as_float(t, ["dividends_nzd", "foreign_wht_nzd", "creditable_wht_nzd"])


def value_holdings(holdings: pd.DataFrame, ledger: pd.DataFrame, rates: RbnzRates,
                   year: int) -> pd.DataFrame:
    """Per-FIF NZD values, cash flows, dividends and withholding."""
    start, end = pd.Timestamp(year - 1, 4, 1), pd.Timestamp(year, 3, 31)
    prior_close = pd.Timestamp(year - 1, 3, 31)

    t = add_dividends(holdings[holdings["is_fif"]], rates, year)
    ccy = t["currency"]

    t["open_fdr_nzd"] = t["open_value"] / ccy.map(lambda c: rates.on(start, c))
    t["open_cv_nzd"] = t["open_value"] / ccy.map(lambda c: rates.on(prior_close, c))
    t["close_nzd"] = t["close_value"] / ccy.map(lambda c: rates.on(end, c))

    flows = (ledger[ledger["is_fif"]]
             .groupby(["ticker", "market", "portfolio", "side"])["net_nzd"].sum()
             .unstack(fill_value=0.0)
             .reindex(columns=["BUY", "SELL"], fill_value=0.0))
    keys = pd.MultiIndex.from_frame(t[["ticker", "market", "portfolio"]])
    t["purchases_nzd"] = flows["BUY"].reindex(keys, fill_value=0.0).to_numpy()
    t["sales_nzd"] = flows["SELL"].reindex(keys, fill_value=0.0).to_numpy()
    return _as_float(t, ["open_fdr_nzd", "open_cv_nzd", "close_nzd", "purchases_nzd", "sales_nzd"])


# ---------------------------------------------------------------------------
# Step B: FDR - 5% of opening value plus any quick sale adjustment
# ---------------------------------------------------------------------------

@dataclass
class QuickSaleResult:
    adjustment: float          # added to FDR income
    detail: pd.DataFrame       # one row per FIF bought and sold in the year
    notes: list[str]


def quick_sales(fif: pd.DataFrame, ledger: pd.DataFrame) -> QuickSaleResult:
    """Quick sale adjustment (EX 52, IR461 p15).

    For each FIF both acquired and disposed of in the year:
      peak holding amount = 5% x peak holding differential x average cost,
        where the differential is peak units less the greater of opening and
        closing units, and average cost is over the year's purchases;
      actual gain = for each sale, proceeds less average cost on the units
        that follow earlier purchases in the same year.
    The adjustment is the lesser of the summed peak amounts and the summed
    gains (floored at zero), compared across the portfolio.
    """
    rows, notes = [], []
    for _, h in fif.iterrows():
        acquired_otherwise = h["units_ca_in"] > 0 or h["units_sold"] > h["open_units"] + h["units_bought"] + 1e-6
        if acquired_otherwise and h["units_sold"] > 0:
            notes.append(f"{h['ticker']}: shares acquired other than by purchase (e.g. spin-off) and sold "
                         "in the year; any quick sale on them is not modelled - check by hand.")
        if h["units_bought"] <= 0 or h["units_sold"] <= 0:
            continue

        trades = ledger[(ledger["ticker"] == h["ticker"]) & (ledger["market"] == h["market"])
                        & (ledger["portfolio"] == h["portfolio"])]
        buys = trades[trades["side"] == "BUY"]
        avg_cost = buys["net_nzd"].sum() / buys["quantity"].sum()
        differential = max(0.0, h["peak_units"] - max(h["open_units"], h["close_units"]))

        # Walk trades in time order, matching each sale to units bought earlier this year.
        bought_this_year, gain = 0.0, 0.0
        for _, tr in trades.iterrows():
            if tr["side"] == "BUY":
                bought_this_year += tr["quantity"]
            else:
                matched = min(tr["quantity"], bought_this_year)
                gain += tr["net_nzd"] * matched / tr["quantity"] - matched * avg_cost
                bought_this_year -= matched

        rows.append({
            "Ticker": h["ticker"],
            "Peak holding differential (units)": differential,
            "Average cost of year's purchases (NZD/unit)": avg_cost,
            "Peak holding amount (NZD)": FDR_RATE * differential * avg_cost,
            "Actual gain on quick-sold units (NZD)": gain,
        })

    detail = pd.DataFrame(rows)
    if detail.empty:
        return QuickSaleResult(0.0, detail, notes)
    peak_total = detail["Peak holding amount (NZD)"].sum()
    gain_total = max(0.0, detail["Actual gain on quick-sold units (NZD)"].sum())
    return QuickSaleResult(round(min(peak_total, gain_total), 2), detail, notes)


@dataclass
class MethodResult:
    income: float              # rounded, floored at zero
    per_fif: pd.Series         # income attributed to each FIF row, for the credit cap


def fdr(fif: pd.DataFrame, qs: QuickSaleResult) -> MethodResult:
    base = round(FDR_RATE * fif["open_fdr_nzd"].sum(), 2)
    per_fif = FDR_RATE * fif["open_fdr_nzd"]

    # Attribute the quick sale adjustment to FIFs pro rata to their peak amounts.
    if qs.adjustment > 0:
        peaks = qs.detail.set_index("Ticker")["Peak holding amount (NZD)"]
        per_fif = per_fif + qs.adjustment * fif["ticker"].map(peaks).fillna(0.0) / peaks.sum()
    return MethodResult(round(base + qs.adjustment, 2), per_fif)


# ---------------------------------------------------------------------------
# Step C: CV - (closing + sales + dividends) - (opening + purchases), floored at 0
# ---------------------------------------------------------------------------

def cv(fif: pd.DataFrame) -> tuple[MethodResult, float]:
    """Returns the result and the raw (unfloored) total."""
    contribution = (fif["close_nzd"] + fif["sales_nzd"] + fif["dividends_nzd"]
                    - fif["open_cv_nzd"] - fif["purchases_nzd"])
    raw = contribution.sum()
    return MethodResult(round(max(0.0, raw), 2), contribution), raw
