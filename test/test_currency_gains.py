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
