"""Load Sharesies annual reports into the broker-neutral tables used downstream.

Holdings (one row per security per portfolio, local currency unless noted):
    ticker, name, market, currency, portfolio,
    open_units, close_units, peak_units, units_bought, units_sold,
    units_ca_in, units_ca_out, units_split_adj,
    open_value, close_value, dividends (gross, before withholding),
    wht_us, wht_au, wht_foreign (all in the holding's currency), wht_nz_nzd,
    broker_fif_flag

Trades (one row per trade):
    trade_id, timestamp_utc, date_nz, ticker, name, market, portfolio,
    side (BUY/SELL), quantity, price, currency, amount, fee

Dividend payments (one row per payment; empty if no wallet report):
    date_nz, ticker, market, portfolio, currency, net (cash received, after
    foreign withholding and NZ RWT)

Sharesies labels its withholding columns USD/AUD, but the amounts are in the
holding's own currency: for every holding in 2025-26, gross dividends less
all withholding equals the wallet's net payments in that currency.

A new broker (e.g. IBKR) only needs a loader producing these same tables.
"""

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .config import NZ_TZ, SHARESIES_DIR, InputError

HOLDINGS_COLUMNS = {
    "Investment ticker symbol": "ticker",
    "Investment name": "name",
    "Exchange": "market",
    "Currency": "currency",
    "Portfolio": "portfolio",
    "Starting shareholding": "open_units",
    "Ending shareholding": "close_units",
    "Greatest number of shares held": "peak_units",
    "Number of shares purchased": "units_bought",
    "Number of shares sold": "units_sold",
    "Number of shares gained through corporate actions": "units_ca_in",
    "Number of shares disposed of through corporate actions": "units_ca_out",
    "Split or consolidation share holding adjustment": "units_split_adj",
    "Starting investment dollar value": "open_value",
    "Ending investment dollar value": "close_value",
    "Dividends and distributions": "dividends",
    "NZ withholding tax (NZD)": "wht_nz_nzd",
    "US withholding tax (USD)": "wht_us",
    "AU withholding tax (AUD)": "wht_au",
    "Foreign withholding tax (USD)": "wht_foreign",
    "Is FIF": "broker_fif_flag",
}
HOLDINGS_TEXT = {"ticker", "name", "market", "currency", "portfolio", "broker_fif_flag"}

TRADE_COLUMNS = {
    "Trade ID": "trade_id",
    "Trade date": "trade_date_raw",
    "Instrument code": "ticker",
    "Instrument name": "name",
    "Market code": "market",
    "Portfolio": "portfolio",
    "Transaction type": "side",
    "Quantity": "quantity",
    "Price": "price",
    "Currency": "currency",
    "Amount": "amount",
    "Transaction fee": "fee",
}
TRADE_NUMERIC = ["quantity", "price", "amount", "fee"]

WALLET_COLUMNS = {
    "Date": "date_raw",
    "Transaction type": "type",
    "Description": "description",
    "Amount": "net",
    "Currency": "currency",
}
DIVIDEND_PREFIX = "Dividend payout for "

UNIT_TOLERANCE = 1e-5


@dataclass
class BrokerYear:
    """One tax year of broker data, plus anything worth a human look."""
    year: int
    holdings: pd.DataFrame
    trades: pd.DataFrame
    payments: pd.DataFrame
    sources: list[Path]
    checks: list[str] = field(default_factory=list)


def report_path(kind: str, year: int) -> Path:
    return SHARESIES_DIR / f"{kind}_{year - 1}-04-01_{year}-03-31.csv"


def available_years() -> dict[int, list[str]]:
    """Every year with at least one report, mapped to the names of any missing reports."""
    years = {}
    for f in SHARESIES_DIR.glob("*_????-04-01_????-03-31.csv"):
        years.setdefault(int(f.stem[-10:-6]), None)
    return {y: [p.name for p in (report_path("investment-holdings-report", y),
                                 report_path("transaction-report", y)) if not p.exists()]
            for y in sorted(years)}


# ---------------------------------------------------------------------------
# Parsing helpers: blanks mean zero, anything else unreadable is an error
# ---------------------------------------------------------------------------

def _read_csv(path: Path, columns: dict[str, str]) -> pd.DataFrame:
    if not path.exists():
        raise InputError(f"Report not found: {path}")
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise InputError(f"{path.name} is missing column(s): {', '.join(missing)}")
    return df[list(columns)].rename(columns=columns).apply(lambda s: s.str.strip())


def _to_number(df: pd.DataFrame, cols, source: str) -> None:
    for col in cols:
        text = df[col]
        values = pd.to_numeric(text.where(text != "", "0"), errors="coerce")
        if values.isna().any():
            bad = text[values.isna()].head(3).tolist()
            raise InputError(f"{source}: non-numeric value(s) in '{col}': {bad}")
        df[col] = values.astype(float)


# ---------------------------------------------------------------------------
# Loaders
# ---------------------------------------------------------------------------

def load_holdings(year: int) -> tuple[pd.DataFrame, Path]:
    path = report_path("investment-holdings-report", year)
    df = _read_csv(path, HOLDINGS_COLUMNS)
    _to_number(df, [c for c in HOLDINGS_COLUMNS.values() if c not in HOLDINGS_TEXT], path.name)

    flag = df["broker_fif_flag"].str.lower()
    if not flag.isin(["true", "false"]).all():
        raise InputError(f"{path.name}: unexpected 'Is FIF' value(s): "
                         f"{sorted(set(df.loc[~flag.isin(['true', 'false']), 'broker_fif_flag']))}")
    df["broker_fif_flag"] = flag == "true"
    df["currency"] = df["currency"].str.upper()

    dupes = df.duplicated(["ticker", "market", "portfolio"], keep=False)
    if dupes.any():
        raise InputError(f"{path.name}: more than one row for {sorted(set(df.loc[dupes, 'ticker']))}")
    return df, path


def load_trades(year: int) -> tuple[pd.DataFrame, Path]:
    path = report_path("transaction-report", year)
    df = _read_csv(path, TRADE_COLUMNS)
    _to_number(df, TRADE_NUMERIC, path.name)

    # Trade dates are UTC ('2025-04-01 23:00:00 (UTC)'); the NZ calendar date
    # decides both the tax year and the exchange rate date.
    ts = pd.to_datetime(df["trade_date_raw"].str.replace(r"\s*\(UTC\)$", "", regex=True),
                        errors="coerce", utc=True, format="mixed")
    if ts.isna().any():
        raise InputError(f"{path.name}: unparseable trade date(s): "
                         f"{df.loc[ts.isna(), 'trade_date_raw'].head(3).tolist()}")
    df["timestamp_utc"] = ts
    df["date_nz"] = ts.dt.tz_convert(NZ_TZ).dt.normalize().dt.tz_localize(None)

    df["side"] = df["side"].str.upper()
    df["currency"] = df["currency"].str.upper()
    if not df["side"].isin(["BUY", "SELL"]).all():
        raise InputError(f"{path.name}: unrecognised transaction type(s) "
                         f"{sorted(set(df.loc[~df['side'].isin(['BUY', 'SELL']), 'side']))}")
    if df["trade_id"].duplicated().any():
        raise InputError(f"{path.name}: duplicate Trade IDs {df.loc[df['trade_id'].duplicated(), 'trade_id'].tolist()}")

    start, end = pd.Timestamp(year - 1, 4, 1), pd.Timestamp(year, 3, 31)
    outside = ~df["date_nz"].between(start, end)
    if outside.any():
        raise InputError(f"{path.name}: {outside.sum()} trade(s) dated outside the tax year (NZ time).")

    df = df.drop(columns="trade_date_raw").sort_values("timestamp_utc", kind="stable")
    return df.reset_index(drop=True), path


def name_sources() -> list[Path]:
    """The reports _known_names reads, for the provenance record."""
    return sorted(SHARESIES_DIR.glob("investment-holdings-report_*.csv")) + sorted(
        SHARESIES_DIR.glob("transaction-report_*.csv"))


def _known_names() -> pd.DataFrame:
    """Every (name, ticker, market, portfolio) used in any holdings or trade report on disk.

    Sharesies doesn't name an investment consistently across its reports
    (e.g. 'Vanguard 500 Index Fund;ETF' vs 'Vanguard S&P 500 ETF'), so the
    wallet's names are matched against all of them.
    """
    frames = []
    for f in name_sources():
        cols = (["Investment name", "Investment ticker symbol", "Exchange", "Portfolio"]
                if f.name.startswith("investment-holdings") else
                ["Instrument name", "Instrument code", "Market code", "Portfolio"])
        frames.append(pd.read_csv(f, dtype=str, keep_default_na=False)[cols].set_axis(
            ["name", "ticker", "market", "portfolio"], axis=1))
    return pd.concat(frames).apply(lambda c: c.str.strip()).drop_duplicates()


def load_payments(year: int, holdings: pd.DataFrame) -> tuple[pd.DataFrame, Path | None, list[str]]:
    """Dated dividend payments from the wallet report, matched to holdings by name.

    Wallet times are NZ local (a buy order appears ~25 min before the UTC
    trade time). Older payments described only as 'Dividend' can't be
    attributed to a holding and are left out.
    """
    columns = ["date_nz", "ticker", "market", "portfolio", "currency", "net"]
    path = report_path("wallet_report", year)
    if not path.exists():
        return pd.DataFrame(columns=columns), None, [
            f"No wallet report for {year}: dividends converted at the year's average rate."]

    df = _read_csv(path, WALLET_COLUMNS)
    df = df[df["type"] == "Dividend"].copy()
    _to_number(df, ["net"], path.name)
    df["date_nz"] = pd.to_datetime(df["date_raw"], errors="coerce").dt.normalize()
    if df["date_nz"].isna().any():
        raise InputError(f"{path.name}: unparseable date(s) {df.loc[df['date_nz'].isna(), 'date_raw'].head(3).tolist()}")
    df["currency"] = df["currency"].str.upper()

    checks = []
    unnamed = ~df["description"].str.startswith(DIVIDEND_PREFIX)
    if unnamed.any():
        checks.append(f"{unnamed.sum()} wallet dividend(s) don't name the investment; those holdings use the "
                      "year's average rate.")
    df = df[~unnamed]
    df["name"] = df["description"].str.removeprefix(DIVIDEND_PREFIX)

    key = ["ticker", "market", "portfolio"]
    by_name = _known_names().drop_duplicates("name", keep=False).set_index("name")[key]
    df = df.join(by_name, on="name")
    held = set(holdings[key].itertuples(index=False, name=None))
    df.loc[[k not in held for k in df[key].itertuples(index=False, name=None)], key] = None
    for name in sorted(set(df.loc[df["ticker"].isna(), "name"])):
        checks.append(f"Wallet dividend from '{name}' doesn't match exactly one holding; left out.")
    return df.dropna(subset=["ticker"])[columns].reset_index(drop=True), path, checks


# ---------------------------------------------------------------------------
# Consistency checks (reported, not fatal)
# ---------------------------------------------------------------------------

def _check(holdings: pd.DataFrame, trades: pd.DataFrame) -> list[str]:
    checks = []

    # Trades without a holdings row would silently vanish from the calculation.
    keys = set(zip(holdings["ticker"], holdings["market"], holdings["portfolio"]))
    for _, t in trades.iterrows():
        if (t["ticker"], t["market"], t["portfolio"]) not in keys:
            checks.append(f"Trade {t['trade_id']} ({t['ticker']} {t['side']} {t['date_nz']:%d %b %Y}) "
                          "has no matching holdings row.")

    # Reported amount should equal quantity x price (before brokerage).
    off = (trades["amount"] - trades["quantity"] * trades["price"]).abs() > 0.01
    for _, t in trades[off].iterrows():
        checks.append(f"Trade {t['trade_id']} ({t['ticker']}): amount {t['amount']:.2f} differs from "
                      f"quantity x price {t['quantity'] * t['price']:.2f}.")

    # Units: opening + trades + corporate actions + split adjustment = closing.
    # A split adjustment isn't signed consistently by Sharesies, so try both signs.
    base = (holdings["open_units"] + holdings["units_bought"] - holdings["units_sold"]
            + holdings["units_ca_in"] - holdings["units_ca_out"])
    fits = ((base - holdings["close_units"]).abs() < UNIT_TOLERANCE) | \
           ((base + holdings["units_split_adj"] - holdings["close_units"]).abs() < UNIT_TOLERANCE) | \
           ((base - holdings["units_split_adj"] - holdings["close_units"]).abs() < UNIT_TOLERANCE)
    for _, h in holdings[~fits].iterrows():
        checks.append(f"{h['ticker']}: units don't reconcile (opening {h['open_units']:.6f} + bought "
                      f"{h['units_bought']:.6f} - sold {h['units_sold']:.6f} +/- corporate actions != closing "
                      f"{h['close_units']:.6f}) - likely an unreported corporate action or transfer.")

    # Trade units should match the report's purchase/sale counts.
    traded = trades.groupby(["ticker", "market", "portfolio", "side"])["quantity"].sum()
    for _, h in holdings.iterrows():
        key = (h["ticker"], h["market"], h["portfolio"])
        for side, col in (("BUY", "units_bought"), ("SELL", "units_sold")):
            if abs(traded.get(key + (side,), 0.0) - h[col]) > UNIT_TOLERANCE:
                checks.append(f"{h['ticker']}: {side.lower()} trades total {traded.get(key + (side,), 0.0):.6f} "
                              f"units but the holdings report says {h[col]:.6f}.")
    return checks


def load_year(year: int) -> BrokerYear:
    holdings, h_path = load_holdings(year)
    trades, t_path = load_trades(year)
    payments, w_path, w_checks = load_payments(year, holdings)
    sources = [h_path, t_path] + ([w_path] if w_path else [])
    return BrokerYear(year, holdings, trades, payments, sources, _check(holdings, trades) + w_checks)
