"""Realized USD currency results of an interest-bearing broker cash balance.

BMF letter of 14 May 2025 (IV C 1 - S 2252/00075/016/070), Rn. 131: currency
gains and losses from the repayment of an interest-bearing foreign-currency
balance fall under § 20 Absatz 2 Satz 1 Nummer 7 and Absatz 4 Satz 1 EStG.
Every payment into the balance and every interest credit is an acquisition,
every later repayment a disposal, whether or not it is converted into euro,
and the amounts acquired first are disposed of first. A balance that becomes
interest-bearing for the first time counts as acquired on that day.
"""
from collections import deque
from dataclasses import dataclass
import datetime
from decimal import Decimal

from tastyworksTaxes.money import ZERO, to_decimal

_EPSILON_USD = Decimal("1e-9")


@dataclass(frozen=True)
class CurrencyRealization:
    disposal_date: datetime.date
    acquisition_date: datetime.date
    usd_amount: Decimal
    cost_rate_eur_per_usd: Decimal
    disposal_rate_eur_per_usd: Decimal
    cost_basis_eur: Decimal
    proceeds_eur: Decimal
    result_eur: Decimal


@dataclass
class CurrencyResult:
    gains_eur: Decimal = ZERO
    losses_eur: Decimal = ZERO


@dataclass
class CurrencyResults:
    by_year: dict
    margin_funded_usd: Decimal
    ending_usd_lots: Decimal = ZERO
    ending_usd_debt: Decimal = ZERO
    realizations: tuple[CurrencyRealization, ...] = ()


def realized_currency_results(flows, interest_start: datetime.date) -> CurrencyResults:
    """Return realized EUR currency results per year.

    flows: chronological (date, usd, eur_per_usd) cash movements of the USD
    balance; positive usd adds to the balance. Results are recorded from
    interest_start on. An outflow beyond the held USD is funded by margin
    debt; later inflows repay that debt before they create new lots, and the
    debt itself yields no currency result.
    """
    lots = deque()
    debt_usd = ZERO
    margin_funded_usd = ZERO
    interest_bearing = False
    by_year = {}
    realizations: list[CurrencyRealization] = []
    for date, raw_usd, raw_rate in flows:
        usd = to_decimal(raw_usd)
        rate = to_decimal(raw_rate)
        if not interest_bearing and date >= interest_start:
            interest_bearing = True
            for lot in lots:
                lot[1] = rate
                lot[2] = date
        if usd > 0:
            repaid = min(debt_usd, usd)
            debt_usd -= repaid
            if usd - repaid > _EPSILON_USD:
                lots.append([usd - repaid, rate, date])
            continue
        needed = -usd
        while needed > _EPSILON_USD and lots:
            held, cost_rate, acq_date = lots[0]
            taken = min(held, needed)
            if interest_bearing:
                result = by_year.setdefault(date.year, CurrencyResult())
                cost_basis = taken * cost_rate
                proceeds = taken * rate
                amount = taken * (rate - cost_rate)
                if amount >= 0:
                    result.gains_eur += amount
                else:
                    result.losses_eur += amount
                realizations.append(
                    CurrencyRealization(
                        disposal_date=date,
                        acquisition_date=acq_date,
                        usd_amount=taken,
                        cost_rate_eur_per_usd=cost_rate,
                        disposal_rate_eur_per_usd=rate,
                        cost_basis_eur=cost_basis,
                        proceeds_eur=proceeds,
                        result_eur=amount,
                    )
                )
            needed -= taken
            lots[0][0] -= taken
            if lots[0][0] <= _EPSILON_USD:
                lots.popleft()
        if needed > _EPSILON_USD:
            debt_usd += needed
            margin_funded_usd += needed
    ending_usd_lots = sum((lot[0] for lot in lots), ZERO)
    return CurrencyResults(
        by_year=by_year,
        margin_funded_usd=margin_funded_usd,
        ending_usd_lots=ending_usd_lots,
        ending_usd_debt=debt_usd,
        realizations=tuple(realizations),
    )
