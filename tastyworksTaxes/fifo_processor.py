from dataclasses import dataclass
from decimal import Decimal
from tastyworksTaxes.constants import TransactionSubcode, Fields
from tastyworksTaxes.money import ZERO, to_decimal
from tastyworksTaxes.position import PositionType


@dataclass
class TradeResult:
    symbol: str
    position_type: PositionType
    opening_date: str
    closing_date: str
    quantity: Decimal
    profit_usd: Decimal
    profit_eur: Decimal
    fees_usd: Decimal
    fees_eur: Decimal
    worthless_expiry: bool
    strike: Decimal | None = None
    expiry: str | None = None
    opening_profit_usd: Decimal = ZERO
    opening_profit_eur: Decimal = ZERO
    closing_profit_usd: Decimal = ZERO
    closing_profit_eur: Decimal = ZERO
    opening_fees_usd: Decimal = ZERO
    opening_fees_eur: Decimal = ZERO
    closing_fees_usd: Decimal = ZERO
    closing_fees_eur: Decimal = ZERO
    settled_by_exercise: bool = False

    def __post_init__(self) -> None:
        self.quantity = to_decimal(self.quantity)
        self.profit_usd = to_decimal(self.profit_usd)
        self.profit_eur = to_decimal(self.profit_eur)
        self.fees_usd = to_decimal(self.fees_usd)
        self.fees_eur = to_decimal(self.fees_eur)
        if self.strike is not None:
            self.strike = to_decimal(self.strike)
        self.opening_profit_usd = to_decimal(self.opening_profit_usd)
        self.opening_profit_eur = to_decimal(self.opening_profit_eur)
        self.closing_profit_usd = to_decimal(self.closing_profit_usd)
        self.closing_profit_eur = to_decimal(self.closing_profit_eur)
        self.opening_fees_usd = to_decimal(self.opening_fees_usd)
        self.opening_fees_eur = to_decimal(self.opening_fees_eur)
        self.closing_fees_usd = to_decimal(self.closing_fees_usd)
        self.closing_fees_eur = to_decimal(self.closing_fees_eur)


class FifoProcessor:
    @staticmethod
    def create_trade_result(opening_lot, closing_transaction, consumed_quantity, consumed_values, opening_was_long: bool):
        consumed_qty = to_decimal(consumed_quantity)
        closing_amounts = FifoProcessor._calculate_closing_amounts(closing_transaction, consumed_qty)

        settled_by_exercise = (
            opening_was_long
            and closing_transaction.getType() in (PositionType.call, PositionType.put)
            and closing_transaction[Fields.TRANSACTION_SUBCODE.value] in {
                TransactionSubcode.EXERCISE.value,
                TransactionSubcode.ASSIGNMENT.value,
            }
        )

        signed_quantity = consumed_qty if opening_was_long else -consumed_qty

        trade_result = TradeResult(
            symbol=closing_transaction.getSymbol(),
            position_type=closing_transaction.getType(),
            opening_date=opening_lot.date.strftime('%Y-%m-%d %H:%M:%S'),
            closing_date=closing_transaction.getDateTime(),
            quantity=signed_quantity,
            profit_usd=ZERO if settled_by_exercise else consumed_values[Fields.AMOUNT.value] + closing_amounts['amount_usd'],
            profit_eur=ZERO if settled_by_exercise else consumed_values[Fields.AMOUNT_EURO.value] + closing_amounts['amount_eur'],
            fees_usd=consumed_values[Fields.FEES.value] + closing_amounts['fees_usd'],
            fees_eur=consumed_values[Fields.FEES_EURO.value] + closing_amounts['fees_eur'],
            worthless_expiry=(
                closing_transaction[Fields.TRANSACTION_SUBCODE.value] == TransactionSubcode.EXPIRATION.value
                and opening_was_long
            ),
            strike=closing_transaction.getStrike() if closing_transaction.getType() != PositionType.stock else None,
            expiry=closing_transaction.getExpiry().strftime('%Y-%m-%d') if closing_transaction.getType() != PositionType.stock else None,
            opening_profit_usd=consumed_values[Fields.AMOUNT.value],
            opening_profit_eur=consumed_values[Fields.AMOUNT_EURO.value],
            closing_profit_usd=closing_amounts['amount_usd'],
            closing_profit_eur=closing_amounts['amount_eur'],
            opening_fees_usd=consumed_values[Fields.FEES.value],
            opening_fees_eur=consumed_values[Fields.FEES_EURO.value],
            closing_fees_usd=closing_amounts['fees_usd'],
            closing_fees_eur=closing_amounts['fees_eur'],
            settled_by_exercise=settled_by_exercise,
        )

        return trade_result

    @staticmethod
    def _calculate_closing_amounts(transaction, quantity):
        closing_qty_abs = abs(to_decimal(transaction.getQuantity()))
        percentage = to_decimal(quantity) / closing_qty_abs if closing_qty_abs > 0 else ZERO

        return {
            'amount_usd': transaction.getValue().usd * percentage,
            'amount_eur': transaction.getValue().eur * percentage,
            'fees_usd': transaction.getFees().usd * percentage,
            'fees_eur': transaction.getFees().eur * percentage,
        }
