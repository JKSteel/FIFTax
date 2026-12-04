"""Convert trades to NZD cash flows."""

import pandas as pd

from .rates import RbnzRates


def build_ledger(trades: pd.DataFrame, holdings: pd.DataFrame, rates: RbnzRates) -> pd.DataFrame:
    """Each trade at the RBNZ rate on its NZ trade date.

    net_nzd is the cash actually paid or received: buys cost amount + fee,
    sells return amount - fee. is_fif follows the matching holdings row.
    """
    ledger = trades.copy()
    ledger["rate"] = [rates.on(d, c) for d, c in zip(ledger["date_nz"], ledger["currency"])]
    sign = ledger["side"].map({"BUY": 1.0, "SELL": -1.0})
    ledger["net_local"] = ledger["amount"] + sign * ledger["fee"]
    ledger["net_nzd"] = ledger["net_local"] / ledger["rate"]

    fif_keys = set(holdings.loc[holdings["is_fif"], ["ticker", "market", "portfolio"]]
                   .itertuples(index=False, name=None))
    # Explicit bool dtype: an empty object column would be read as column labels when filtering.
    ledger["is_fif"] = pd.Series([k in fif_keys for k in
                                  zip(ledger["ticker"], ledger["market"], ledger["portfolio"])],
                                 index=ledger.index, dtype=bool)
    return ledger
