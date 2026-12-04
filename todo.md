# To do

This file is in the public repo, so keep portfolio figures out of it.

## Still needed

- **IBKR loader.** Add `fif/ibkr.py` that produces the same holdings and trades tables as `fif/sharesies.py` (see its docstring). Then combine brokers in step 1 of `fif_tax.py`, which will replace most uses of `--other-fif-cost`.
- **Withholding above the treaty rate.** US-domiciled ASX ETFs show 27–30% US withholding, against a 15% treaty rate. Wallet net payments confirm the rate is real, not a currency mix-up. Ask the broker whether the treaty rate (W-8BEN) can be applied to these CDIs, and whether the excess can be reclaimed.
- **Corporate actions.** Shares received in a spin-off are a new FIF interest acquired for no expenditure. Their sale is a quick sale with a zero peak holding amount, but their gain should count towards the total gain whenever another FIF has a quick sale in the same year; this is not yet modelled. They also have no cost in the threshold test or in CV. Add per-security cost inputs (e.g. from the issuer's Form 8937 allocation) when one matters.
- **Share reorganisations (EX 54).** A split or consolidation in a quick-sale year should switch the peak differential and average cost to "equivalent shareholdings" (EX 54(3)–(5)). This needs the date and ratio of each reorganisation, which Sharesies doesn't report (only an annual unit adjustment), so it is flagged for manual review. YA 1: a share reorganisation is an action of the FIF that increases or reduces existing holders' interests in that same FIF *other than for consideration* (splits, consolidations, bonus issues). A spin-off of a different company's shares is not one.
- **NZ RWT.** Check each year that myIR prefill includes the RWT deducted on foreign dividends, so it is claimed once.
- **Tax brackets.** Add each new year to `TAX_BRACKETS` in `fif/config.py`. Check that the $50,000 threshold is still the rule (a 2026 bill proposes changes).
- **Re-check ASX exemptions every year** with IRD's tool and update `data/classifications.csv`.
- **Tests.** Turn the checks done so far into regression tests:
  - the two-holding quick sale (expected $100)
  - the IR461 p15 quick-sale example (expected $2,200)
  - a dividend paid while quick-sold shares were held (counted) and one paid after the sale (not counted)
  - LIFO matching against an opening holding
  - a FIF with zero income and withholding (credit 0)
  - a year below the threshold
  - an empty year

## Uncertain in the implementation

- **Dividend dates.** The wallet's payment date stands in for the ex-dividend date, which isn't reported. This matters only for quick sales, where a parcel bought or sold between ex-date and payment date gets the wrong treatment.
- **Gross per payment.** The wallet shows net cash only. Each payment takes its share of the annual gross and withholding in proportion to its net amount, which assumes a steady withholding rate through the year.
- **Matching wallet payments to holdings.** Matching is by investment name, across every report on disk, because Sharesies names an investment differently from one report to another. Older payments that don't name the investment fall back to the year's average rate.
- **Quick-sale dividends per unit.** Dividends are spread over the units held the day before payment. Those unit counts come from trades only, so corporate actions are ignored.
- **Quick-sale share of FIF income.** For the credit cap, the adjustment is split across FIFs in proportion to their peak holding amounts. This is a convention, not taken from the Act.
- **Foreign tax credit.** Each holding is treated as its own income segment, capped at the average tax rate times that holding's income (IS 21/09). LJ 5's overall adjustment isn't modelled.
- **15% treaty cap.** Withholding above 15% of the dividend is treated as not creditable. This is right for US, Australian, Japanese and Dutch treaty rates. A country with no treaty or a different rate would need its own rate.
- **All withholding columns count as creditable.** This assumes Sharesies' US, AU and "foreign" withholding is always deducted from your own distribution. Tax paid inside a fund isn't creditable; no fund here currently shows any.
- **Threshold cost.** Average cost is used for sales, brokerage is included, exchange rates are from the trade date, and no cost is added for corporate-action shares. It only covers history from the earliest report on disk.
- **FDR opening value.** Uses the 1 April rate, which matches the filed 2026 return. Under CV the opening value uses the prior 31 March rate (EX 51). An argument could be made for 31 March under FDR too.
- **Average tax rate for the credit cap.** Uses ordinary income tax brackets on other income plus overseas income. It ignores ACC levies, tax credits and losses.

## Not applicable (for now)

- **EX 55 deemed rate of return** and **EX 56 cost method.** These apply only to non-ordinary shares where CV isn't practical (DRR), or where opening market value can't be found without an independent valuation (cost method). Listed shares and ETFs use FDR or CV.
