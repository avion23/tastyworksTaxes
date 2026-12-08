"""Pure helpers for the Vorabpauschale under §§ 18–19 InvStG.

Under § 18 Abs. 1 InvStG, the Basisertrag is 70 percent of the Basiszins
multiplied by the value at the beginning of the year. It is capped at the
increase from the first to the last redemption price plus distributions.
The calculation also follows the BMF guidance of 25 July 2023. Amounts are
returned without currency rounding so callers can round only when presenting
or aggregating tax results.
"""

from decimal import Decimal
from numbers import Real

from tastyworksTaxes.money import ZERO, to_decimal


BASISZINS = {
    2018: Decimal("0.0087"),
    2019: Decimal("0.0052"),
    2020: Decimal("0.0007"),
    2021: Decimal("-0.0045"),
    2022: Decimal("-0.0005"),
    2023: Decimal("0.0255"),
    2024: Decimal("0.0229"),
    2025: Decimal("0.0253"),
    2026: Decimal("0.0320"),
}

_TEILFREISTELLUNG_PERCENTAGES = {
    Decimal("0"),
    Decimal("15"),
    Decimal("30"),
    Decimal("60"),
    Decimal("80"),
}


def _validate_finite_number(name: str, value) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, Real)):
        raise TypeError(f"{name} must be a number")
    try:
        return to_decimal(value)
    except ValueError:
        raise ValueError(f"{name} must be finite") from None


def calculate_vorabpauschale(
    start_of_year_value_eur,
    basiszins,
    teilfreistellung_pct,
    distributions_eur,
    value_increase_eur,
    months_before_acquisition: int = 0,
) -> Decimal:
    """Return the taxable Vorabpauschale in euros.

    The Basisertrag is capped by the increase in value plus distributions.
    Distributions are then deducted, followed by the reduction for a mid-year
    acquisition and the Teilfreistellung. In the year of acquisition,
    ``months_before_acquisition`` is the number of full calendar months before
    the acquisition month. ``start_of_year_value_eur`` is the fund's redemption
    price (or exchange/market price) at the beginning of the calendar year, not
    the investor's acquisition cost. If a fund was launched during the year,
    its legally applicable first redemption, exchange, or market price may be
    used. See § 18 InvStG and the BMF letter of 25 July 2023 on application of
    the InvStG.
    """
    start_value = _validate_finite_number(
        "start_of_year_value_eur", start_of_year_value_eur
    )
    basiszins_dec = _validate_finite_number("basiszins", basiszins)
    teil_pct = _validate_finite_number("teilfreistellung_pct", teilfreistellung_pct)
    distributions = _validate_finite_number("distributions_eur", distributions_eur)
    value_increase = _validate_finite_number("value_increase_eur", value_increase_eur)

    if start_value < 0:
        raise ValueError("start_of_year_value_eur must not be negative")
    if distributions < 0:
        raise ValueError("distributions_eur must not be negative")
    if teil_pct not in _TEILFREISTELLUNG_PERCENTAGES:
        raise ValueError("teilfreistellung_pct must be one of 0, 15, 30, 60, or 80")
    if isinstance(months_before_acquisition, bool) or not isinstance(
        months_before_acquisition, int
    ):
        raise TypeError("months_before_acquisition must be an integer")
    if not 0 <= months_before_acquisition <= 11:
        raise ValueError("months_before_acquisition must be between 0 and 11")

    basisertrag = Decimal("0.7") * basiszins_dec * start_value
    capped_basisertrag = min(
        basisertrag,
        value_increase + distributions,
    )
    raw_vorabpauschale = max(capped_basisertrag - distributions, ZERO)
    holding_adjusted_vorabpauschale = (
        raw_vorabpauschale * Decimal(12 - months_before_acquisition) / Decimal(12)
    )
    return holding_adjusted_vorabpauschale * (
        Decimal("1") - teil_pct / Decimal("100")
    )


def vorabpauschale_deemed_received_year(calendar_year: int) -> int:
    """Return the assessment year in which a calendar year's amount is received.

    Under § 18 Abs. 3 InvStG, the Vorabpauschale is deemed received on the
    first working day of the following calendar year.
    """
    if isinstance(calendar_year, bool) or not isinstance(calendar_year, int):
        raise TypeError("calendar_year must be an integer")
    return calendar_year + 1
