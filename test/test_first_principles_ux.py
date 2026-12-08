from datetime import date
from decimal import Decimal
import logging
import subprocess
import sys

import pandas as pd
import pytest

from tastyworksTaxes.currency_gains import CurrencyResult, CurrencyResults
from tastyworksTaxes.engine.reconciliation import (
    ReconciliationError,
    reconcile_pipeline,
)
from tastyworksTaxes.fifo_processor import TradeResult
from tastyworksTaxes.history import History
from tastyworksTaxes.main import main
from tastyworksTaxes.money import Money, convert_usd_to_eur, to_decimal
from tastyworksTaxes.position import PositionType
from tastyworksTaxes.printer import Printer, _round_for_presentation
from tastyworksTaxes.tasty import Tasty
from tastyworksTaxes.values import Values
from test.broker_csv import BROKER_COLUMNS, broker_row, stock_trade, write_broker_csv


def test_decimal_precision_avoids_binary_float_drift():
    m1 = Money(eur=0.1, usd=0.1)
    m2 = Money(eur=0.2, usd=0.2)
    total = m1 + m2 - Money(eur=0.3, usd=0.3)
    assert total.eur == Decimal("0")
    assert total.usd == Decimal("0")
    assert isinstance(convert_usd_to_eur(Decimal("10.00"), date(2025, 1, 10)), Decimal)
    assert _round_for_presentation(Decimal("1.005")) == Decimal("1.01")
    assert _round_for_presentation(Decimal("-0.004")) == Decimal("0.00")
    assert to_decimal(Decimal("12.345")) == Decimal("12.345")


def test_multifile_overlap_deduplication_preserves_intrafile_split_fills(tmp_path, caplog):
    metu_fill = stock_trade(
        **{
            "Date": "2025-12-31T13:24:04-0300",
            "Sub Type": "Sell to Close",
            "Action": "SELL_TO_CLOSE",
            "Symbol": "METU",
            "Description": "Sold 150 METU @ 32.39",
            "Value": "4,858.50",
            "Quantity": "150",
            "Average Price": "32.39",
            "Commissions": "0.00",
            "Fees": "-0.14",
            "Root Symbol": "METU",
            "Underlying Symbol": "METU",
            "Order #": "429724759",
        }
    )
    # Same UTC instant expressed in +0100 vs -0300 across exports.
    shared_buy_cet = stock_trade(
        **{
            "Date": "2025-10-30T21:19:21+0100",
            "Sub Type": "Buy to Open",
            "Action": "BUY_TO_OPEN",
            "Symbol": "METU",
            "Description": "Bought 300 METU @ 33.84",
            "Value": "-10,152.00",
            "Quantity": "300",
            "Average Price": "-33.84",
            "Commissions": "0.00",
            "Fees": "-0.24",
            "Root Symbol": "METU",
            "Underlying Symbol": "METU",
            "Order #": "417558575",
        }
    )
    shared_buy_brt = dict(shared_buy_cet, Date="2025-10-30T17:19:21-0300")
    extra_interest = broker_row(
        **{
            "Date": "2025-12-31T18:00:00-0300",
            "Sub Type": "Credit Interest",
            "Value": "1.25",
            "Description": "INTEREST ON CREDIT BALANCE",
        }
    )

    file_a = tmp_path / "export_a_20col.csv"
    file_b = tmp_path / "export_b_21col.csv"
    write_broker_csv(file_a, [shared_buy_cet, metu_fill, metu_fill])

    cols_with_total = list(BROKER_COLUMNS)
    cols_with_total.insert(cols_with_total.index("Currency"), "Total")
    rows_b = []
    for r in [shared_buy_brt, metu_fill, metu_fill, extra_interest]:
        row_copy = dict(r)
        row_copy["Total"] = row_copy["Value"]
        rows_b.append(row_copy)
    pd.DataFrame(rows_b, columns=cols_with_total).to_csv(file_b, index=False)

    with caplog.at_level(logging.WARNING, logger="tastyworksTaxes.history"):
        combined = History.fromFiles([file_a, file_b])

    # File A has 3 rows, File B has 4 rows, 3 overlap -> 4 unique rows kept (including 2 METU fills).
    assert len(combined) == 4
    assert combined.overlap_removed == 3
    metu_sells = combined[combined["Transaction Subcode"] == "Sell to Close"]
    assert len(metu_sells) == 2
    assert metu_sells["Quantity"].sum() == Decimal("300")
    assert "Removed 3 overlapping duplicate row(s) across 2 input files" in caplog.text


def test_intrafile_identical_non_trade_rows_emit_warning(tmp_path, caplog):
    dup_dividend = broker_row(
        **{
            "Date": "2025-05-01T12:00:00+0000",
            "Sub Type": "Dividend",
            "Symbol": "AAPL",
            "Instrument Type": "Equity",
            "Value": "10.00",
            "Description": "APPLE INC",
            "Root Symbol": "AAPL",
            "Underlying Symbol": "AAPL",
        }
    )
    csv_path = tmp_path / "dup_div.csv"
    write_broker_csv(csv_path, [dup_dividend, dup_dividend])

    with caplog.at_level(logging.WARNING, logger="tastyworksTaxes.history"):
        hist = History.fromFile(csv_path)

    assert len(hist) == 2
    assert "byte-identical non-trade row(s)" in caplog.text


def test_reconciliation_passes_on_valid_pipeline_and_fails_closed_on_mismatch():
    tasty = Tasty()
    trade = TradeResult(
        symbol="AAPL",
        position_type=PositionType.stock,
        opening_date="2025-01-10 10:00:00",
        closing_date="2025-02-10 10:00:00",
        quantity=Decimal("10"),
        profit_usd=Decimal("100"),
        profit_eur=Decimal("90"),
        fees_usd=Decimal("2"),
        fees_eur=Decimal("1.80"),
        worthless_expiry=False,
    )
    values = Values(
        stockProfits=Money(usd=Decimal("98"), eur=Decimal("88.20")),
        stockFees=Money(usd=Decimal("-2"), eur=Decimal("-1.80")),
    )
    report = reconcile_pipeline(
        year_values={2025: values},
        trades_by_year={2025: [trade]},
        classifier=tasty.classifier,
        currency_flows=[
            (date(2025, 1, 2), Decimal("100"), Decimal("0.9")),
            (date(2025, 2, 2), Decimal("-40"), Decimal("0.92")),
        ],
        currency_results=CurrencyResults(
            by_year={2025: CurrencyResult(gains_eur=Decimal("0.8"), losses_eur=Decimal("0"))},
            margin_funded_usd=Decimal("0"),
            ending_usd_lots=Decimal("60"),
            ending_usd_debt=Decimal("0"),
        ),
    )
    assert report.passed is True
    assert report.max_eur_diff == Decimal("0")
    assert report.max_usd_diff == Decimal("0")

    # Tamper with stockProfits -> must raise ReconciliationError.
    bad_values = Values(
        stockProfits=Money(usd=Decimal("98"), eur=Decimal("88.25")),
        stockFees=Money(usd=Decimal("-2"), eur=Decimal("-1.80")),
    )
    with pytest.raises(ReconciliationError, match="Year 2025 stock EUR"):
        reconcile_pipeline(
            year_values={2025: bad_values},
            trades_by_year={2025: [trade]},
            classifier=tasty.classifier,
            currency_flows=[],
            currency_results=None,
        )

    # Tamper with USD ending lots -> must raise ReconciliationError.
    with pytest.raises(ReconciliationError, match="USD cashflow ledger conservation"):
        reconcile_pipeline(
            year_values={2025: values},
            trades_by_year={2025: [trade]},
            classifier=tasty.classifier,
            currency_flows=[(date(2025, 1, 2), Decimal("100"), Decimal("0.9"))],
            currency_results=CurrencyResults(
                by_year={},
                margin_funded_usd=Decimal("0"),
                ending_usd_lots=Decimal("99"),
                ending_usd_debt=Decimal("0"),
            ),
        )

    # Tamper with fees -> must raise ReconciliationError.
    bad_fee_values = Values(
        stockProfits=Money(usd=Decimal("98"), eur=Decimal("88.20")),
        stockFees=Money(usd=Decimal("-1"), eur=Decimal("-1.80")),
    )
    with pytest.raises(ReconciliationError, match="closed-trade fees USD"):
        reconcile_pipeline(
            year_values={2025: bad_fee_values},
            trades_by_year={2025: [trade]},
            classifier=tasty.classifier,
            currency_flows=[],
            currency_results=None,
        )


def test_fx_mode_include_vs_exclude_and_aligned_sections():
    values = Values(
        dividend=Money(eur=Decimal("100")),
        shortOptionProfits=Money(eur=Decimal("200")),
        shortOptionLosses=Money(eur=Decimal("-50")),
        z21_termingeschaefsgewinne=Money(eur=Decimal("200")),
        z24_termingeschaefte_verluste=Money(eur=Decimal("-50")),
        currencyGains=Money(eur=Decimal("30")),
        currencyLosses=Money(eur=Decimal("-80")),
    )
    included = Printer(values, [], assessment_year=2025, include_fx=True).generateGermanTaxReport()
    excluded = Printer(values, [], assessment_year=2025, include_fx=False).generateGermanTaxReport()

    # Include FX: Z19 = 100 + 200 - 50 + 30 - 80 = 200; Z22 = 50 + 80 = 130.
    assert included.z19_auslaendische_kapitalertraege == Decimal("200")
    assert included.z22_verluste_ohne_aktienveraeusserungen == Decimal("130")
    rendered_inc = str(included)
    assert "--- Anlage KAP (VZ 2025: Eintragung für diesen Broker) ---" in rendered_inc
    assert "Info: Z19 ohne Währungsergebnis" in rendered_inc
    assert "Prüfsumme Z19" in rendered_inc

    # Exclude FX: Z19 = 100 + 200 - 50 = 250; Z22 = 50.
    assert excluded.z19_auslaendische_kapitalertraege == Decimal("250")
    assert excluded.z22_verluste_ohne_aktienveraeusserungen == Decimal("50")
    rendered_exc = str(excluded)
    assert "(Rn. 131; nicht in Z19/Z22 enthalten, --fx-mode exclude)" in rendered_exc
    assert "Info: Z19 ohne Währungsergebnis" not in rendered_exc

    # Verify vertical alignment of numeric column across all sections.
    numeric_lines = [
        line for line in rendered_exc.splitlines()
        if line and not line.startswith("---") and not line.startswith("NOTE") and "," in line[-6:]
    ]
    assert len(numeric_lines) > 10
    assert len({len(line) for line in numeric_lines}) == 1


def test_cli_year_filter_fx_mode_and_quiet_default_logging(tmp_path, monkeypatch, capsys):
    csv_path = tmp_path / "tx.csv"
    write_broker_csv(
        csv_path,
        [
            broker_row(
                **{
                    "Date": "2024-06-10T15:00:00+0000",
                    "Sub Type": "Credit Interest",
                    "Value": "10.00",
                    "Description": "INTEREST ON CREDIT BALANCE",
                }
            ),
            stock_trade(
                **{
                    "Date": "2025-02-03T15:00:00+0000",
                    "Sub Type": "Buy to Open",
                    "Action": "BUY_TO_OPEN",
                    "Symbol": "AAPL",
                    "Description": "Bought 1 AAPL @ 100",
                    "Value": "-100.00",
                    "Quantity": "1",
                    "Average Price": "100.00",
                    "Fees": "0.00",
                    "Root Symbol": "AAPL",
                    "Underlying Symbol": "AAPL",
                    "Order #": "1",
                }
            ),
            stock_trade(
                **{
                    "Date": "2025-05-05T15:00:00+0000",
                    "Sub Type": "Sell to Close",
                    "Action": "SELL_TO_CLOSE",
                    "Symbol": "AAPL",
                    "Description": "Sold 1 AAPL @ 110",
                    "Value": "110.00",
                    "Quantity": "1",
                    "Average Price": "110.00",
                    "Fees": "0.00",
                    "Root Symbol": "AAPL",
                    "Underlying Symbol": "AAPL",
                    "Order #": "2",
                }
            ),
        ],
    )

    # Default run with --year 2025 --fx-mode exclude: quiet logging + only 2025 + PASS reconciliation.
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tastyworksTaxes.main",
            "--year",
            "2025",
            "--fx-mode",
            "exclude",
            str(csv_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "Values for year 2025 in Euro:" in result.stdout
    assert "Values for year 2024 in Euro:" not in result.stdout
    assert "Opened position" not in result.stdout
    assert "Opened position" not in result.stderr
    assert "Closed position" not in result.stderr
    assert "--fx-mode exclude" in result.stdout
    assert "Plausibilitäts- & Abstimmungsprüfung: PASS" in result.stdout

    # Unknown year fails clearly naming available years.
    bad_year = subprocess.run(
        [
            sys.executable,
            "-m",
            "tastyworksTaxes.main",
            "--year",
            "2099",
            str(csv_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_year.returncode == 2
    assert "2099" in bad_year.stderr
    assert "2024, 2025" in bad_year.stderr

    # Verbose flag emits debug logs.
    monkeypatch.setattr("sys.argv", ["tastyworks-taxes", "-v", "--year", "2025", str(csv_path)])
    with monkeypatch.context() as mp:
        root_logger = logging.getLogger()
        old_level = root_logger.level
        old_handlers = list(root_logger.handlers)
        root_logger.handlers.clear()
        try:
            main()
            assert root_logger.level == logging.DEBUG
        finally:
            root_logger.setLevel(old_level)
            root_logger.handlers[:] = old_handlers
