from decimal import Decimal
import datetime

import pytest

from tastyworksTaxes.currency_gains import realized_currency_results
from tastyworksTaxes.money import Money
from tastyworksTaxes.printer import Printer
from tastyworksTaxes.values import Values

D = datetime.date
START = D(2020, 1, 1)


def results(flows, start=START):
    return realized_currency_results(flows, start)


def test_spending_at_the_acquisition_rate_yields_no_result():
    r = results([(D(2021, 1, 4), 1000, 0.9), (D(2021, 2, 1), -1000, 0.9)])
    assert r.by_year[2021].gains_eur == 0
    assert r.by_year[2021].losses_eur == 0


def test_rising_and_falling_usd_yield_gain_and_loss():
    gain = results([(D(2021, 1, 4), 1000, 0.90), (D(2021, 6, 1), -1000, 0.95)])
    loss = results([(D(2021, 1, 4), 1000, 0.95), (D(2022, 6, 1), -1000, 0.90)])
    assert gain.by_year[2021].gains_eur == Decimal("50")
    assert loss.by_year[2022].losses_eur == Decimal("-50")


def test_first_acquired_usd_is_disposed_first():
    r = results([
        (D(2021, 1, 4), 100, 0.80),
        (D(2021, 2, 1), 100, 0.90),
        (D(2021, 3, 1), -100, 1.00),
    ])
    assert r.by_year[2021].gains_eur == Decimal("20")


def test_balance_counts_as_acquired_when_it_first_earns_interest():
    r = results([
        (D(2019, 1, 2), 100, 0.80),
        (D(2020, 1, 2), 1, 0.90),
        (D(2020, 6, 1), -100, 1.00),
    ])
    assert 2019 not in r.by_year
    assert r.by_year[2020].gains_eur == Decimal("10")


def test_margin_funded_outflow_yields_no_result_and_is_repaid_first():
    r = results([
        (D(2021, 1, 4), -100, 0.9),
        (D(2021, 2, 1), 100, 1.0),
        (D(2021, 3, 1), -50, 1.1),
    ])
    assert r.margin_funded_usd == Decimal("150")
    assert r.by_year == {}


def test_2025_report_puts_currency_result_into_lines_19_and_22():
    values = Values(currencyGains=Money(eur=30), currencyLosses=Money(eur=-80))
    report = Printer(values, [], assessment_year=2025).generateGermanTaxReport()
    assert report.waehrungsergebnis_usd == Decimal("-50")
    assert report.z19_auslaendische_kapitalertraege == Decimal("-50")
    assert report.z22_verluste_ohne_aktienveraeusserungen == Decimal("80")


def test_realizations_match_yearly_gains_and_losses():
    r = results([
        (D(2025, 1, 9), 1000, 0.97),
        (D(2025, 3, 12), -600, 0.92),
        (D(2025, 4, 1), -400, 0.99),
    ], start=D(2025, 1, 9))
    assert len(r.realizations) == 2
    sum_gains = sum((x.result_eur for x in r.realizations if x.result_eur >= 0), Decimal("0"))
    sum_losses = sum((x.result_eur for x in r.realizations if x.result_eur < 0), Decimal("0"))
    assert sum_gains == r.by_year[2025].gains_eur == Decimal("8")
    assert sum_losses == r.by_year[2025].losses_eur == Decimal("-30")


def test_build_usd_cash_flows_skips_corp_actions_and_nets_multileg_orders():
    import pandas as pd
    from tastyworksTaxes.engine.cashflows import build_usd_cash_flows

    df = pd.DataFrame([
        {
            "Date/Time": pd.Timestamp("2025-01-09 10:00:00"),
            "Transaction Code": "Money Movement",
            "Transaction Subcode": "Credit Interest",
            "Description": "INTEREST ON CREDIT BALANCE",
            "Amount": 500.0,
            "Fees": 0.0,
            "Order #": "",
        },
        {
            "Date/Time": pd.Timestamp("2025-02-04 15:00:00"),
            "Transaction Code": "Trade",
            "Transaction Subcode": "Buy to Open",
            "Description": "Long leg",
            "Amount": -2000.0,
            "Fees": 1.0,
            "Order #": "ORD-1",
        },
        {
            "Date/Time": pd.Timestamp("2025-02-04 15:00:00"),
            "Transaction Code": "Trade",
            "Transaction Subcode": "Sell to Open",
            "Description": "Short leg",
            "Amount": 2300.0,
            "Fees": 1.0,
            "Order #": "ORD-1",
        },
        {
            "Date/Time": pd.Timestamp("2025-12-10 08:47:06"),
            "Transaction Code": "Receive Deliver",
            "Transaction Subcode": "Special Dividend",
            "Description": "Strike adjustment",
            "Amount": -275.0,
            "Fees": 0.0,
            "Order #": "",
        },
        {
            "Date/Time": pd.Timestamp("2025-12-10 08:47:06"),
            "Transaction Code": "Receive Deliver",
            "Transaction Subcode": "Special Dividend",
            "Description": "Strike adjustment",
            "Amount": 275.0,
            "Fees": 0.0,
            "Order #": "",
        },
    ])
    start, flows = build_usd_cash_flows(df)
    assert start == D(2025, 1, 9)
    assert [(d, usd) for d, usd, _ in flows] == [
        (D(2025, 1, 9), Decimal("500.0")),
        (D(2025, 2, 4), Decimal("298.0")),
    ]
    r = realized_currency_results(flows, start)
    assert r.margin_funded_usd == Decimal("0")
