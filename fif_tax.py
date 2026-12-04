"""
NZ FIF (foreign investment fund) income calculator.

Reads Sharesies annual reports and RBNZ daily exchange rates, then works
through the steps below for one tax year (1 April - 31 March). Every
intermediate table goes into an Excel workbook in tax/ for the records.

    1. Load inputs        broker reports for this and all earlier years, RBNZ rates,
                          dated dividend payments (wallet report)
    2. Classify           which holdings are FIF interests (broker flag + your decisions)
    3. Threshold          do the FIF rules apply? (cost of FIF interests > $50k at any time)
    4. Value              FIF holdings, trades, dividends and withholding in NZD
    5. FDR method         5% of opening value + quick sale adjustment
    6. CV method          (closing + sales + dividends) - (opening + purchases), floored at 0
    7. Choose             FIF regime: lower of FDR and CV; below threshold: dividends instead
    8. Tax and credits    foreign tax credit capped per holding; NZ RWT already deducted

Usage:
    python fif_tax.py --year 2026 --other-income 85000
    python fif_tax.py --help
"""

import argparse
import sys
from dataclasses import dataclass, field

import pandas as pd

from fif import report
from fif.classify import classify, load_decisions
from fif.config import (CLASSIFICATIONS_FILE, OUTPUT_DIR, RBNZ_FILE, TAX_BRACKETS, THRESHOLD_NZD,
                        TREATY_WHT_RATE, InputError)
from fif.ledger import build_ledger
from fif.methods import (MethodResult, QuickSaleResult, add_dividends, cv, dividend_payments, fdr,
                         quick_sales, value_holdings)
from fif.rates import RbnzRates
from fif.sharesies import available_years, load_year, name_sources
from fif.tax import TaxResult, assess, net_segments
from fif.threshold import ThresholdResult, cost_history


@dataclass
class YearResult:
    year: int
    other_income: float
    regime: str                     # "FIF" or "Below threshold"
    regime_reason: str
    threshold: ThresholdResult
    fif: pd.DataFrame               # valued FIF holdings
    ledger: pd.DataFrame
    dividends: pd.DataFrame         # dated dividend payments with gross NZD
    quick_sale: QuickSaleResult
    fdr: MethodResult
    cv: MethodResult
    cv_raw: float
    method: str                     # "FDR", "CV" or "Dividends"
    fif_income: float               # FIF income, or FIF-holding dividends below threshold
    overseas: pd.DataFrame          # every holding producing overseas income, with its credit
    tax: TaxResult
    sources: list
    checks: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.year - 1}-{self.year}"


def run(year: int, other_income: float, other_fif_cost: float = 0.0, regime: str = "auto") -> YearResult:
    if year not in TAX_BRACKETS:
        raise InputError(f"No tax brackets for {year} - add them to TAX_BRACKETS in fif/config.py.")

    # --- 1. Load inputs ---------------------------------------------------
    years = available_years()
    if year not in years:
        raise InputError(f"No Sharesies reports for the year ended 31 March {year}. Found: {list(years)}")
    if years[year]:
        raise InputError(f"Missing for {year}: {', '.join(years[year])}")

    rates = RbnzRates(RBNZ_FILE)
    rates.require_through(pd.Timestamp(year, 3, 31))
    decisions = load_decisions()

    # --- 2. Classify every year up to this one (the threshold needs the history)
    history, checks, sources = {}, [], [rates.path]
    if CLASSIFICATIONS_FILE.exists():
        sources.append(CLASSIFICATIONS_FILE)
    gaps = [y for y in range(min(years), year) if y not in years]
    if gaps:
        checks.append(f"Threshold history has no reports at all for {', '.join(map(str, gaps))}; "
                      "trades in those years are missing from the cost.")
    for y in (y for y in years if y <= year):
        if years[y]:
            checks.append(f"Threshold history skips {y}: missing {', '.join(years[y])}.")
            continue
        data = load_year(y)
        holdings = classify(data.holdings, y, decisions)
        history[y] = (holdings, build_ledger(data.trades, holdings, rates))
        sources += data.sources
        if y == year:
            checks += data.checks
            payments = data.payments
    # Wallet names are matched against every holdings and trade report on disk.
    sources += name_sources()
    holdings, ledger = history[year]
    dated = dividend_payments(holdings, payments, rates)

    # --- 3. Threshold -----------------------------------------------------
    threshold = cost_history(history, year, other_fif_cost)
    checks += threshold.notes
    if regime == "auto":
        regime = "fif" if threshold.fif_applies else "exempt"
        reason = (f"Peak FIF cost ${threshold.total_peak:,.0f} "
                  f"{'exceeded' if threshold.fif_applies else 'stayed within'} ${THRESHOLD_NZD:,}")
    else:
        reason = "Set by --regime"
        if regime == "exempt" and threshold.fif_applies:
            checks.insert(0, f"--regime exempt, but the rebuilt peak FIF cost was ${threshold.total_peak:,.0f} "
                             f"(over ${THRESHOLD_NZD:,}). Don't file this unless that cost is shown to be wrong.")

    # --- 4. Value FIF holdings in NZD ---------------------------------------
    fif = value_holdings(holdings, ledger, dated, rates, year)
    for _, h in fif[(fif["units_ca_in"] > 0) | (fif["units_ca_out"] > 0)].iterrows():
        checks.append(f"{h['ticker']}: corporate action (+{h['units_ca_in']:.6f} / -{h['units_ca_out']:.6f} "
                      "units) - check its cost and treatment by hand.")

    # --- 5. FDR -------------------------------------------------------------
    qs = quick_sales(fif, ledger, dated)
    checks += qs.notes
    fdr_result = fdr(fif, qs)

    # --- 6. CV --------------------------------------------------------------
    cv_result, cv_raw = cv(fif)

    # --- 7. Choose ------------------------------------------------------------
    if regime == "fif":
        method, chosen = ("FDR", fdr_result) if fdr_result.income <= cv_result.income else ("CV", cv_result)
        fif_income = chosen.income
        fif_per_holding = net_segments(chosen.per_fif, fif_income)
    else:
        # Not under the FIF rules: the dividends themselves are the income.
        method = "Dividends"
        fif_income, fif_per_holding = round(fif["dividends_nzd"].sum(), 2), fif["dividends_nzd"]

    # Foreign holdings outside the FIF rules (e.g. exempt ASX companies) still
    # pay taxable foreign dividends.
    other_foreign = add_dividends(holdings[~holdings["is_fif"] & (holdings["currency"] != "NZD")], dated, rates, year)
    overseas = pd.concat([
        fif.assign(treatment=f"FIF ({method})", income_nzd=fif_per_holding),
        other_foreign.assign(treatment="Non-FIF foreign dividends", income_nzd=other_foreign["dividends_nzd"]),
    ], ignore_index=True)

    for _, h in overseas[(overseas["dividend_fx"] == "year average") & (len(payments) > 0)].iterrows():
        checks.append(f"{h['ticker']}: dividends not fully matched to dated wallet payments "
                      f"(net differs by {h['wallet_residual']:.2f} {h['currency']}); year average rate used.")
    mixed = payments.merge(holdings[["ticker", "market", "portfolio", "currency"]],
                           on=["ticker", "market", "portfolio"], suffixes=("", "_holding"))
    for t in sorted(set(mixed.loc[mixed["currency"] != mixed["currency_holding"], "ticker"])):
        checks.append(f"{t}: dividends paid in a different currency from the holding; converted as the holding's.")

    over_treaty = overseas[overseas["foreign_wht_nzd"] > overseas["creditable_wht_nzd"] + 0.005]
    for _, h in over_treaty.iterrows():
        checks.append(f"{h['ticker']}: withholding {h['foreign_wht_nzd']:.2f} NZD is above {TREATY_WHT_RATE:.0%} of "
                      f"dividends; credit limited to {h['creditable_wht_nzd']:.2f}. Check the treaty rate was "
                      "applied (W-8BEN) and reclaim any excess abroad.")

    # --- 8. Tax and credits -------------------------------------------------
    taxable = round(fif_income + other_foreign["dividends_nzd"].sum(), 2)
    tax = assess(overseas["income_nzd"], overseas["creditable_wht_nzd"], overseas["wht_nz_nzd"],
                 taxable, other_income, TAX_BRACKETS[year])
    overseas["credit_nzd"] = tax.credits

    return YearResult(year, other_income, "FIF" if regime == "fif" else "Below threshold", reason,
                      threshold, fif, ledger, dated, qs, fdr_result, cv_result, cv_raw, method, fif_income,
                      overseas, tax, list(dict.fromkeys(sources)), list(dict.fromkeys(checks)))


def main() -> None:
    parser = argparse.ArgumentParser(description="NZ FIF income calculator (FDR and CV methods).")
    parser.add_argument("--year", type=int, help="Tax year ending 31 March, e.g. 2026. Default: latest.")
    parser.add_argument("--other-income", type=float,
                        help="All other taxable income for the year in NZD (salary etc.).")
    parser.add_argument("--other-fif-cost", type=float, default=0.0,
                        help="Peak NZD cost of FIF interests held outside these reports (other brokers).")
    parser.add_argument("--regime", choices=["auto", "fif", "exempt"], default="auto",
                        help="auto: decide from the $50k threshold. fif: opt in below it. exempt: force off.")
    parser.add_argument("--output-dir", default=str(OUTPUT_DIR), help="Where to write the workbook.")
    parser.add_argument("--overwrite", action="store_true", help="Replace an existing workbook.")
    args = parser.parse_args()

    try:
        year = args.year or max(available_years(), default=None)
        if year is None:
            raise InputError("No Sharesies reports found in incomeReports/Sharesies/.")
        other_income = args.other_income
        if other_income is None:
            other_income = float(input("Other taxable income for the year (NZD): $").replace(",", "").strip())
        if other_income < 0:
            raise InputError("Other income cannot be negative.")

        result = run(year, other_income, args.other_fif_cost, args.regime)
        report.print_summary(result)
        path = report.write_workbook(result, args.output_dir, args.overwrite)
        print(f"\n  Workbook saved: {path}\n")
    except (InputError, ValueError) as e:
        print(f"\nERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
