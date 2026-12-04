# To do

This file is in the public repo, so keep portfolio figures out of it.

## Still needed

- **IBKR loader.** Add `fif/ibkr.py` that produces the same holdings and trades tables as `fif/sharesies.py` (see its docstring). Then combine brokers in step 1 of `fif_tax.py`, which will replace most uses of `--other-fif-cost`.
- **Dated dividends.** Sharesies gives annual totals only, so dividends and withholding are converted at the year's average rate. A source with payment dates would allow actual-date conversion (EX 57 consistency).
- **Dividend currency for US-domiciled ASX ETFs.** Confirm from distribution statements whether Sharesies reports these dividends in USD or AUD. They are currently converted as the holding's currency (AUD).
- **Withholding above the treaty rate.** Find out why US-domiciled ASX ETFs show about 30% US withholding (W-8BEN / treaty rate on CDIs) and whether the excess can be reclaimed.
- **Corporate actions.** Shares received in a spin-off have no cost, so they're missing from the threshold cost, the quick sale and the CV cost. Add per-security cost inputs (e.g. from the issuer's Form 8937 allocation) when one matters.
- **NZ RWT.** Check each year that myIR prefill includes the RWT deducted on foreign dividends, so it is claimed once.
- **Tax brackets.** Add each new year to `TAX_BRACKETS` in `fif/config.py`. Check that the $50,000 threshold is still the rule (a 2026 bill proposes changes).
- **Re-check ASX exemptions every year** with IRD's tool and update `data/classifications.csv`.
- **Tests.** Turn the checks done so far into regression tests:
  - the two-holding quick sale (expected $100)
  - the IR461 p15 quick-sale example (expected $2,200)
  - a FIF with zero income and withholding (credit 0)
  - a year below the threshold
  - an empty year

## Uncertain in the implementation

- **Quick-sale comparison.** The code takes the lesser of the *summed* peak holding amounts and the *summed* gains across the portfolio. IR461 only shows a single-FIF example. Not verified against the text of EX 52(6)–(14), because legislation.govt.nz couldn't be read. A per-FIF comparison gives a different result when one FIF gains and another loses.
- **Quick-sale gain details.** Sales are matched to earlier purchases in the same year, at the year's average purchase cost (IR461 example). Dividends earned on the quick-sold shares aren't included. A strict last-in-first-out parcel match could differ.
- **Quick-sale share of FIF income.** For the credit cap, the adjustment is split across FIFs in proportion to their peak holding amounts. This is a convention, not taken from the Act.
- **Foreign tax credit.** Each holding is treated as its own income segment, capped at the average tax rate times that holding's income (IS 21/09). LJ 5's overall adjustment isn't modelled.
- **15% treaty cap.** Withholding above 15% of the dividend is treated as not creditable. This is right for US, Australian, Japanese and Dutch treaty rates. A country with no treaty or a different rate would need its own rate.
- **All withholding columns count as creditable.** This assumes Sharesies' US, AU and "foreign" withholding is always deducted from your own distribution. Tax paid inside a fund isn't creditable; no fund here currently shows any.
- **Threshold cost.** Average cost is used for sales, brokerage is included, exchange rates are from the trade date, and no cost is added for corporate-action shares. It only covers history from the earliest report on disk.
- **FDR opening value.** Uses the 1 April rate, which matches the filed 2026 return. Under CV the opening value uses the prior 31 March rate (EX 51). An argument could be made for 31 March under FDR too.
- **Average tax rate for the credit cap.** Uses ordinary income tax brackets on other income plus overseas income. It ignores ACC levies, tax credits and losses.
