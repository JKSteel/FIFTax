"""RBNZ B1 daily exchange rates."""

import re
import warnings
from pathlib import Path

import pandas as pd

from .config import InputError

RBNZ_URL = ("https://www.rbnz.govt.nz/statistics/series/exchange-and-interest-rates/"
            "exchange-rates-and-the-trade-weighted-index")


class RbnzRates:
    """Daily NZD/XXX rates (1 NZD buys X foreign units), so NZD = foreign / rate.

    Weekends and holidays take the preceding business day's rate.
    """

    def __init__(self, path: Path):
        if not path.exists():
            raise InputError(f"RBNZ rate file not found: {path}\nDownload 'B1 Daily' from {RBNZ_URL}")

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # openpyxl style warning on RBNZ files
            try:
                raw = pd.read_excel(path, sheet_name="Data", header=None)
            except ValueError:
                raise InputError(f"No 'Data' sheet in {path.name} - is this the B1 Daily workbook?")

        # The sheet has metadata rows; 'Unit' labels each column (NZD/USD, ...)
        # and observations start after 'Series Id'.
        first_col = raw.iloc[:, 0].astype(str).str.strip()
        unit_rows = raw.index[first_col == "Unit"]
        series_rows = raw.index[first_col == "Series Id"]
        if len(unit_rows) == 0:
            raise InputError(f"No 'Unit' metadata row in {path.name}.")
        units = raw.iloc[unit_rows[0]].astype(str).str.strip()
        data_start = (series_rows[0] if len(series_rows) else unit_rows[0]) + 1

        rate_cols = {m.group(1): col for col, u in units.items()
                     if (m := re.fullmatch(r"NZD/(\w{3})", u))}
        data = raw.iloc[data_start:]
        dates = pd.to_datetime(data.iloc[:, 0], errors="coerce")
        rates = data[list(rate_cols.values())].apply(pd.to_numeric, errors="coerce")
        rates.columns = list(rate_cols)
        rates.index = pd.DatetimeIndex(dates)
        rates = rates[dates.notna().to_numpy()].sort_index()

        full_index = pd.date_range(rates.index.min(), rates.index.max(), freq="D")
        self.daily = rates.reindex(full_index).ffill()
        self.first, self.last = full_index[0], full_index[-1]
        self.path = path

    def require_through(self, date: pd.Timestamp) -> None:
        if self.last < date:
            raise InputError(f"RBNZ rates end {self.last:%d %b %Y} but {date:%d %b %Y} is needed.\n"
                             f"Download the current 'B1 Daily' file from {RBNZ_URL}")

    def _series(self, currency: str) -> pd.Series:
        if currency not in self.daily.columns:
            raise InputError(f"Currency '{currency}' is not in the RBNZ B1 file.")
        return self.daily[currency]

    def on(self, date: pd.Timestamp, currency: str) -> float:
        """Rate on a calendar date. NZD returns 1."""
        currency = currency.upper()
        if currency == "NZD":
            return 1.0
        if not (self.first <= date <= self.last):
            raise InputError(f"No RBNZ rate for {date:%d %b %Y} "
                             f"(file covers {self.first:%d %b %Y} to {self.last:%d %b %Y}).")
        value = self._series(currency).at[date]
        if pd.isna(value):
            raise InputError(f"RBNZ {currency} rate missing on {date:%d %b %Y}.")
        return float(value)

    def average(self, start: pd.Timestamp, end: pd.Timestamp, currency: str) -> float:
        """Mean of daily (forward-filled) rates over [start, end]."""
        currency = currency.upper()
        if currency == "NZD":
            return 1.0
        return float(self._series(currency).loc[start:end].mean())
