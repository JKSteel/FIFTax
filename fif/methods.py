"""FIF income under the FDR and CV methods (Income Tax Act 2007 ss EX 51-EX 52, IR461).

Exchange rates:
- FDR opening value: start of the year, 1 April rate.
- CV opening value: the previous year's closing value, previous 31 March rate (EX 51).
- Closing value: 31 March rate. Trades: rate on the NZ trade date.
- Dividends and withholding: the rate on each payment date (wallet report),
  each payment taking a share of the annual gross pro rata to its net cash.
  Where payments can't be dated, the tax-year average of daily rates.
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

KEY = ["ticker", "market", "portfolio"]


def dividend_payments(rows: pd.DataFrame, payments: pd.DataFrame, rates: RbnzRates) -> pd.DataFrame:
    """Each dated payment with its share of the holding's gross dividend and withholding, in NZD.

    The wallet gives net cash per payment; the holdings report gives annual
    gross and withholding. Each payment takes gross and withholding pro rata
    to its net amount (i.e. assumes a steady withholding rate within the year).
    """
    p = payments.merge(rows[KEY + ["currency", "dividends", "wht_us", "wht_au", "wht_foreign"]],
                       on=KEY, suffixes=("_paid", ""))
    share = p["net"] / p.groupby(KEY)["net"].transform("sum")
    p["rate"] = [rates.on(d, c) for d, c in zip(p["date_nz"], p["currency"])]
    p["gross_nzd"] = share * p["dividends"] / p["rate"]
    p["foreign_wht_nzd"] = share * (p["wht_us"] + p["wht_au"] + p["wht_foreign"]) / p["rate"]
    cols = KEY + ["date_nz", "currency", "net", "rate", "gross_nzd", "foreign_wht_nzd"]
    return _as_float(p[cols].copy(), ["net", "rate", "gross_nzd", "foreign_wht_nzd"])


def add_dividends(rows: pd.DataFrame, dated: pd.DataFrame, rates: RbnzRates, year: int) -> pd.DataFrame:
    """Gross dividends and foreign withholding in NZD for each holding.

    All withholding columns count as foreign tax (US, AU and 'foreign', e.g.
    ADRs or US-domiciled ETFs cross-listed on the ASX), but only up to the
    treaty rate: tax withheld above it is reclaimable abroad, not creditable here.
    """
    start, end = pd.Timestamp(year - 1, 4, 1), pd.Timestamp(year, 3, 31)
    t = rows.copy()
    avg = t["currency"].map(lambda c: rates.average(start, end, c))
    wht_local = t["wht_us"] + t["wht_au"] + t["wht_foreign"]

    totals = dated.groupby(KEY)[["gross_nzd", "foreign_wht_nzd", "net"]].sum()
    keys = pd.MultiIndex.from_frame(t[KEY])
    dated_t = totals.reindex(keys)

    # Wallet net cash should equal gross less withholding less RWT (in local currency).
    # If it doesn't, only some payments were dated, so fall back to the average rate.
    expected_net = t["dividends"] - wht_local - t["wht_nz_nzd"] * avg
    t["wallet_residual"] = (dated_t["net"].fillna(0.0).to_numpy() - expected_net).where(t["dividends"] > 0, 0.0)
    reconciles = t["wallet_residual"].abs() <= (0.02 * t["dividends"]).clip(lower=1.0)
    has_dates = pd.Series(keys.isin(totals.index), index=t.index) & (t["dividends"] > 0) & reconciles

    t["dividends_nzd"] = (t["dividends"] / avg).where(~has_dates, dated_t["gross_nzd"].to_numpy())
    t["foreign_wht_nzd"] = (wht_local / avg).where(~has_dates, dated_t["foreign_wht_nzd"].to_numpy())
    t["creditable_wht_nzd"] = t["foreign_wht_nzd"].clip(upper=TREATY_WHT_RATE * t["dividends_nzd"])
    t["dividend_fx"] = has_dates.map({True: "payment dates", False: "year average"}).where(t["dividends"] > 0, "")
    return _as_float(t, ["dividends_nzd", "foreign_wht_nzd", "creditable_wht_nzd", "wallet_residual"])


def value_holdings(holdings: pd.DataFrame, ledger: pd.DataFrame, dated: pd.DataFrame,
                   rates: RbnzRates, year: int) -> pd.DataFrame:
    """Per-FIF NZD values, cash flows, dividends and withholding."""
    start, end = pd.Timestamp(year - 1, 4, 1), pd.Timestamp(year, 3, 31)
    prior_close = pd.Timestamp(year - 1, 3, 31)

    t = add_dividends(holdings[holdings["is_fif"]], dated, rates, year)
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


def quick_sales(fif: pd.DataFrame, ledger: pd.DataFrame, dated: pd.DataFrame) -> QuickSaleResult:
    """Quick sale adjustment, EX 52(6)-(14).

    For each FIF acquired and later disposed of in the year:
      peak holding amount (8)-(11) = 5% x peak holding differential x average
        cost, where the differential is peak units less the greater of
        opening and closing units, and average cost is over the year's purchases;
      quick sale gain (12)-(14) = for each of the year's acquisitions disposed
        of in the year, matched last in first out: sale proceeds plus dividends
        received while held, less units x average cost.
    The adjustment is the lesser of the TOTAL peak amounts and the TOTAL
    gains, a negative total gain counting as zero (7).

    A security held in several portfolios is one interest of one owner, so its
    trades are pooled before peaks and LIFO matching.

    Not modelled: share reorganisations (splits etc.), which switch the peak
    differential and average cost to EX 54 - these are flagged instead.
    """
    rows, notes = [], []
    for (ticker, market), g in fif.groupby(["ticker", "market"], sort=False):
        units = g[["open_units", "close_units", "units_bought", "units_sold", "units_ca_in",
                   "units_split_adj", "dividends"]].sum()
        acquired_otherwise = units["units_ca_in"] > 0 or units["units_sold"] > units["open_units"] + units["units_bought"] + 1e-6
        if acquired_otherwise and units["units_sold"] > 0:
            notes.append(f"{ticker}: shares acquired other than by purchase (e.g. spin-off) and sold in the "
                         "year. GC 4 treats them as acquired at market value, so this is a quick sale with a "
                         "peak holding amount and gain based on that value - not modelled, check by hand.")
        if units["units_bought"] <= 0 or units["units_sold"] <= 0:
            continue
        if units["units_split_adj"] != 0:
            notes.append(f"{ticker}: share reorganisation in a quick-sale year - EX 54 equivalent "
                         "shareholdings apply and are not modelled; check by hand.")

        trades = ledger[(ledger["ticker"] == ticker) & (ledger["market"] == market)].sort_values(
            "timestamp_utc", kind="stable")
        payments = dated[(dated["ticker"] == ticker) & (dated["market"] == market)]
        # Dated payments are only trusted where the wallet reconciled to the annual gross.
        undated = g["dividend_fx"] == "year average"
        if undated.any():
            notes.append(f"{ticker}: dividends couldn't all be dated, so the quick sale gain leaves them out; "
                         "check by hand whether any were paid while quick-sold shares were held.")
            payments = payments.iloc[0:0]

        if len(g) == 1:
            peak_units = g["peak_units"].iloc[0]
        else:
            signed = trades["quantity"].where(trades["side"] == "BUY", -trades["quantity"])
            peak_units = max(units["open_units"], units["open_units"] + signed.cumsum().max())
            notes.append(f"{ticker}: held in {len(g)} portfolios; quick sale pooled across them, with the "
                         "peak holding rebuilt from trades.")

        buys = trades[trades["side"] == "BUY"]
        avg_cost = buys["net_nzd"].sum() / buys["quantity"].sum()
        differential = max(0.0, peak_units - max(units["open_units"], units["close_units"]))

        slices = _lifo_slices(trades)
        per_unit = _dividend_per_unit(payments, trades, units["open_units"])
        proceeds = sum(s["proceeds"] for s in slices)
        dividends = sum(s["units"] * per_unit[(per_unit.index > s["acquired"]) & (per_unit.index <= s["sold"])].sum()
                        for s in slices)
        matched_units = sum(s["units"] for s in slices)

        rows.append({
            "Ticker": ticker,
            "Market": market,
            "Peak holding differential (units)": differential,
            "Average cost of year's purchases (NZD/unit)": avg_cost,
            "Peak holding amount (NZD)": FDR_RATE * differential * avg_cost,
            "Quick-sold units (LIFO)": matched_units,
            "Proceeds (NZD)": proceeds,
            "Dividends while held (NZD)": dividends,
            "Quick sale gain (NZD)": proceeds + dividends - matched_units * avg_cost,
        })

    detail = pd.DataFrame(rows)
    if detail.empty:
        return QuickSaleResult(0.0, detail, notes)
    peak_total = detail["Peak holding amount (NZD)"].sum()
    gain_total = max(0.0, detail["Quick sale gain (NZD)"].sum())
    return QuickSaleResult(round(min(peak_total, gain_total), 2), detail, notes)


def _lifo_slices(trades: pd.DataFrame) -> list[dict]:
    """Match each sale to this year's purchases, latest first (EX 52(14)).

    Units beyond this year's purchases come from the opening holding and
    are not quick sales.
    """
    parcels, slices = [], []          # parcels: [units left, purchase date]
    for _, tr in trades.iterrows():
        if tr["side"] == "BUY":
            parcels.append([tr["quantity"], tr["date_nz"]])
            continue
        remaining = tr["quantity"]
        while remaining > 1e-9 and parcels:
            parcel = parcels[-1]
            units = min(parcel[0], remaining)
            slices.append({"units": units, "acquired": parcel[1], "sold": tr["date_nz"],
                           "proceeds": tr["net_nzd"] * units / tr["quantity"]})
            parcel[0] -= units
            remaining -= units
            if parcel[0] <= 1e-9:
                parcels.pop()
    return slices


def _dividend_per_unit(payments: pd.DataFrame, trades: pd.DataFrame, open_units: float) -> pd.Series:
    """Gross NZD dividend per unit held, indexed by payment date.

    Units held on a payment date come from trades before that day.
    Payment date stands in for the ex-dividend date, which isn't reported.
    """
    signed = trades["quantity"].where(trades["side"] == "BUY", -trades["quantity"])
    out = {}
    for _, pay in payments.iterrows():
        held = open_units + signed[trades["date_nz"] < pay["date_nz"]].sum()
        if held > 1e-9:
            out[pay["date_nz"]] = out.get(pay["date_nz"], 0.0) + pay["gross_nzd"] / held
    return pd.Series(list(out.values()), index=pd.DatetimeIndex(list(out)), dtype=float)


@dataclass
class MethodResult:
    income: float              # rounded, floored at zero
    per_fif: pd.Series         # income attributed to each FIF row, for the credit cap


def fdr(fif: pd.DataFrame, qs: QuickSaleResult) -> MethodResult:
    base = round(FDR_RATE * fif["open_fdr_nzd"].sum(), 2)
    per_fif = FDR_RATE * fif["open_fdr_nzd"]

    # Attribute the quick sale adjustment to FIFs pro rata to their peak amounts;
    # a security in several portfolios splits its share by units bought.
    if qs.adjustment > 0:
        peaks = qs.detail.set_index(["Ticker", "Market"])["Peak holding amount (NZD)"]
        keys = pd.MultiIndex.from_frame(fif[["ticker", "market"]])
        group_peak = pd.Series(peaks.reindex(keys, fill_value=0.0).to_numpy(), index=fif.index)
        bought = fif["units_bought"].clip(lower=0.0)
        bought_total = bought.groupby([fif["ticker"], fif["market"]]).transform("sum")
        weight = (bought / bought_total).where(bought_total > 0, 0.0)
        per_fif = per_fif + qs.adjustment * group_peak * weight / peaks.sum()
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
