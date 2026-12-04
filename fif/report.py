"""Terminal summary and Excel workbook."""

import hashlib
import subprocess
from pathlib import Path

import pandas as pd

from .config import BASE_DIR, THRESHOLD_NZD, InputError


def _summary_rows(r) -> list[tuple[str, object]]:
    t, f = r.tax, r.fif
    rows = [
        ("Tax year", f"1 April {r.year - 1} - 31 March {r.year}"),
        ("Regime", f"{r.regime} ({r.regime_reason})"),
        ("Peak FIF cost, these reports (NZD)", round(r.threshold.peak_cost, 2)),
        ("Peak FIF cost, held elsewhere (NZD, entered)", round(r.threshold.other_cost, 2)),
        ("", ""),
        ("FIF opening value, 1 April rate (NZD)", round(f["open_fdr_nzd"].sum(), 2)),
        ("FIF opening value, prior 31 March rate (NZD)", round(f["open_cv_nzd"].sum(), 2)),
        ("FIF closing value (NZD)", round(f["close_nzd"].sum(), 2)),
        ("Purchases incl. fees (NZD)", round(f["purchases_nzd"].sum(), 2)),
        ("Sales net of fees (NZD)", round(f["sales_nzd"].sum(), 2)),
        ("FIF dividends, gross (NZD)", round(f["dividends_nzd"].sum(), 2)),
        ("", ""),
        ("FDR: 5% of opening value", round(r.fdr.income - r.quick_sale.adjustment, 2)),
        ("FDR: quick sale adjustment", r.quick_sale.adjustment),
        ("FDR income", r.fdr.income),
        ("CV income (raw)", round(r.cv_raw, 2)),
        ("CV income (floored at 0)", r.cv.income),
        ("Method used", r.method),
        ("FIF income" if r.regime == "FIF" else "FIF-holding dividends (taxable instead)", r.fif_income),
        ("Non-FIF foreign dividends", round(t.taxable - r.fif_income, 2)),
        ("", ""),
        ("IR3 overseas income (box 17B, this broker)", t.taxable),
        ("IR3 overseas tax paid (box 17A, allowed credit)", t.credit),
        ("Other taxable income entered", round(r.other_income, 2)),
        ("Average tax rate on total income", f"{t.average_rate:.2%}"),
        ("Extra NZ tax from the overseas income", t.extra_tax),
        ("Less foreign tax credit", -t.credit),
        ("Less NZ RWT already deducted on these dividends", -t.nz_rwt),
        ("Net tax still to pay (negative = refund)", t.net_tax),
        ("", ""),
        ("Assumptions", ""),
        ("FX", "RBNZ B1 daily; weekends/holidays take the previous business day"),
        ("Opening value", "FDR at 1 April rate; CV at previous 31 March rate"),
        ("Trades", "Rate on NZ trade date; buys incl. fee, sales net of fee"),
        ("Dividends / withholding", "Rate on each payment date (wallet report), gross allocated pro rata to "
                                    "net cash; year average rate where payments can't be dated"),
        ("Foreign tax credit", "Per holding: min(withholding up to 15% of dividends, average rate x that holding's income)"),
        ("NZ RWT", "Normally prefilled in myIR from the broker; claim it once"),
    ]
    return rows


def print_summary(r) -> None:
    w = 70
    print("\n" + "=" * w)
    print(f"  NZ FIF INCOME - YEAR ENDED 31 MARCH {r.year}")
    print("=" * w)
    for item, value in _summary_rows(r):
        if item == "Assumptions":
            break
        if item == "":
            print("-" * w)
        elif isinstance(value, float):
            print(f"  {item:<50}{value:>16,.2f}")
        else:
            print(f"  {item:<50}{value!s:>16}" if len(str(value)) <= 16 else f"  {item}: {value}")
    print("=" * w)
    if r.regime != "FIF":
        print(f"  Below the ${THRESHOLD_NZD:,} threshold: the FIF rules don't apply unless you opt in")
        print("  (--regime fif). The foreign dividends are the taxable income instead.")
    if r.checks:
        print(f"  {len(r.checks)} item(s) to review - see the 'Checks' sheet:")
        for c in r.checks:
            print(f"   - {c}")


def _provenance(r) -> pd.DataFrame:
    def git(*args) -> str:
        try:
            return subprocess.run(["git", *args], cwd=BASE_DIR, capture_output=True, text=True,
                                  check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return "unknown"

    dirty = " (uncommitted changes)" if git("status", "--porcelain", "--", "fif", "fif_tax.py") else ""
    rows = [("Code version", git("rev-parse", "--short", "HEAD") + dirty),
            ("Run at", pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"))]
    for p in r.sources:
        rows.append((Path(p).name, "sha256 " + hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]))
    return pd.DataFrame(rows, columns=["Item", "Value"])


def write_workbook(r, output_dir, overwrite: bool = False) -> Path:
    out = Path(output_dir) / f"FIF_calculation_{r.label}.xlsx"
    if out.exists() and not overwrite:
        raise InputError(f"{out} already exists (it may be the filed version). "
                         "Use --output-dir for a scratch run, or --overwrite to replace it.")
    out.parent.mkdir(parents=True, exist_ok=True)

    valuations = r.fif[[
        "ticker", "name", "market", "currency", "fif_basis",
        "open_value", "open_fdr_nzd", "open_cv_nzd", "close_value", "close_nzd",
        "purchases_nzd", "sales_nzd", "dividends_nzd", "dividend_fx",
    ]].assign(fdr_nzd=r.fdr.per_fif, cv_contribution_nzd=r.cv.per_fif)

    credits = r.overseas[[
        "ticker", "treatment", "income_nzd", "dividends_nzd", "foreign_wht_nzd",
        "creditable_wht_nzd", "credit_nzd", "wht_nz_nzd",
    ]].rename(columns={"wht_nz_nzd": "nz_rwt_nzd"})

    quick = r.quick_sale.detail if not r.quick_sale.detail.empty else pd.DataFrame(
        {"Quick sales": ["No FIF was both bought and sold this year."]})

    ledger = r.ledger[["date_nz", "ticker", "name", "market", "side", "quantity", "price", "currency",
                       "amount", "fee", "rate", "net_nzd", "is_fif", "trade_id"]]

    checks = pd.DataFrame({"Item to review": r.checks or ["None"]})

    sheets = {
        "Summary": pd.DataFrame(_summary_rows(r), columns=["Item", "Value"]),
        "Valuations": valuations,
        "Income and credits": credits,
        "Quick sales": quick,
        "Dividends": r.dividends if not r.dividends.empty else pd.DataFrame(
            {"Dividends": ["No dated dividend payments (no wallet report, or none named)."]}),
        "Threshold": r.threshold.events,
        "Ledger": ledger,
        "Checks": checks,
        "Provenance": _provenance(r),
    }
    with pd.ExcelWriter(out, engine="openpyxl", datetime_format="yyyy-mm-dd") as writer:
        for name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=name, index=False)
            ws = writer.sheets[name]
            for i, col in enumerate(frame.columns, 1):  # readable column widths
                longest = max([len(str(col))] + [len(str(v)) for v in frame[col]])
                ws.column_dimensions[ws.cell(1, i).column_letter].width = min(longest + 2, 60)
    return out
