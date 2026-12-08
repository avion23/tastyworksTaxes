from decimal import Decimal
import re

from tastyworksTaxes.money import Money
from tastyworksTaxes.printer import Printer
from tastyworksTaxes.values import Values


def test_rendered_reports_disclose_fees_and_reconcile_option_details():
    values = Values(
        deposit=Money(eur=-0.004),
        fee=Money(usd=-5, eur=-4),
        stockFees=Money(usd=-1.25, eur=-1),
        otherFees=Money(usd=-3.75, eur=-3),
        shortOptionProfits=Money(eur=10),
        shortOptionLosses=Money(eur=-2),
        longOptionProfits=Money(eur=20),
        longOptionLosses=Money(eur=-5),
        longOptionTotalLosses=Money(eur=-12.34),
    )

    printer = Printer(values, [])
    german_report = printer.generateGermanTaxReport()
    german = str(german_report)

    assert (
        german_report.brokergebuehren,
        german_report.alle_gebuehren_in_usd,
        german_report.alle_gebuehren_in_euro,
        german_report.zusatzliche_ordergebuehren,
    ) == (-1, -5, -4, -3)
    assert (
        german_report.long_optionen_gewinne
        + german_report.long_optionen_verluste
        + german_report.long_optionen_verfallverluste
        == german_report.long_optionen_gesamt
        == Decimal("2.66")
    )
    assert re.search(
        r"Aktiengebühren \(Info; bereits im Nettoergebnis\)\s+-1,00", german
    )
    assert re.search(
        r"Optionsgebühren \(Info; bereits im Nettoergebnis\)\s+-3,00", german
    )
    assert german_report.einzahlungen == Decimal("-0.004")
    assert "-0,00" not in german
