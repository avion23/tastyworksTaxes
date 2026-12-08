from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Optional
from tastyworksTaxes.constants import Fields
from tastyworksTaxes.money import to_decimal
from tastyworksTaxes.position import PositionType


@dataclass
class PositionLot:
    symbol: str
    position_type: PositionType
    quantity: Decimal
    amount_usd: Decimal
    amount_eur: Decimal
    fees_usd: Decimal
    fees_eur: Decimal
    date: datetime
    strike: Optional[Decimal] = None
    expiry: Optional[datetime] = None
    call_put: Optional[str] = None

    def __post_init__(self) -> None:
        self.quantity = to_decimal(self.quantity)
        self.amount_usd = to_decimal(self.amount_usd)
        self.amount_eur = to_decimal(self.amount_eur)
        self.fees_usd = to_decimal(self.fees_usd)
        self.fees_eur = to_decimal(self.fees_eur)
        if self.strike is not None:
            self.strike = to_decimal(self.strike)

    def matches(self, symbol, position_type, strike=None, expiry=None, call_put=None):
        if self.symbol != symbol or self.position_type != position_type:
            return False

        if position_type == PositionType.stock:
            return True

        return (self.strike == strike and
                self.expiry == expiry and
                self.call_put == call_put)

    def can_close_with(self, closing_quantity):
        return (self.quantity * to_decimal(closing_quantity)) < 0

    def get_closable_quantity(self, requested_quantity):
        return min(abs(to_decimal(requested_quantity)), abs(self.quantity))

    def consume(self, quantity_to_consume):
        qty = to_decimal(quantity_to_consume)
        if abs(qty) > abs(self.quantity):
            raise ValueError(f"Cannot consume {quantity_to_consume} from lot with quantity {self.quantity}")

        abs_original_quantity = abs(self.quantity)
        percentage_consumed = qty / abs_original_quantity

        consumed_amount_usd = self.amount_usd * percentage_consumed
        consumed_amount_eur = self.amount_eur * percentage_consumed
        consumed_fees_usd = self.fees_usd * percentage_consumed
        consumed_fees_eur = self.fees_eur * percentage_consumed

        consumed_values = {
            Fields.AMOUNT.value: consumed_amount_usd,
            Fields.AMOUNT_EURO.value: consumed_amount_eur,
            Fields.FEES.value: consumed_fees_usd,
            Fields.FEES_EURO.value: consumed_fees_eur,
        }

        sign = Decimal("1") if self.quantity > 0 else Decimal("-1")
        new_quantity = self.quantity - (sign * qty)

        new_lot = replace(self,
            quantity=new_quantity,
            amount_usd=self.amount_usd - consumed_amount_usd,
            amount_eur=self.amount_eur - consumed_amount_eur,
            fees_usd=self.fees_usd - consumed_fees_usd,
            fees_eur=self.fees_eur - consumed_fees_eur,
        )

        return new_lot, consumed_values

    def adjust_for_split(self, ratio):
        try:
            split_ratio = to_decimal(ratio)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Split ratio must be finite and greater than zero: {ratio!r}") from exc
        if split_ratio <= 0:
            raise ValueError(f"Split ratio must be finite and greater than zero: {ratio!r}")

        if self.quantity == 0:
            return

        self.quantity *= split_ratio

        if self.strike is not None:
            self.strike = self.strike / split_ratio

    def is_empty(self):
        return abs(self.quantity) < Decimal("1e-6")
