# NZ FIF Tax Calculator

Works out foreign investment fund (FIF) income for a NZ individual's tax
return from Sharesies annual reports, under both the FDR and CV methods, and
writes an Excel workbook of the workings for your records.

Not tax advice: check the workbook's *Checks* sheet and your own records
before filing.

## What it does

`fif_tax.py` runs these steps for one tax year (1 April – 31 March). Each
step lives in its own module under `fif/`.

| Step | Module | What happens |
| --- | --- | --- |
| 1. Load | `sharesies.py`, `rates.py` | Reads the broker reports for this and all earlier years, the dated dividend payments from the wallet report, and RBNZ daily rates. Validates and cross-checks them (units reconcile, trades match holdings, no duplicate trades). |
| 2. Classify | `classify.py` | Decides which holdings are FIF interests: the broker's flag, overridden by your own decisions in `data/classifications.csv`. |
| 3. Threshold | `threshold.py` | Rebuilds the cost of your FIF interests from the full trade history, removing sold parcels first in first out (EX 68(2)). FIF rules apply if it was over $50,000 at any time in the year. |
| 4. Value | `ledger.py`, `methods.py` | Converts trades, values, dividends and withholding to NZD. |
| 5. FDR | `methods.py` | 5% of opening value, plus a quick sale adjustment for shares bought and sold in the same year (EX 52(6)–(14): portfolio totals, LIFO, dividends while held). A security held in several portfolios is pooled. |
| 6. CV | `methods.py` | (closing + sales + dividends) − (opening + purchases), floored at zero. |
| 7. Choose | `fif_tax.py` | Over the threshold: the lower of FDR and CV. Under it: FIF rules don't apply and the foreign dividends are the taxable income. |
| 8. Tax | `tax.py` | Foreign tax credit, capped per holding at your average tax rate × that holding's income (after any CV losses on other FIFs, LJ 5) and at the 15% treaty rate. NZ RWT the broker already deducted is shown separately. |
| Output | `report.py` | Terminal summary plus a workbook with these sheets: Summary, Valuations, Income and credits, Quick sales, Dividends, Threshold, Ledger, Checks, Provenance. |

Exchange rates: FDR opening values at the 1 April rate, CV opening values at
the previous 31 March rate, closing values at 31 March, and trades on their
NZ trade date. Dividends and withholding use the rate on each payment date
from the wallet report. Each payment's share of the year's gross dividend is
in proportion to the net cash it paid. A holding whose wallet payments don't
add up to its gross less withholding and RWT falls back to the year's average
rate; this is the case for payments before about December 2023, which don't
name the investment.

Sharesies labels its withholding columns USD and AUD, but the amounts are in
the holding's own currency.

## Inputs (private, not committed)

- `incomeReports/Sharesies/investment-holdings-report_<yyyy>-04-01_<yyyy>-03-31.csv`
- `incomeReports/Sharesies/transaction-report_<yyyy>-04-01_<yyyy>-03-31.csv`
- `incomeReports/Sharesies/wallet_report_<yyyy>-04-01_<yyyy>-03-31.csv` (optional; dividend payment dates)
- `data/hb1-daily.xlsx`: RBNZ B1 daily exchange rates
  ([download](https://www.rbnz.govt.nz/statistics/series/exchange-and-interest-rates/exchange-rates-and-the-trade-weighted-index))
- `data/classifications.csv` (optional): your FIF decisions with evidence, by year:

  ```csv
  ticker,market,from_year,to_year,fif,note
  ABC,ASX,2026,2026,false,IRD ASX exemption tool: exempt for 2025-26
  ```

  Blank years are open-ended. Check ASX shares each year with IRD's
  [exemption tool](https://www.ird.govt.nz/fif-australia-tool); IRD publishes
  no downloadable list.

## Usage

There is one command, `fif_tax.py`. Run it from the repo folder with the venv's Python:

```powershell
.\venv\Scripts\python.exe fif_tax.py [options]
```

### Common commands

```powershell
# Calculate a year (writes tax/FIF_calculation_2025-2026.xlsx)
.\venv\Scripts\python.exe fif_tax.py --year 2026 --other-income 85000

# Trial run that leaves tax/ untouched
.\venv\Scripts\python.exe fif_tax.py --year 2026 --other-income 85000 --output-dir scratch

# Recalculate and replace the workbook already in tax/
.\venv\Scripts\python.exe fif_tax.py --year 2026 --other-income 85000 --overwrite

# Include FIF shares held at another broker in the $50k threshold test
.\venv\Scripts\python.exe fif_tax.py --year 2027 --other-income 85000 --other-fif-cost 30000

# Opt in to the FIF rules for a year below the threshold
.\venv\Scripts\python.exe fif_tax.py --year 2025 --other-income 85000 --regime fif

# Interactive: latest year, prompts for other income
.\venv\Scripts\python.exe fif_tax.py

# List the options
.\venv\Scripts\python.exe fif_tax.py --help
```

### Options

| Option | Value | Default | Meaning |
| --- | --- | --- | --- |
| `--year` | year, e.g. `2026` | latest year with reports | Tax year ending 31 March of that year, so `2026` is 1 April 2025 – 31 March 2026. |
| `--other-income` | NZD amount | prompted for | All your other taxable income for the year (salary, interest, etc.). It sets the tax rate and the cap on foreign tax credits. FIF income itself doesn't depend on it. |
| `--other-fif-cost` | NZD amount | `0` | Peak cost of FIF interests held outside these reports (other brokers). It's added to the rebuilt cost for the $50,000 test. |
| `--regime` | `auto`, `fif`, `exempt` | `auto` | `auto` applies the FIF rules only if the $50,000 threshold was crossed. `fif` opts in below the threshold. `exempt` forces the non-FIF treatment, where foreign dividends are the income; it warns if the rebuilt cost was over the threshold. |
| `--output-dir` | folder | `tax` | Where to write the workbook. Created if it doesn't exist. |
| `--overwrite` | none | off | Replace an existing workbook. Without it the run stops rather than overwrite, so a filed version is safe. |

### Inputs read

| File | Needed | Used for |
| --- | --- | --- |
| Holdings and transaction reports for the chosen year | Yes | Everything. The run stops if either is missing. |
| Reports for every earlier year | For the threshold | Rebuilding the cost of your FIF interests from your first trade onwards. A missing year, or a missing report within a year, shows up as a warning on the Checks sheet. |
| Wallet report for the chosen year | No | Dividend payment dates, used for exchange rates and quick-sale dividends. Without it, dividends use the year's average rate. |
| `data/hb1-daily.xlsx` | Yes | Exchange rates. It must cover the year up to 31 March. |
| `data/classifications.csv` | No | Your FIF decisions, which override the broker's flag. |

### Output

**Terminal:** a summary with the regime and threshold, values in NZD, FDR and CV income, the method used, IR3 box 17A/17B figures, tax, credits and NZ RWT, and the list of items to review.

**Workbook** `FIF_calculation_<yyyy>-<yyyy>.xlsx`:

| Sheet | Contents |
| --- | --- |
| Summary | The terminal figures, plus the assumptions used. |
| Valuations | One row per FIF holding: opening value (at the 1 April and prior 31 March rates), closing value, purchases, sales, dividends (and whether they were converted at payment dates or the year average), and its FDR and CV amounts. |
| Income and credits | One row per holding with overseas income: income under the chosen method, dividends, foreign withholding, creditable withholding, credit allowed, NZ RWT. |
| Quick sales | For each FIF bought and sold in the year: peak holding amount, quick-sold units (LIFO), proceeds, dividends while held, and gain. |
| Dividends | Each dated dividend payment: net cash, exchange rate, and its share of the gross dividend and withholding in NZD. |
| Threshold | The running total cost of your FIF interests through the year. |
| Ledger | Every trade with its exchange rate and NZD cash flow, flagged as FIF or not. |
| Checks | Anything that needs a human look: unreconciled units, corporate actions, withholding above the treaty rate, dividends that couldn't be dated, missing history. |
| Provenance | Code version, run time, and hashes of every input file read: rates, classifications, and all broker reports (earlier years feed the threshold and name matching). |

**Errors:** missing or malformed inputs stop the run with `ERROR: ...` and exit code 1. Nothing is written in that case.

## Setup

Requires [uv](https://docs.astral.sh/uv/).

```powershell
uv venv venv --python 3.12
uv pip install --python venv\Scripts\python.exe -r requirements.txt
```
