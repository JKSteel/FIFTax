"""Income tax on the overseas income and the foreign tax credit (subpart LJ, IS 21/09)."""

from dataclasses import dataclass

import pandas as pd


def progressive_tax(income: float, brackets: list[tuple[float, float]]) -> float:
    tax, lower = 0.0, 0.0
    for upper, rate in brackets:
        if income <= lower:
            break
        tax += (min(income, upper) - lower) * rate
        lower = upper
    return tax


def net_segments(per_fif: pd.Series, total: float) -> pd.Series:
    """FIF income per FIF after losses: one FIF's CV loss reduces the others'
    income (LJ 5(4)-(4B)), pro rata, so the segments add up to the income taxed."""
    gains = per_fif.clip(lower=0.0)
    return gains * (total / gains.sum()) if gains.sum() > 0 else gains * 0.0


@dataclass
class TaxResult:
    taxable: float             # the overseas income being declared
    extra_tax: float           # tax(other + taxable) - tax(other)
    average_rate: float        # total tax / total income
    credits: pd.Series         # allowed foreign tax credit per holding
    credit: float              # total, rounded
    nz_rwt: float              # NZ tax already deducted by the broker

    @property
    def net_tax(self) -> float:
        """Tax still to pay on this income once both credits are used (negative = refund)."""
        return round(self.extra_tax - self.credit - self.nz_rwt, 2)


def assess(per_holding_income: pd.Series, creditable_wht: pd.Series, nz_rwt: pd.Series,
           taxable: float, other_income: float, brackets) -> TaxResult:
    """Each FIF is its own income segment: its credit is capped at the average
    rate of tax on the person's total income times that FIF's own income."""
    total_income = other_income + taxable
    total_tax = progressive_tax(total_income, brackets)
    average_rate = total_tax / total_income if total_income > 0 else 0.0

    cap = average_rate * per_holding_income.clip(lower=0.0)
    credits = pd.concat([creditable_wht, cap], axis=1).min(axis=1)
    return TaxResult(
        taxable=taxable,
        extra_tax=round(total_tax - progressive_tax(other_income, brackets), 2),
        average_rate=average_rate,
        credits=credits,
        credit=round(credits.sum(), 2),
        nz_rwt=round(nz_rwt.sum(), 2),
    )
