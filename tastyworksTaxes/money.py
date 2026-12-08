import bisect
import datetime
from decimal import Decimal
import math
from numbers import Real

from currency_converter import CurrencyConverter, RateNotFoundError


ZERO = Decimal("0")


_converter = CurrencyConverter(
    fallback_on_missing_rate=False,
    fallback_on_wrong_date=False,
)

_RATE_UNAVAILABLE_MESSAGE = (
    "USD to EUR conversion failed because no ECB reference rate is available "
    "within the bundled rate range for this date. "
    "Update the bundled ECB reference-rate data or review the transaction date."
)

# Sorted ECB USD->EUR publication dates (rows without an actual rate are
# excluded), cached once so conversions can bisect to the nearest earlier rate
# when the exact date is a non-publication day.
_USD_RATE_DATES = tuple(
    sorted(
        rate_date
        for rate_date, rate in _converter._rates['USD'].items()
        if rate is not None
    )
)

# Count of nearest-prior fallback conversions since the last reset, so loaders
# can report a generic count-only signal instead of logging financial data.
_nearest_prior_conversions = 0


def reset_nearest_prior_conversion_count() -> None:
    global _nearest_prior_conversions
    _nearest_prior_conversions = 0


def nearest_prior_conversion_count() -> int:
    return _nearest_prior_conversions


def _normalise_conversion_date(value) -> datetime.date:
    if isinstance(value, bool) or value is None:
        raise TypeError("Conversion date must be an explicit calendar date.")
    if isinstance(value, datetime.datetime):
        normalised = value.date()
    elif isinstance(value, datetime.date):
        normalised = value
    else:
        date_method = getattr(value, "date", None)
        if not callable(date_method):
            raise TypeError("Conversion date must be an explicit calendar date.")
        normalised = date_method()

    if isinstance(normalised, datetime.datetime) or not isinstance(
        normalised, datetime.date
    ):
        raise TypeError("Conversion date must be an explicit calendar date.")
    return normalised


def _nearest_earlier_rate_date(conversion_date: datetime.date) -> datetime.date:
    index = bisect.bisect_right(_USD_RATE_DATES, conversion_date) - 1
    if index < 0:
        raise ValueError(_RATE_UNAVAILABLE_MESSAGE)
    return _USD_RATE_DATES[index]


def to_decimal(value) -> Decimal:
    """Convert a finite numeric input to Decimal, rejecting booleans and non-finite values."""
    if isinstance(value, bool) or not isinstance(value, (Decimal, Real)):
        raise TypeError("Value must be a finite real number.")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Value must be finite.")
        return value
    if isinstance(value, int):
        return Decimal(value)
    if not math.isfinite(value):
        raise ValueError("Value must be finite.")
    return Decimal(str(value))


def _convert_with_available_rate(
    amount: Decimal, conversion_date: datetime.date
) -> Decimal:
    try:
        rate = _converter.convert(1, 'USD', 'EUR', date=conversion_date)
    except RateNotFoundError:
        if not (
            min(_USD_RATE_DATES) <= conversion_date <= max(_USD_RATE_DATES)
        ):
            raise ValueError(_RATE_UNAVAILABLE_MESSAGE) from None
        global _nearest_prior_conversions
        _nearest_prior_conversions += 1
        rate = _converter.convert(
            1, 'USD', 'EUR', date=_nearest_earlier_rate_date(conversion_date)
        )
    return amount * Decimal(str(rate))


def get_used_rate(date) -> Decimal:
    """Return the USD→EUR multiplier for an explicit date with an ECB rate.

    Strict: only the exact ECB publication date is used. Non-publication days
    and dates outside the bundled rate range fail.
    """
    conversion_date = _normalise_conversion_date(date)
    try:
        rate = _converter.convert(1, 'USD', 'EUR', date=conversion_date)
    except RateNotFoundError:
        raise ValueError(_RATE_UNAVAILABLE_MESSAGE) from None
    return Decimal(str(rate))


def convert_usd_to_eur(amount, date) -> Decimal:
    """Convert a finite real USD amount for an explicit date with an ECB rate.

    Within the bundled rate range, non-publication dates (weekends and ECB
    holidays) convert at the nearest earlier available ECB reference rate.
    Dates outside the bundled rate range fail. Zero amounts return Decimal("0")
    before any rate lookup.
    """
    if isinstance(amount, bool) or not isinstance(amount, (Decimal, Real)):
        raise TypeError("USD amount must be a finite real number.")
    try:
        decimal_amount = to_decimal(amount)
    except ValueError:
        raise ValueError("USD amount must be finite.") from None

    conversion_date = _normalise_conversion_date(date)
    if decimal_amount == 0:
        return ZERO
    return _convert_with_available_rate(decimal_amount, conversion_date)


class Money:
    """replaces eur and usd"""

    def __init__(self, eur=ZERO, usd=ZERO, row=None, date=''):
        self.row = row if row is not None else {}
        self.date = date

        usd_value = usd
        if not usd_value and 'Amount' in self.row:
            usd_value = self.row['Amount']
        eur_value = eur
        if not eur_value and 'AmountEuro' in self.row:
            eur_value = self.row['AmountEuro']

        self.usd: Decimal = to_decimal(usd_value)
        self.eur: Decimal = to_decimal(eur_value)
        if self.date and self.usd:
            self.fromUsdToEur(self.date)

    def fromUsdToEur(self, date):
        """converts from USD to eur at a certain date"""
        d = datetime.datetime.strptime(date, "%Y-%m-%d").date()
        self.eur = convert_usd_to_eur(self.usd, d)

    def __repr__(self):
        return str({'eur': self.eur, 'usd': self.usd})

    def __add__(self, x):
        """overloads + operator for Money class"""
        return Money(eur=self.eur + x.eur, usd=self.usd + x.usd)

    def __sub__(self, x):
        """overloads - operator for Money class"""
        return Money(eur=self.eur - x.eur, usd=self.usd - x.usd)

    def __neg__(self):
        """Returns a new Money instance with negated eur and usd values."""
        return Money(eur=-self.eur, usd=-self.usd)
