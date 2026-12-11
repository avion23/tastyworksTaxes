from datetime import date
from decimal import Decimal
import logging
import re

from tastyworksTaxes.constants import Fields, TransactionCode, TransactionSubcode
from tastyworksTaxes.currency_gains import CurrencyResults, realized_currency_results
from tastyworksTaxes.money import Money, ZERO, convert_usd_to_eur, to_decimal
from tastyworksTaxes.position import PositionType
from tastyworksTaxes.transaction import Transaction

logger = logging.getLogger(__name__)


def record_withholding_refund(
    transaction,
    money: Money,
    year_values,
    *,
    withholding_issuer_symbols: dict[str, set[str]],
    check_classification_fn,
    classifier,
    fund_tax_review_years: set[int],
) -> None:
    if money.usd <= 0:
        raise ValueError(
            "Deposit-booked withholding-tax refund must have a positive amount"
        )
    pay_date = transaction.loc[Fields.DATE_TIME.value].date()
    raw_symbol = str(transaction.loc[Fields.SYMBOL.value]).strip()
    if raw_symbol and raw_symbol.lower() != "nan":
        symbols = {raw_symbol}
    else:
        desc = str(transaction.loc["Description"]).strip().upper()
        symbols = set(withholding_issuer_symbols.get(desc, ()))
    for symbol in sorted(symbols):
        check_classification_fn(symbol, PositionType.stock, pay_date)
        classification = classifier.classify_for_tax(
            symbol, PositionType.stock, pay_date
        )
        if classifier.get_tax_category(classification) == "KAP-INV":
            year_values.fundTaxReviewRequired = True
            fund_tax_review_years.add(pay_date.year)
    year_values.withholdingTaxRefund += money


def record_cash_dividend(
    transaction,
    money: Money,
    year_values,
    *,
    withholding_remaining: dict,
    check_classification_fn,
    classifier,
    fund_tax_review_years: set[int],
) -> None:
    pay_date = transaction.loc[Fields.DATE_TIME.value].date()
    symbol = transaction.getSymbol()
    check_classification_fn(symbol, PositionType.stock, pay_date)
    classification = classifier.classify_for_tax(
        symbol, PositionType.stock, pay_date
    )
    tax_category = classifier.get_tax_category(classification)
    if tax_category not in {"KAP", "KAP-INV"}:
        return
    is_fund = tax_category == "KAP-INV"
    if is_fund:
        year_values.fundTaxReviewRequired = True
        fund_tax_review_years.add(pay_date.year)

    if money.usd < 0:
        key = (transaction.getDate(), symbol)
        remaining = to_decimal(withholding_remaining.get(key, ZERO))
        negative_amount = -money.usd
        withholding_amount = min(negative_amount, remaining)
        withholding_ratio = withholding_amount / negative_amount
        year_values.withholdingTax += Money(
            usd=withholding_amount,
            eur=-money.eur * withholding_ratio,
        )
        year_values.paidDividend += Money(
            usd=-(negative_amount - withholding_amount),
            eur=money.eur * (Decimal("1") - withholding_ratio),
        )
        withholding_remaining[key] = remaining - withholding_amount
        return

    if not is_fund:
        year_values.dividend += money
        return

    exemption = (
        Decimal(classifier.get_exemption_percentage_for(symbol, PositionType.stock, pay_date))
        / Decimal("100")
    )
    taxable = Decimal("1") - exemption
    year_values.fundDistributions += money
    year_values.fundDistributionExempt += Money(
        usd=money.usd * exemption, eur=money.eur * exemption
    )
    year_values.fundDistributionTaxable += Money(
        usd=money.usd * taxable, eur=money.eur * taxable
    )


def apply_money_movement(
    row,
    *,
    year_fn,
    withholding_remaining: dict,
    withholding_issuer_symbols: dict[str, set[str]],
    check_classification_fn,
    classifier,
    fund_tax_review_years: set[int],
) -> None:
    t = Transaction(row)
    m = Money(row=row)
    year_values = year_fn(t.getYear())
    desc = t.loc["Description"]

    match t.loc["Transaction Subcode"]:
        case "Transfer":
            year_values.transfer += m
        case "Withdrawal":
            if isinstance(desc, str) and "Wire Funds Received" in desc:
                year_values.deposit += m
            elif isinstance(desc, str) and re.match(
                r".*FROM \d{2}/\d{2} THRU \d{2}/\d{2} @.*", desc
            ):
                year_values.debitInterest += m
            else:
                year_values.withdrawal += m
        case "Balance Adjustment":
            year_values.balanceAdjustment += m
        case "Fee":
            year_values.fee += m
        case "Deposit":
            symbol_text = str(t.loc["Symbol"]).strip()
            has_symbol = bool(symbol_text) and symbol_text.lower() != "nan"
            norm_desc = str(desc).strip().upper() if isinstance(desc, str) else ""
            if desc == "INTEREST ON CREDIT BALANCE":
                year_values.creditInterest += m
            elif has_symbol or norm_desc in withholding_issuer_symbols:
                # Tastytrade books prior-year US NRA withholding-tax refunds
                # as a Deposit carrying the security symbol or trust issuer.
                record_withholding_refund(
                    t,
                    m,
                    year_values,
                    withholding_issuer_symbols=withholding_issuer_symbols,
                    check_classification_fn=check_classification_fn,
                    classifier=classifier,
                    fund_tax_review_years=fund_tax_review_years,
                )
            else:
                year_values.deposit += m
        case "Credit Interest":
            year_values.creditInterest += m
        case "Debit Interest":
            year_values.debitInterest += m
        case "Special Dividend":
            if t.isOption():
                return
            record_cash_dividend(
                t,
                m,
                year_values,
                withholding_remaining=withholding_remaining,
                check_classification_fn=check_classification_fn,
                classifier=classifier,
                fund_tax_review_years=fund_tax_review_years,
            )
        case "Dividend":
            record_cash_dividend(
                t,
                m,
                year_values,
                withholding_remaining=withholding_remaining,
                check_classification_fn=check_classification_fn,
                classifier=classifier,
                fund_tax_review_years=fund_tax_review_years,
            )
        case "Fully Paid Stock Lending Income":
            year_values.securitiesLendingIncome += m
        case _:
            raise ValueError("Unsupported transaction subcode in input history")


def prepare_dividend_withholding(chronological_history) -> tuple[dict, dict[str, set[str]]]:
    cash_dividend_rows = (
        chronological_history[Fields.TRANSACTION_SUBCODE.value] == "Dividend"
    ) | (
        (
            chronological_history[Fields.TRANSACTION_SUBCODE.value]
            == TransactionSubcode.SPECIAL_DIVIDEND.value
        )
        & ~chronological_history[Fields.CALL_PUT.value].isin(["C", "P"])
    )
    dividends = chronological_history.loc[cash_dividend_rows]
    if dividends.empty:
        return {}, {}
    dividend_dates = dividends[Fields.DATE_TIME.value].dt.date.astype(str)
    amounts = dividends.assign(_pay_date=dividend_dates).groupby(
        ["_pay_date", Fields.SYMBOL.value]
    )[Fields.AMOUNT.value]
    withholding_remaining = {
        key: min(
            sum((to_decimal(v) for v in values if v > 0), ZERO),
            -sum((to_decimal(v) for v in values if v < 0), ZERO),
        )
        for key, values in amounts
        if (values > 0).any() and (values < 0).any()
    }
    issuer_symbols: dict[str, set[str]] = {}
    for _, div_row in dividends.loc[dividends[Fields.AMOUNT.value] < 0].iterrows():
        div_desc = str(div_row["Description"]).strip().upper()
        div_sym = str(div_row[Fields.SYMBOL.value]).strip()
        if div_desc and div_desc != "NAN" and div_sym and div_sym.lower() != "nan":
            issuer_symbols.setdefault(div_desc, set()).add(div_sym)
    return withholding_remaining, issuer_symbols


_NON_CASH_RECEIVE_DELIVER_SUBCODES = frozenset({
    TransactionSubcode.REVERSE_SPLIT.value,
    TransactionSubcode.SYMBOL_CHANGE.value,
    TransactionSubcode.STOCK_MERGER.value,
    TransactionSubcode.SPECIAL_DIVIDEND.value,
})


def build_usd_cash_flows(
    chronological_history,
) -> tuple[date | None, list[tuple[date, Decimal, Decimal]]]:
    subcode = chronological_history[Fields.TRANSACTION_SUBCODE.value]
    interest_rows = (subcode == "Credit Interest") | (
        (subcode == "Deposit")
        & (chronological_history["Description"] == "INTEREST ON CREDIT BALANCE")
    )
    if not interest_rows.any():
        return None, []
    interest_start = chronological_history.loc[
        interest_rows, Fields.DATE_TIME.value
    ].min().date()
    fees = chronological_history["Fees"].fillna(ZERO)
    has_tx_code = Fields.TRANSACTION_CODE.value in chronological_history.columns
    tx_codes = (
        chronological_history[Fields.TRANSACTION_CODE.value]
        if has_tx_code
        else [""] * len(chronological_history)
    )
    has_order_col = "Order #" in chronological_history.columns
    order_ids = (
        chronological_history["Order #"]
        if has_order_col
        else [None] * len(chronological_history)
    )

    entries: list[list] = []
    order_buckets: dict[tuple[date, str], int] = {}
    for moment, tx_code, tx_subcode, amount, fee, order_id in zip(
        chronological_history[Fields.DATE_TIME.value],
        tx_codes,
        subcode,
        chronological_history[Fields.AMOUNT.value],
        fees,
        order_ids,
    ):
        if (
            tx_code == TransactionCode.RECEIVE_DELIVER.value
            and tx_subcode in _NON_CASH_RECEIVE_DELIVER_SUBCODES
        ):
            continue
        delta = to_decimal(amount) - to_decimal(fee)
        if delta == 0:
            continue
        flow_date = moment.date()
        order_key_str = "" if order_id is None else str(order_id).strip()
        if order_key_str.lower() == "nan":
            order_key_str = ""
        if tx_code == TransactionCode.TRADE.value and order_key_str:
            bucket_key = (flow_date, order_key_str)
            idx = order_buckets.get(bucket_key)
            if idx is None:
                order_buckets[bucket_key] = len(entries)
                entries.append([flow_date, delta])
            else:
                entries[idx][1] += delta
        else:
            entries.append([flow_date, delta])

    flows = [
        (flow_date, delta, convert_usd_to_eur(Decimal("1"), flow_date))
        for flow_date, delta in entries
        if delta != 0
    ]
    return interest_start, flows


def record_currency_results(
    chronological_history,
    *,
    year_fn,
) -> tuple[list[tuple[date, Decimal, Decimal]], CurrencyResults | None]:
    interest_start, flows = build_usd_cash_flows(chronological_history)
    if interest_start is None:
        return [], None
    results = realized_currency_results(flows, interest_start)
    for year, result in results.by_year.items():
        year_values = year_fn(year)
        year_values.currencyGains += Money(eur=result.gains_eur)
        year_values.currencyLosses += Money(eur=result.losses_eur)
    if results.margin_funded_usd:
        logger.warning(
            "%.2f USD of outflows exceeded the held USD balance (margin); "
            "no currency result was computed for them",
            float(results.margin_funded_usd),
        )
    return flows, results
