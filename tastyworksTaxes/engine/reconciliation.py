from dataclasses import dataclass
from decimal import Decimal

from tastyworksTaxes.currency_gains import CurrencyResults
from tastyworksTaxes.money import ZERO, to_decimal
from tastyworksTaxes.trade_calculator import (
    _classification,
    _is_fund,
    _net_profit_eur,
    get_option_trades,
    get_stock_trades,
)

RECONCILIATION_TOLERANCE = Decimal("1e-6")


class ReconciliationError(ValueError):
    """Raised when internal pipeline accounting invariants fail."""


@dataclass(frozen=True)
class ReconciliationReport:
    passed: bool
    max_eur_diff: Decimal
    max_usd_diff: Decimal
    checks_run: int
    details: tuple[str, ...]


def reconcile_pipeline(
    *,
    year_values: dict,
    trades_by_year: dict,
    classifier,
    currency_flows: list,
    currency_results: CurrencyResults | None,
    tolerance: Decimal = RECONCILIATION_TOLERANCE,
) -> ReconciliationReport:
    """Verify internal conservation and consistency invariants across the pipeline."""
    failures: list[str] = []
    max_eur_diff = ZERO
    max_usd_diff = ZERO

    def _check_eur(label: str, actual: Decimal, expected: Decimal) -> None:
        nonlocal max_eur_diff
        diff = abs(actual - expected)
        if diff > max_eur_diff:
            max_eur_diff = diff
        if diff > tolerance:
            failures.append(f"{label}: diff={diff} EUR (actual={actual}, expected={expected})")

    def _check_usd(label: str, actual: Decimal, expected: Decimal) -> None:
        nonlocal max_usd_diff
        diff = abs(actual - expected)
        if diff > max_usd_diff:
            max_usd_diff = diff
        if diff > tolerance:
            failures.append(f"{label}: diff={diff} USD (actual={actual}, expected={expected})")

    for year in sorted(year_values):
        values = year_values[year]
        yearly_trades = trades_by_year.get(year, [])
        stock_trades = get_stock_trades(yearly_trades)
        option_trades = get_option_trades(yearly_trades)

        # 1. Closed-trades-to-Values EUR reconciliation by category.
        individual_stock_eur = sum(
            (
                _net_profit_eur(trade)
                for trade in stock_trades
                if _classification(trade, classifier) == "INDIVIDUAL_STOCK"
            ),
            ZERO,
        )
        _check_eur(
            f"Year {year} stock EUR",
            values.stockProfits.eur + values.stockLosses.eur,
            individual_stock_eur,
        )

        fund_gross_eur = sum(
            (
                _net_profit_eur(trade)
                for trade in stock_trades
                if _is_fund(trade, classifier)
            ),
            ZERO,
        )
        _check_eur(
            f"Year {year} fund gross EUR",
            values.fundGrossProfits.eur + values.fundGrossLosses.eur,
            fund_gross_eur,
        )

        short_opt_eur = sum(
            (_net_profit_eur(trade) for trade in option_trades if trade.quantity < 0),
            ZERO,
        )
        _check_eur(
            f"Year {year} short options EUR",
            values.shortOptionProfits.eur + values.shortOptionLosses.eur,
            short_opt_eur,
        )

        long_opt_eur = sum(
            (_net_profit_eur(trade) for trade in option_trades if trade.quantity > 0),
            ZERO,
        )
        _check_eur(
            f"Year {year} long options EUR",
            values.longOptionProfits.eur
            + values.longOptionLosses.eur
            + values.longOptionTotalLosses.eur,
            long_opt_eur,
        )

        _check_eur(
            f"Year {year} option sum EUR",
            values.optionSum.eur,
            short_opt_eur + long_opt_eur,
        )

        # 3. Closed-trade fees consistency (stocks + options == all yearly trade fees).
        trades_fees_usd = sum((to_decimal(t.fees_usd) for t in yearly_trades), ZERO)
        trades_fees_eur = sum((to_decimal(t.fees_eur) for t in yearly_trades), ZERO)
        reported_fees_usd = -(values.stockFees.usd + values.otherFees.usd)
        reported_fees_eur = -(values.stockFees.eur + values.otherFees.eur)
        _check_usd(f"Year {year} closed-trade fees USD", reported_fees_usd, trades_fees_usd)
        _check_eur(f"Year {year} closed-trade fees EUR", reported_fees_eur, trades_fees_eur)

    # 2. USD cashflow ledger conservation.
    if currency_results is not None:
        net_usd_flows = sum((to_decimal(usd) for _, usd, _ in currency_flows), ZERO)
        ending_balance = (
            to_decimal(currency_results.ending_usd_lots)
            - to_decimal(currency_results.ending_usd_debt)
        )
        _check_usd("USD cashflow ledger conservation", net_usd_flows, ending_balance)

    if failures:
        raise ReconciliationError(
            "Internal pipeline reconciliation failed: " + "; ".join(failures)
        )

    return ReconciliationReport(
        passed=True,
        max_eur_diff=max_eur_diff,
        max_usd_diff=max_usd_diff,
        checks_run=3,
        details=(
            "Jahresergebnisse (Closed Trades <-> Values)",
            "USD-Kassenfluss (Flows <-> Ending Lots - Debt)",
            "Gebührenabgleich (Trade Fees <-> stockFees + otherFees)",
        ),
    )
