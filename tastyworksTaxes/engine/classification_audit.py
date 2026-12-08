from datetime import date, datetime
import logging

from tastyworksTaxes.constants import Fields
from tastyworksTaxes.position import PositionType
from tastyworksTaxes.trade_calculator import get_stock_trades

logger = logging.getLogger(__name__)


def as_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def check_asset_classification(
    classifier,
    symbol: str,
    position_type: PositionType,
    operation_date,
    *,
    unverified_by_year: dict[int, set[str]],
    unsupported_by_year: dict[int, set[str]],
    seen_checks: set,
) -> None:
    resolved_date = as_date(operation_date)
    if not classifier.is_verified(symbol, position_type, resolved_date):
        unverified_by_year.setdefault(resolved_date.year, set()).add(symbol)

    warning_state = classifier.unsupported_asset_state(symbol, resolved_date)
    key = symbol, position_type, resolved_date.year, warning_state
    if warning_state is None or key in seen_checks:
        return
    seen_checks.add(key)
    warning_kind, _ = warning_state
    if warning_kind == "unsupported_tax_category":
        unsupported_by_year.setdefault(resolved_date.year, set()).add(symbol)
        logger.warning("Unsupported tax category requires manual review")
        return
    logger.warning("Asset classification requires manual review")


def stock_holding_periods(closed_trades, open_lots, history, year_values):
    periods = [
        (
            trade.symbol,
            as_date(trade.opening_date),
            as_date(trade.closing_date),
        )
        for trade in closed_trades
        if trade.position_type == PositionType.stock
    ]

    open_stock_lots = [
        lot for lot in open_lots
        if lot.position_type == PositionType.stock and not lot.is_empty()
    ]
    known_dates = [period_date for _, start, end in periods for period_date in (start, end)]
    known_dates.extend(as_date(lot.date) for lot in open_stock_lots)
    if not history.empty and Fields.DATE_TIME.value in history:
        history_dates = history[Fields.DATE_TIME.value].dropna()
        if not history_dates.empty:
            known_dates.append(as_date(history_dates.max()))
    if year_values:
        known_dates.append(date(max(year_values), 12, 31))

    scope_end = max(known_dates) if known_dates else None
    if scope_end is not None:
        periods.extend(
            (lot.symbol, as_date(lot.date), scope_end)
            for lot in open_stock_lots
        )
    return periods


def check_stock_holding_classifications(
    classifier,
    periods,
    *,
    check_fn,
    fund_tax_review_years: set[int],
) -> set[int]:
    exposure_years = set()
    for symbol, acquired, disposed_or_scope_end in periods:
        if disposed_or_scope_end < acquired:
            continue
        for year in range(acquired.year, disposed_or_scope_end.year + 1):
            exposure_years.add(year)
            period_start = max(acquired, date(year, 1, 1))
            period_end = min(disposed_or_scope_end, date(year, 12, 31))
            for checkpoint in classifier.effective_checkpoints(
                symbol, period_start, period_end
            ):
                check_fn(symbol, PositionType.stock, checkpoint)
                classification = classifier.classify_for_tax(
                    symbol, PositionType.stock, checkpoint
                )
                if classifier.get_tax_category(classification) == "KAP-INV":
                    fund_tax_review_years.add(year)
    return exposure_years


def check_trade_asset_classifications(trades, *, check_fn) -> None:
    stock_trades = get_stock_trades(trades)
    if not stock_trades:
        return
    for trade in stock_trades:
        check_fn(trade.symbol, trade.position_type, trade.closing_date)
