

from decimal import Decimal
import os
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from tastyworksTaxes.money import Money
from tastyworksTaxes.printer import GermanTaxReport, Printer, _format_german_number
from tastyworksTaxes.values import Values


def test_german_number_formatting_is_locale_independent():
    assert _format_german_number(1234.5) == "1.234,50"
    assert _format_german_number(-1234.5) == "-1.234,50"


def test_german_tax_report_uses_german_number_format():
    rendered = str(GermanTaxReport(einzahlungen=1234.5, auszahlungen=-12.5))
    lines = rendered.splitlines()
    einzahlungen_line = next(line for line in lines if line.startswith("Einzahlungen"))
    auszahlungen_line = next(line for line in lines if line.startswith("Auszahlungen"))

    assert einzahlungen_line.split() == ["Einzahlungen", "1.234,50"]
    assert auszahlungen_line.split() == ["Auszahlungen", "-12,50"]
    assert "1,234.50" not in rendered


def test_tax_reports_use_existing_long_option_fields():
    values = Values()
    values.longOptionProfits = Money(eur=20.0, usd=22.0)
    values.longOptionLosses = Money(eur=-5.0, usd=-5.5)
    values.longOptionTotalLosses = Money(eur=-12.34, usd=-13.0)
    printer = Printer(values, [])

    german_report = printer.generateGermanTaxReport()

    assert german_report.long_optionen_gewinne == Decimal("20.0")
    assert german_report.long_optionen_verluste == Decimal("-5.0")
    assert german_report.long_optionen_gesamt == Decimal("2.66")


def test_tax_reports_keep_gross_dividends_and_withholding_separate():
    values = Values()
    values.dividend = Money(eur=100.0, usd=110.0)
    values.paidDividend = Money(eur=-5.0, usd=-5.5)
    values.withholdingTax = Money(eur=15.0, usd=16.5)

    printer = Printer(values, [])
    german = printer.generateGermanTaxReport()

    assert (german.dividenden, german.bezahlte_dividenden, german.quellensteuer_z41) == (100.0, -5.0, 15.0)
