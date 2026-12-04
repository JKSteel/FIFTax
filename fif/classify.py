"""Decide which holdings are FIF interests in a given year.

Default: the broker's 'Is FIF' flag. Your own decisions, with the evidence
for them, go in data/classifications.csv and override the flag:

    ticker,market,from_year,to_year,fif,note
    ABC,ASX,2026,2026,false,IRD ASX exemption tool: exempt for 2025-26

Blank from_year/to_year mean open-ended. 'fif' is true or false.
"""

import pandas as pd

from .config import CLASSIFICATIONS_FILE, InputError

COLUMNS = ["ticker", "market", "from_year", "to_year", "fif", "note"]


def load_decisions(path=CLASSIFICATIONS_FILE) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=COLUMNS)
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        raise InputError(f"{path.name} is missing column(s): {', '.join(missing)}")
    df = df[COLUMNS].apply(lambda s: s.str.strip())
    if not df["fif"].str.lower().isin(["true", "false"]).all():
        raise InputError(f"{path.name}: 'fif' must be true or false.")
    df["fif"] = df["fif"].str.lower() == "true"
    for col in ("from_year", "to_year"):
        df[col] = pd.to_numeric(df[col].where(df[col] != "", None), errors="raise")
    return df


def classify(holdings: pd.DataFrame, year: int, decisions: pd.DataFrame) -> pd.DataFrame:
    """Add 'is_fif' and 'fif_basis' columns."""
    out = holdings.copy()
    out["is_fif"] = out["broker_fif_flag"]
    out["fif_basis"] = out["broker_fif_flag"].map({True: "Broker flag: FIF", False: "Broker flag: not FIF"})

    in_force = decisions[(decisions["from_year"].isna() | (decisions["from_year"] <= year))
                         & (decisions["to_year"].isna() | (decisions["to_year"] >= year))]
    for _, d in in_force.iterrows():
        rows = (out["ticker"] == d["ticker"]) & (out["market"] == d["market"])
        out.loc[rows, "is_fif"] = d["fif"]
        out.loc[rows, "fif_basis"] = f"Own decision: {'FIF' if d['fif'] else 'not FIF'} - {d['note']}"
    return out
