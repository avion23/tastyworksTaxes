from decimal import Decimal
import json
import os
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

import pytest

from tastyworksTaxes.asset_classifier import AssetClassifier
from tastyworksTaxes.fifo_processor import TradeResult
from tastyworksTaxes.money import Money
from tastyworksTaxes.position import PositionType
from tastyworksTaxes.printer import GermanTaxReport, Printer
from tastyworksTaxes.trade_calculator import calculate_fund_profits, calculate_stock_profits
from tastyworksTaxes.values import Values


def stock_trade(symbol, profit_eur, closing_date="2024-01-02"):
    return TradeResult(
        symbol=symbol, position_type=PositionType.stock,
        opening_date="2024-01-01", closing_date=closing_date, quantity=1,
        profit_usd=profit_eur, profit_eur=profit_eur, fees_usd=0, fees_eur=0,
        worthless_expiry=False, strike=None, expiry=None,
    )


def test_trade_date_controls_effective_fund_routing(tmp_path):
    registry = tmp_path / "assets.csv"
    registry.write_text(
        "symbol,classification,tax_category,teilfreistellung_pct,verified,effective_from,effective_to,evidence\n"
        "TEST,EQUITY_ETF,KAP-INV,30,true,2020-01-01,2020-12-31,Prospectus\n",
        encoding="utf-8",
    )
    classifier = AssetClassifier(registry)
    active = stock_trade("TEST", 100, "2020-06-01")
    expired = stock_trade("TEST", 100, "2021-06-01")

    assert calculate_fund_profits([active, expired], classifier).eur == 70
    assert calculate_stock_profits([active, expired], classifier).eur == 100


def test_annual_reports_reconcile_all_calculated_categories():
    values = Values(
        deposit=Money(eur=200), withdrawal=Money(eur=-50),
        fee=Money(usd=-5, eur=-4), stockFees=Money(eur=-1),
        otherFees=Money(eur=-3),
        stockProfits=Money(eur=10), stockLosses=Money(eur=-3),
        fundProfits=Money(eur=20), fundLosses=Money(eur=-4),
        fundDistributions=Money(eur=8), fundDistributionExempt=Money(eur=2.4),
        fundDistributionTaxable=Money(eur=5.6), dividend=Money(eur=7),
        paidDividend=Money(eur=-1), withholdingTax=Money(eur=3),
        creditInterest=Money(eur=1), debitInterest=Money(eur=-0.5),
        securitiesLendingIncome=Money(eur=2),
        shortOptionProfits=Money(eur=9), shortOptionLosses=Money(eur=-2),
        longOptionProfits=Money(eur=6), longOptionLosses=Money(eur=-1),
        longOptionTotalLosses=Money(eur=-2),
        z21_termingeschaefsgewinne=Money(eur=15),
        z24_termingeschaefte_verluste=Money(eur=-5),
    )

    printer = Printer(values, [])
    german = printer.generateGermanTaxReport()

    assert german.aktien_gesamt == german.aktiengewinne_z20 + german.aktienverluste_z23 == 7
    assert german.anlage_kap_inv == (
        german.investmentfondsgewinne
        + german.investmentfondsverluste
        + german.fondsausschuettungen_steuerpflichtig
    ) == Decimal("21.6")
    assert german.stillhalter_gesamt == german.stillhalter_gewinne + german.stillhalter_verluste == 7
    assert german.long_optionen_gesamt == (
        german.long_optionen_gewinne
        + german.long_optionen_verluste
        + german.long_optionen_verfallverluste
    ) == 3
    assert german.zinsen_gesamt == german.zinseinnahmen + german.zinsausgaben == Decimal("0.5")
    # Line 19 holds stock and option results, but no fund income (KAP-INV).
    assert german.z19_auslaendische_kapitalertraege == Decimal("27.0")
    assert (
        german.brokergebuehren,
        german.alle_gebuehren_in_usd,
        german.alle_gebuehren_in_euro,
        german.zusatzliche_ordergebuehren,
    ) == (-1, -5, -4, -3)


def test_corporate_actions_resource_is_packaged_with_the_module():
    resource = files("tastyworksTaxes").joinpath("corporate_actions.csv")
    assert resource.is_file()
    assert "USO" in resource.read_text(encoding="utf-8")


def test_values_string_is_structured_json_with_every_annual_value():
    values = Values(
        dividend=Money(usd=11, eur=10),
        longOptionTotalLosses=Money(usd=-13, eur=-12.34),
    )

    rendered = str(values)
    decoded = json.loads(rendered)

    assert not rendered.startswith('"')
    assert set(decoded) == set(values.__dataclass_fields__)
    assert decoded["dividend"] == {"eur": 10, "usd": 11}
    assert decoded["longOptionTotalLosses"] == {"eur": -12.34, "usd": -13}


def test_reports_do_not_render_uncalculated_tax_totals_as_zero():
    printer = Printer(Values(), [])
    german = str(printer.generateGermanTaxReport())

    assert "KAP+KAP-INV" not in german
    assert "KErSt+Soli" not in german
    assert "Soli/KESt are not computed" in german


def test_vz_2025_uses_official_kap_lines_and_excludes_kap_inv():
    values = Values(
        dividend=Money(eur=100),
        creditInterest=Money(eur=20),
        debitInterest=Money(eur=-7.5),
        securitiesLendingIncome=Money(eur=15),
        stockProfits=Money(eur=40),
        stockLosses=Money(eur=-30),
        fundGrossProfits=Money(eur=100),
        fundGrossLosses=Money(eur=-20),
        fundProfits=Money(eur=70),
        fundLosses=Money(eur=-15),
        fundDistributions=Money(eur=80),
        fundDistributionExempt=Money(eur=30),
        fundDistributionTaxable=Money(eur=50),
        withholdingTaxRefund=Money(eur=12.53),
        z21_termingeschaefsgewinne=Money(eur=50),
        z24_termingeschaefte_verluste=Money(eur=-60),
        fundTaxReviewRequired=True,
    )

    report = Printer(values, [], assessment_year=2025).generateGermanTaxReport()
    rendered = str(report)

    # 100 + 20 + 15 + (40 - 30) + (50 - 60); excludes debitInterest, KAP-INV, and WHT refund.
    assert report.z19_auslaendische_kapitalertraege == Decimal("135")
    assert report.zinsausgaben == Decimal("-7.5")
    assert report.quellensteuer_erstattung == Decimal("12.53")
    assert report.z22_verluste_ohne_aktienveraeusserungen == Decimal("60")
    assert report.aktienverluste_z23 == Decimal("30")
    assert report.fondveraeusserungsgewinne_brutto == Decimal("100")
    assert report.fondveraeusserungsverluste_brutto == Decimal("-20")
    assert report.anlage_kap_inv == Decimal("105")  # diagnostic post-exemption subtotal
    assert "--- Anlage KAP (VZ 2025: Eintragung für diesen Broker) ---" in rendered
    assert "--- Anlage KAP-INV (Investmentfonds — manuelle Prüfung) ---" in rendered
    assert "--- Aufschlüsselung Kapitalerträge (Detail) ---" in rendered
    assert "--- Nicht abziehbar / Nachrichtlich / Diagnose ---" in rendered
    assert "Z21 Termingeschäfte" not in rendered
    assert "Z24 Termingeschäftsverluste" not in rendered
    assert "Zinsausgaben (Info; nicht abziehbar § 20 Abs. 9 EStG)" in rendered
    assert "Diagnose: Zinsen netto (Z19 nutzt nur Zinseinnahmen)" in rendered
    assert "Quellensteuer-Erstattung (Vorjahr/Z41 prüfen, nicht Z8/Z19)" in rendered
    assert "12,53" in rendered
    assert "Diagnose: ehemalige Zeile 21" in rendered
    assert "Diagnose: ehemalige Zeile 24" in rendered
    assert "KAP-INV NOT FILING-READY" in rendered
    assert "Vorabpauschale" in rendered


def test_non_2025_mapping_preserves_values_but_is_not_filing_ready():
    values = Values(
        dividend=Money(eur=135),
        fundDistributionTaxable=Money(eur=50),
        stockLosses=Money(eur=-30),
    )

    report = Printer(values, []).generateGermanTaxReport()
    rendered = str(report)

    assert report.z19_auslaendische_kapitalertraege == 105
    assert report.aktienverluste_z23 == -30
    assert "ASSESSMENT YEAR UNSPECIFIED" in rendered
    assert "NOT FILING-READY" in rendered


def test_package_import_from_arbitrary_cwd_does_not_mutate_sys_path(tmp_path):
    package_root = Path(__file__).resolve().parents[1]
    code = """
import sys
before = list(sys.path)
import tastyworksTaxes.printer
import tastyworksTaxes.values
assert sys.path == before, (before, sys.path)
"""
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(package_root)

    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env=environment,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("assessment_year", [None, 2024])
def test_non_2025_german_render_preserves_legacy_labels_and_order(assessment_year):
    expected_labels = [
        'Z19 Ausländische Kapitalerträge',
        'Aktiengewinne Z20',
        'Aktienverluste Z23',
        'Quellensteuer Z41',
        'Z21 Termingeschäfte+Stillhalter',
        'Z24 Termingeschäftsverluste',
        'Fondsausschüttungen brutto',
        'Fondsausschüttungen steuerfrei',
        'Fondsausschüttungen steuerpflichtig',
        'KAP-INV Fonds-Veräußerungsgewinne brutto',
        'KAP-INV Fonds-Veräußerungsverluste brutto',
        'Investmentfondsgewinne',
        'Investmentfondsverluste',
        'Anlage KAP-INV',
        'Aktien Gesamt',
        'Stillhalter Gewinne',
        'Stillhalter Verluste',
        'Stillhalter Gesamt',
        'Long-Optionen-Gewinne',
        'Long-Optionen-Verluste',
        'Long-Optionen-Verluste aus wertlosem Verfall',
        'Long-Optionen-Gesamt',
        'Dividenden',
        'bezahlte Dividenden',
        'Zinseinnahmen',
        'Wertpapierleihe Einkommen',
        'Währungsergebnis USD (Rn. 131)',
        'Zinsausgaben',
        'Zinsen insgesamt',
        'Quellensteuer-Erstattung (Vorjahr/Z41 prüfen, nicht Z8/Z19)',
        'Einzahlungen',
        'Auszahlungen',
        'Aktiengebühren (Info; bereits im Nettoergebnis)',
        'Optionsgebühren (Info; bereits im Nettoergebnis)',
        'Alle Gebühren in USD (Info; Handelsgebühren bereits im Nettoergebnis)',
        'Alle Gebühren in EUR (Info; Handelsgebühren bereits im Nettoergebnis)',
    ]

    rendered = str(
        Printer(Values(), [], assessment_year=assessment_year).generateGermanTaxReport()
    )
    lines = rendered.splitlines()
    assert "--- Anlage KAP ---" in lines
    assert "--- Anlage KAP-INV (Investmentfonds — manuelle Prüfung) ---" in lines
    assert "--- Aufschlüsselung Kapitalerträge (Detail) ---" in lines
    assert "--- Nicht abziehbar / Nachrichtlich / Diagnose ---" in lines

    positions = [
        next(idx for idx, line in enumerate(lines) if line.startswith(label))
        for label in expected_labels
    ]
    assert positions == sorted(positions)
    # Every numeric column aligns vertically on the same right edge.
    value_lines = [line for line in lines if line.endswith("0,00")]
    assert len({len(line) for line in value_lines}) == 1

