import copy
from datetime import datetime
from decimal import Decimal
import logging
import os

import pandas as pd

from tastyworksTaxes.asset_classifier import AssetClassifier
from tastyworksTaxes.constants import (
    Fields,
    OpenClose,
    TransactionCode,
    TransactionSubcode,
)
from tastyworksTaxes.engine.cashflows import (
    apply_money_movement,
    prepare_dividend_withholding,
    record_cash_dividend,
    record_currency_results,
    record_withholding_refund,
)
from tastyworksTaxes.engine.classification_audit import (
    as_date,
    check_asset_classification,
    check_stock_holding_classifications,
    check_trade_asset_classifications,
    stock_holding_periods,
)
from tastyworksTaxes.engine.reconciliation import (
    ReconciliationError,
    ReconciliationReport,
    reconcile_pipeline,
)
from tastyworksTaxes.fifo_processor import TradeResult
from tastyworksTaxes.history import History
from tastyworksTaxes.money import Money, to_decimal
from tastyworksTaxes.position import PositionType
from tastyworksTaxes.position_manager import (
    ACTUAL_DELIVERED_SHARES_FIELD,
    OPTION_SETTLEMENT_FIELD,
    PositionManager,
)
from tastyworksTaxes.trade_calculator import (
    calculate_fees_sum,
    calculate_fund_gross_losses,
    calculate_fund_gross_profits,
    calculate_fund_losses,
    calculate_fund_profits,
    calculate_long_option_losses,
    calculate_long_option_profits,
    calculate_long_option_total_losses,
    calculate_option_differential,
    calculate_option_sum,
    calculate_other_fees,
    calculate_short_option_losses,
    calculate_short_option_profits,
    calculate_stock_fees,
    calculate_stock_losses,
    calculate_stock_profits,
)
from tastyworksTaxes.transaction import Transaction
from tastyworksTaxes.values import Values

logger = logging.getLogger(__name__)


def _load_history(path, *, duplicates: str) -> History:
    if not path:
        return History()
    if isinstance(path, (str, os.PathLike)) or hasattr(path, "read"):
        return History.fromFile(path, duplicates=duplicates)
    paths = list(path)
    if not paths:
        return History()
    if len(paths) == 1:
        return History.fromFile(paths[0], duplicates=duplicates)
    return History.fromFiles(paths, duplicates=duplicates)


class Tasty:
    def __init__(self, path=None, *, duplicates="keep"):
        self.yearValues = {}
        self.history = _load_history(path, duplicates=duplicates)
        self.position_manager = PositionManager()
        self.classifier = AssetClassifier()
        self.unverified_asset_symbols_by_year = {}
        self.short_stock_trades_by_year = {}
        self.fund_tax_review_years = set()
        self.unsupported_tax_category_symbols_by_year = {}
        self.reconciliation_report: ReconciliationReport | None = None
        self._withholding_remaining = {}
        self._withholding_issuer_symbols = {}
        self._asset_classification_checks = set()
        self._last_currency_flows = []
        self._last_currency_results = None

    def year(self, year):
        if year not in self.yearValues:
            self.yearValues[year] = Values()
        return self.yearValues[year]

    def _record_withholding_refund(self, transaction, money, year_values):
        record_withholding_refund(
            transaction,
            money,
            year_values,
            withholding_issuer_symbols=self._withholding_issuer_symbols,
            check_classification_fn=self._checkAssetClassification,
            classifier=self.classifier,
            fund_tax_review_years=self.fund_tax_review_years,
        )

    def _record_cash_dividend(self, transaction, money, year_values):
        record_cash_dividend(
            transaction,
            money,
            year_values,
            withholding_remaining=self._withholding_remaining,
            check_classification_fn=self._checkAssetClassification,
            classifier=self.classifier,
            fund_tax_review_years=self.fund_tax_review_years,
        )

    def moneyMovement(self, row):
        apply_money_movement(
            row,
            year_fn=self.year,
            withholding_remaining=self._withholding_remaining,
            withholding_issuer_symbols=self._withholding_issuer_symbols,
            check_classification_fn=self._checkAssetClassification,
            classifier=self.classifier,
            fund_tax_review_years=self.fund_tax_review_years,
        )

    def print(self):
        for key in sorted(self.yearValues):
            value = self.yearValues[key]
            print("Year " + str(key) + ":")
            print(value)

    def processTransactionHistory(self):
        manager = self.position_manager
        configured_actions = manager._corporate_actions_config
        staged_manager = copy.deepcopy(manager)
        state_names = (
            "yearValues",
            "unverified_asset_symbols_by_year",
            "short_stock_trades_by_year",
            "fund_tax_review_years",
            "unsupported_tax_category_symbols_by_year",
            "reconciliation_report",
            "_withholding_remaining",
            "_withholding_issuer_symbols",
            "_asset_classification_checks",
            "_last_currency_flows",
            "_last_currency_results",
        )
        original_state = {name: getattr(self, name) for name in state_names}
        for name, value in original_state.items():
            setattr(self, name, copy.deepcopy(value))
        self.position_manager = staged_manager
        try:
            self._processTransactionHistory()
        except Exception:
            self.position_manager = manager
            for name, value in original_state.items():
                setattr(self, name, value)
            raise

        manager.__dict__.clear()
        manager.__dict__.update(staged_manager.__dict__)
        manager._corporate_actions_config = configured_actions
        self.position_manager = manager

    def _processTransactionHistory(self):
        if self.history.empty:
            return
        absolute_time_field = History._ABSOLUTE_DATE_TIME
        if absolute_time_field not in self.history.columns:
            raise ValueError("Absolute transaction timestamp is required")
        if self.history[absolute_time_field].isna().any():
            raise ValueError("Absolute transaction timestamp is required")

        supported_subcodes = {
            TransactionCode.MONEY_MOVEMENT.value: {
                "Transfer",
                "Withdrawal",
                "Balance Adjustment",
                "Fee",
                "Deposit",
                "Credit Interest",
                "Debit Interest",
                "Special Dividend",
                "Dividend",
                "Fully Paid Stock Lending Income",
            },
            TransactionCode.TRADE.value: {
                TransactionSubcode.BUY_TO_OPEN.value,
                TransactionSubcode.SELL_TO_OPEN.value,
                TransactionSubcode.BUY_TO_CLOSE.value,
                TransactionSubcode.SELL_TO_CLOSE.value,
            },
            TransactionCode.RECEIVE_DELIVER.value: {
                subcode.value for subcode in TransactionSubcode
            },
        }
        transaction_codes = self.history[Fields.TRANSACTION_CODE.value]
        if not transaction_codes.isin(supported_subcodes).all():
            raise ValueError("Unsupported transaction code in input history")
        for code, subcodes in supported_subcodes.items():
            code_rows = transaction_codes == code
            if not self.history.loc[
                code_rows, Fields.TRANSACTION_SUBCODE.value
            ].isin(subcodes).all():
                raise ValueError("Unsupported transaction subcode in input history")

        corporate_actions = self.history[Fields.TRANSACTION_SUBCODE.value].isin([
            TransactionSubcode.SYMBOL_CHANGE.value,
            TransactionSubcode.STOCK_MERGER.value,
            TransactionSubcode.SPECIAL_DIVIDEND.value,
        ])
        close_legs = corporate_actions & (
            self.history[Fields.OPEN_CLOSE.value] == OpenClose.CLOSE.value
        )
        open_legs = corporate_actions & (
            self.history[Fields.OPEN_CLOSE.value] == OpenClose.OPEN.value
        )
        receive_deliver = (
            self.history[Fields.TRANSACTION_CODE.value]
            == TransactionCode.RECEIVE_DELIVER.value
        )
        conversion_rows = self.history.loc[receive_deliver & corporate_actions]
        self.position_manager.validate_conversion_pairs(
            Transaction(row) for _, row in conversion_rows.iterrows()
        )
        physical_option_settlements = (
            receive_deliver
            & self.history[Fields.TRANSACTION_SUBCODE.value].isin([
                TransactionSubcode.EXERCISE.value,
                TransactionSubcode.ASSIGNMENT.value,
            ])
            & self.history[Fields.CALL_PUT.value].isin(["C", "P"])
        )
        stock_settlements = (
            receive_deliver
            & ~self.history[Fields.CALL_PUT.value].isin(["C", "P"])
            & self.history[Fields.TRANSACTION_SUBCODE.value].isin([
                TransactionSubcode.BUY_TO_OPEN.value,
                TransactionSubcode.SELL_TO_OPEN.value,
                TransactionSubcode.BUY_TO_CLOSE.value,
                TransactionSubcode.SELL_TO_CLOSE.value,
            ])
        )
        settlement_semantic = pd.Series("", index=self.history.index, dtype="object")
        actual_delivered_shares = pd.Series(
            [None] * len(self.history), index=self.history.index, dtype="object"
        )
        option_groups = {}
        stock_groups = {}

        def settlement_number(value, field_name) -> Decimal:
            try:
                number = abs(to_decimal(value))
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Invalid option settlement {field_name}: {value!r}"
                ) from exc
            return round(number, 8)

        for index in range(len(self.history)):
            row = self.history.iloc[index]
            date_iso = str(row[absolute_time_field].date())
            if physical_option_settlements.iloc[index]:
                semantic = row[Fields.TRANSACTION_SUBCODE.value]
                call_put = row[Fields.CALL_PUT.value]
                if semantic == TransactionSubcode.EXERCISE.value:
                    direction = "buy" if call_put == "C" else "sell"
                else:
                    direction = "sell" if call_put == "C" else "buy"
                shares = settlement_number(
                    to_decimal(row[Fields.QUANTITY.value])
                    * to_decimal(row[Fields.MULTIPLIER.value]),
                    "share quantity",
                )
                notional = settlement_number(
                    to_decimal(row[Fields.STRIKE.value]) * shares, "notional"
                )
                underlying = str(row[Fields.UNDERLYING_SYMBOL.value]).strip()
                key = (date_iso, underlying, direction, notional)
                option_groups.setdefault(key, []).append((index, semantic))
                continue

            if not stock_settlements.iloc[index]:
                continue
            direction = str(row[Fields.BUY_SELL.value]).lower()
            shares = settlement_number(row[Fields.QUANTITY.value], "share quantity")
            notional = settlement_number(row[Fields.AMOUNT.value], "notional")
            symbol = str(row[Fields.SYMBOL.value]).strip()
            key = (date_iso, symbol, direction, notional)
            stock_groups.setdefault(key, []).append((index, shares))

        processing_datetime = self.history[absolute_time_field].copy()
        for key, option_entries in option_groups.items():
            stock_entries = stock_groups.get(key, [])
            if len(option_entries) != 1 or len(stock_entries) != 1:
                raise ValueError(
                    "AMBIGUOUS OR UNMATCHED OPTION SETTLEMENT: exact notional, "
                    "date, underlying, and direction do not identify one pair"
                )
            option_index, semantic = option_entries[0]
            stock_index, delivered_shares = stock_entries[0]
            settlement_semantic.iloc[stock_index] = semantic
            actual_delivered_shares.iloc[option_index] = delivered_shares
            anchor = self.history.iloc[option_index][absolute_time_field]
            if processing_datetime.iloc[stock_index] < anchor:
                processing_datetime.iloc[stock_index] = anchor

        settlement_order = physical_option_settlements.astype(int) * -1
        settlement_order += stock_settlements.astype(int)
        chronological_history = (
            self.history.assign(
                _corporate_action_order=close_legs.astype(int) * -1
                + open_legs.astype(int),
                _processing_datetime=processing_datetime,
                _settlement_order=settlement_order,
                **{
                    OPTION_SETTLEMENT_FIELD: settlement_semantic,
                    ACTUAL_DELIVERED_SHARES_FIELD: actual_delivered_shares,
                },
            )
            .sort_values(
                by=[
                    "_processing_datetime",
                    "_settlement_order",
                    "_corporate_action_order",
                ],
                ascending=True,
                kind="stable",
            )
            .drop(columns=[
                "_corporate_action_order",
                "_processing_datetime",
                "_settlement_order",
            ])
        )
        self._withholding_remaining, self._withholding_issuer_symbols = (
            prepare_dividend_withholding(chronological_history)
        )
        for _, row in chronological_history.iterrows():
            transaction_code = row.loc["Transaction Code"]
            if transaction_code == TransactionCode.MONEY_MOVEMENT.value:
                self.moneyMovement(row)
            elif transaction_code in {
                TransactionCode.TRADE.value,
                TransactionCode.RECEIVE_DELIVER.value,
            }:
                self.position_manager.add_position(Transaction(row))
        self.position_manager.validate_no_pending_adjustments()
        self._record_currency_results(chronological_history)

    def _record_currency_results(self, history):
        flows, results = record_currency_results(history, year_fn=self.year)
        self._last_currency_flows = flows
        self._last_currency_results = results

    def getYearlyTrades(self):
        from collections import defaultdict

        def _parse_year(date_str):
            if isinstance(date_str, str):
                return datetime.strptime(date_str, "%Y-%m-%d %H:%M:%S").year
            return date_str.year

        trades_by_year = defaultdict(list)
        for trade in self.position_manager.closed_trades:
            is_short_option = (
                trade.quantity < 0
                and trade.position_type in (PositionType.call, PositionType.put)
            )
            if is_short_option:
                open_year = _parse_year(trade.opening_date)
                close_year = _parse_year(trade.closing_date)
                if open_year != close_year:
                    opening_leg = TradeResult(
                        symbol=trade.symbol,
                        position_type=trade.position_type,
                        opening_date=trade.opening_date,
                        closing_date=trade.opening_date,
                        quantity=trade.quantity,
                        profit_usd=trade.opening_profit_usd,
                        profit_eur=trade.opening_profit_eur,
                        fees_usd=trade.opening_fees_usd,
                        fees_eur=trade.opening_fees_eur,
                        worthless_expiry=False,
                        strike=trade.strike,
                        expiry=trade.expiry,
                    )
                    closing_leg = TradeResult(
                        symbol=trade.symbol,
                        position_type=trade.position_type,
                        opening_date=trade.closing_date,
                        closing_date=trade.closing_date,
                        quantity=trade.quantity,
                        profit_usd=trade.closing_profit_usd,
                        profit_eur=trade.closing_profit_eur,
                        fees_usd=trade.closing_fees_usd,
                        fees_eur=trade.closing_fees_eur,
                        worthless_expiry=False,
                        strike=trade.strike,
                        expiry=trade.expiry,
                    )
                    trades_by_year[open_year].append(opening_leg)
                    trades_by_year[close_year].append(closing_leg)
                else:
                    trades_by_year[open_year].append(trade)
            else:
                year = _parse_year(trade.closing_date)
                trades_by_year[year].append(trade)

        # Open Stillhalter (written) options at period end remain taxable in the
        # inflow year under § 20 Abs. 1 Nr. 11 + § 11 Abs. 1 EStG (BFH VIII R 55/13).
        for lot in self.position_manager.get_all_open_lots():
            if (
                lot.is_empty()
                or lot.quantity >= 0
                or lot.position_type not in (PositionType.call, PositionType.put)
            ):
                continue
            lot_date_str = lot.date.strftime("%Y-%m-%d %H:%M:%S")
            expiry_str = (
                lot.expiry.strftime("%Y-%m-%d")
                if lot.expiry is not None and not pd.isna(lot.expiry)
                else None
            )
            trades_by_year[lot.date.year].append(
                TradeResult(
                    symbol=lot.symbol,
                    position_type=lot.position_type,
                    opening_date=lot_date_str,
                    closing_date=lot_date_str,
                    quantity=lot.quantity,
                    profit_usd=lot.amount_usd,
                    profit_eur=lot.amount_eur,
                    fees_usd=lot.fees_usd,
                    fees_eur=lot.fees_eur,
                    worthless_expiry=False,
                    strike=lot.strike,
                    expiry=expiry_str,
                    opening_profit_usd=lot.amount_usd,
                    opening_profit_eur=lot.amount_eur,
                    opening_fees_usd=lot.fees_usd,
                    opening_fees_eur=lot.fees_eur,
                )
            )

        return dict(trades_by_year)

    @staticmethod
    def _as_date(value):
        return as_date(value)

    def _checkAssetClassification(self, symbol, position_type, operation_date):
        check_asset_classification(
            self.classifier,
            symbol,
            position_type,
            operation_date,
            unverified_by_year=self.unverified_asset_symbols_by_year,
            unsupported_by_year=self.unsupported_tax_category_symbols_by_year,
            seen_checks=self._asset_classification_checks,
        )

    def _stockHoldingPeriods(self):
        return stock_holding_periods(
            self.position_manager.closed_trades,
            self.position_manager.get_all_open_lots(),
            self.history,
            self.yearValues,
        )

    def _checkStockHoldingClassifications(self):
        return check_stock_holding_classifications(
            self.classifier,
            self._stockHoldingPeriods(),
            check_fn=self._checkAssetClassification,
            fund_tax_review_years=self.fund_tax_review_years,
        )

    def _checkAssetClassifications(self, trades):
        check_trade_asset_classifications(
            trades, check_fn=self._checkAssetClassification
        )

    def _reset_calculation_state(self):
        self.yearValues = {}
        self.position_manager.reset_calculation_state()
        self.unverified_asset_symbols_by_year = {}
        self.short_stock_trades_by_year = {}
        self.fund_tax_review_years = set()
        self.unsupported_tax_category_symbols_by_year = {}
        self.reconciliation_report = None
        self._withholding_remaining = {}
        self._withholding_issuer_symbols = {}
        self._asset_classification_checks = set()
        self._last_currency_flows = []
        self._last_currency_results = None

    def run(self):
        self._reset_calculation_state()
        try:
            return self._run()
        except Exception:
            self._reset_calculation_state()
            raise

    def _run(self):
        self.processTransactionHistory()

        trades_by_year = self.getYearlyTrades()
        self.short_stock_trades_by_year = {
            year: [
                trade
                for trade in trades
                if trade.position_type == PositionType.stock and trade.quantity < 0
            ]
            for year, trades in trades_by_year.items()
            if any(
                trade.position_type == PositionType.stock and trade.quantity < 0
                for trade in trades
            )
        }
        fees = {
            year: -calculate_fees_sum(trades) for year, trades in trades_by_year.items()
        }

        holding_years = self._checkStockHoldingClassifications()
        years = (
            set(self.yearValues.keys())
            | set(trades_by_year.keys())
            | holding_years
            | set(self.unverified_asset_symbols_by_year.keys())
        )

        for key in sorted(years):
            values_obj = self.year(key)
            m = Money()
            if key in fees:
                m.usd = fees[key].usd
                m.eur = fees[key].eur
            values_obj.fee += m

        ret = dict()
        for key in sorted(years):
            yearly_trades = trades_by_year.get(key, [])
            self._checkAssetClassifications(yearly_trades)
            values_obj = self.year(key)
            values_obj.fundTaxReviewRequired = (
                values_obj.fundTaxReviewRequired or key in self.fund_tax_review_years
            )

            values_obj.stockProfits = calculate_stock_profits(
                yearly_trades, self.classifier
            )
            values_obj.stockLosses = calculate_stock_losses(
                yearly_trades, self.classifier
            )
            values_obj.fundGrossProfits = calculate_fund_gross_profits(
                yearly_trades, self.classifier
            )
            values_obj.fundGrossLosses = calculate_fund_gross_losses(
                yearly_trades, self.classifier
            )
            values_obj.fundProfits = calculate_fund_profits(
                yearly_trades, self.classifier
            )
            values_obj.fundLosses = calculate_fund_losses(
                yearly_trades, self.classifier
            )

            values_obj.optionSum = calculate_option_sum(yearly_trades)
            values_obj.longOptionProfits = calculate_long_option_profits(yearly_trades)
            values_obj.longOptionLosses = calculate_long_option_losses(yearly_trades)
            values_obj.longOptionTotalLosses = calculate_long_option_total_losses(
                yearly_trades
            )
            values_obj.shortOptionProfits = calculate_short_option_profits(
                yearly_trades
            )
            values_obj.shortOptionLosses = calculate_short_option_losses(yearly_trades)
            values_obj.optionDifferential = calculate_option_differential(
                yearly_trades
            )
            values_obj.stockFees = -calculate_stock_fees(yearly_trades)
            values_obj.otherFees = -calculate_other_fees(yearly_trades)

            values_obj.z21_termingeschaefsgewinne = Money(
                usd=values_obj.shortOptionProfits.usd + values_obj.longOptionProfits.usd,
                eur=values_obj.shortOptionProfits.eur + values_obj.longOptionProfits.eur,
            )
            values_obj.z24_termingeschaefte_verluste = Money(
                usd=values_obj.shortOptionLosses.usd
                + values_obj.longOptionLosses.usd
                + values_obj.longOptionTotalLosses.usd,
                eur=values_obj.shortOptionLosses.eur
                + values_obj.longOptionLosses.eur
                + values_obj.longOptionTotalLosses.eur,
            )

            ret[key] = values_obj

        self.reconciliation_report = reconcile_pipeline(
            year_values=ret,
            trades_by_year=trades_by_year,
            classifier=self.classifier,
            currency_flows=self._last_currency_flows,
            currency_results=self._last_currency_results,
        )
        return ret
