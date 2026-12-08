from tastyworksTaxes.values import Values
from dataclasses_json import dataclass_json
from dataclasses import dataclass
import logging

logger = logging.getLogger(__name__)


def _round_for_presentation(value: float) -> float:
    """Round only rendered values and normalize rounded negative zero."""
    rounded = round(value, 2)
    return 0.0 if rounded == 0 else rounded


def _format_german_number(value: float) -> str:
    """Format a number deterministically without changing process-wide locale."""
    value = _round_for_presentation(value)
    return f"{value:,.2f}".translate(str.maketrans({",": ".", ".": ","}))


def _format_report_line(label: str, value: float, width: int = 40) -> str:
    """Helper to format tax report lines consistently"""
    value = _round_for_presentation(value)
    return f"{label:<{width}}{value: .2f}\n"


def _format_german_report_line(label: str, value: float, width: int = 40) -> str:
    value = _round_for_presentation(value)
    formatted = _format_german_number(abs(value))
    sign = "-" if value < 0 else " "
    gap = " " if sign == "-" and len(label) >= width else ""
    return f"{label:<{width}}{gap}{sign}{formatted}\n"


def _kap_fields(values: Values) -> tuple[float, float, float]:
    """Return KAP lines 19, 22 and 23 (VZ 2025 numbering) using form signs.

    Line 19 has had the same content since the 2018 investment tax reform:
    all foreign capital income including stock and option results, without
    fund income (Anlage KAP-INV). Older years number lines 20-24 differently.

    The BFinV VZ 2025 Anlage KAP instructions require foreign disposal results
    in line 19 and repeat losses as positive amounts in lines 22/23. Fund income
    belongs to Anlage KAP-INV and is therefore absent here.
    Official form: https://www.formulare-bfinv.de/ffw/action/invoke.do?id=034024_25
    Law: https://www.gesetze-im-internet.de/estg/__20.html
    Transition: https://www.gesetze-im-internet.de/estg/__52.html
    """
    line_19 = sum((
        values.dividend.eur,
        values.creditInterest.eur,
        values.securitiesLendingIncome.eur,
        values.stockProfits.eur,
        values.stockLosses.eur,
        values.z21_termingeschaefsgewinne.eur,
        values.z24_termingeschaefte_verluste.eur,
        values.currencyGains.eur,
        values.currencyLosses.eur,
    ))
    line_22 = (
        max(0.0, -values.z24_termingeschaefte_verluste.eur)
        - values.currencyLosses.eur
    )
    line_23 = max(0.0, -values.stockLosses.eur)
    return line_19, line_22, line_23


def _has_fund_data(values: Values) -> bool:
    fund_amounts = (
        values.fundDistributions,
        values.fundDistributionExempt,
        values.fundDistributionTaxable,
        values.fundGrossProfits,
        values.fundGrossLosses,
        values.fundProfits,
        values.fundLosses,
    )
    return values.fundTaxReviewRequired or any(
        amount.eur != 0 or amount.usd != 0 for amount in fund_amounts
    )


@dataclass_json
@dataclass
class GermanTaxReport(object):
    """ represents the german tax report

    Example output:
    Einzahlungen
    Auszahlungen
    Brokergebühren
    Alle Gebühren in USD
    Alle Gebühren in Euro
    Investmentfondsgewinne
    Investmentfondsverluste
    Anlage KAP-INV
    Aktiengewinne (Z20)
    Aktienverluste (Z23)
    Aktien Gesamt
    Stillhalter-Gewinne
    Stillhalter-Verluste
    Stillhalter Gesamt
    Long-Optionen-Gewinne
    Long-Optionen-Verluste
    Long-Optionen Gesamt
    zusätzliche Ordergebühren
    Dividenden
    bezahlte Dividenden
    Quellensteuer (Z41)
    Zinseinnahmen
    Zinsausgaben
    Zinsen Gesamt
    Z19 Ausländische Kapitalerträge
    Z21 Termingeschäftsgewinne+Stillhalter
    Z24 Termingeschäftsverluste

    VZ 2025 form mapping (Anlage KAP):
      Zeile 19 contains the covered foreign capital-income net amount. Applicable
      non-stock losses remain negative in that net and are repeated as a positive
      amount in Zeile 22. Stock disposal losses are repeated positively in Zeile
      23. The stored former Zeile 21/24 components are diagnostics, not current
      form lines. Fund income is excluded and belongs to Anlage KAP-INV.

      The official VZ 2025 KAP-INV instructions require gross amounts before
      Teilfreistellung and separate disposal lines by fund type. This report lacks
      per-fund lines and Vorabpauschale, so every detected fund year is manual and
      not filing-ready.
      Official form: https://www.formulare-bfinv.de/ffw/action/invoke.do?id=035004_25
    """
    einzahlungen: float = 0
    auszahlungen: float = 0
    brokergebuehren: float = 0
    alle_gebuehren_in_usd: float = 0
    alle_gebuehren_in_euro: float = 0
    investmentfondsgewinne: float = 0
    investmentfondsverluste: float = 0
    anlage_kap_inv: float = 0
    fondsausschuettungen_brutto: float = 0
    fondsausschuettungen_steuerfrei: float = 0
    fondsausschuettungen_steuerpflichtig: float = 0
    aktiengewinne_z20: float = 0
    aktienverluste_z23: float = 0
    aktien_gesamt: float = 0
    stillhalter_gewinne: float = 0
    stillhalter_verluste: float = 0
    stillhalter_gesamt: float = 0
    long_optionen_gewinne: float = 0
    long_optionen_verluste: float = 0
    long_optionen_gesamt: float = 0
    zusatzliche_ordergebuehren: float = 0
    dividenden: float = 0
    bezahlte_dividenden: float = 0
    quellensteuer_z41: float = 0
    zinseinnahmen: float = 0
    zinsausgaben: float = 0
    zinsen_gesamt: float = 0
    z19_auslaendische_kapitalertraege: float = 0
    waehrungsergebnis_usd: float = 0
    # Former line names are retained as diagnostic component identifiers.
    z21_termingeschaefsgewinne: float = 0
    z24_termingeschaefte_verluste: float = 0
    wertpapierleihe_einkommen: float = 0
    long_optionen_verfallverluste: float = 0
    # Appended fields preserve all legacy positional constructor positions.
    z22_verluste_ohne_aktienveraeusserungen: float = 0
    fondveraeusserungsgewinne_brutto: float = 0
    fondveraeusserungsverluste_brutto: float = 0
    assessment_year: int | None = None
    fund_tax_review_required: bool = False
    quellensteuer_erstattung: float = 0

    def __str__(self) -> str:
        is_vz_2025 = self.assessment_year == 2025
        fund_gain_label = (
            'Diagnose: Fonds-Veräußerungsgewinne nach Teilfreistellung'
            if is_vz_2025 else 'Investmentfondsgewinne'
        )
        fund_loss_label = (
            'Diagnose: Fonds-Veräußerungsverluste nach Teilfreistellung'
            if is_vz_2025 else 'Investmentfondsverluste'
        )
        kap_inv_label = (
            'Diagnose: KAP-INV Saldo nach Teilfreistellung'
            if is_vz_2025 else 'Anlage KAP-INV'
        )
        fund_distribution_gross_label = (
            'KAP-INV Ausschüttungen brutto'
            if is_vz_2025 else 'Fondsausschüttungen brutto'
        )
        fund_distribution_exempt_label = (
            'Diagnose: Ausschüttungen teilfreigestellt'
            if is_vz_2025 else 'Fondsausschüttungen steuerfrei'
        )
        fund_distribution_taxable_label = (
            'Diagnose: Ausschüttungen nach Teilfreistellung'
            if is_vz_2025 else 'Fondsausschüttungen steuerpflichtig'
        )
        stock_gain_label = (
            'Anlage KAP Z20 Aktienveräußerungsgewinne'
            if is_vz_2025 else 'Aktiengewinne Z20'
        )
        stock_loss_label = (
            'Anlage KAP Z23 Aktienveräußerungsverluste'
            if is_vz_2025 else 'Aktienverluste Z23'
        )
        stock_total_label = (
            'Diagnose: Aktien-Nettoergebnis' if is_vz_2025 else 'Aktien Gesamt'
        )
        line_19_label = (
            'Anlage KAP Z19 Ausländische Kapitalerträge'
            if is_vz_2025 else 'Z19 Ausländische Kapitalerträge'
        )
        debit_interest_label = (
            'Zinsausgaben (Info; nicht abziehbar § 20 Abs. 9 EStG)'
            if is_vz_2025 else 'Zinsausgaben'
        )
        net_interest_label = (
            'Diagnose: Zinsen netto (Z19 nutzt nur Zinseinnahmen)'
            if is_vz_2025 else 'Zinsen insgesamt'
        )
        fields = [
            ('Einzahlungen', self.einzahlungen),
            ('Auszahlungen', self.auszahlungen),
            ('Aktiengebühren (Info; bereits im Nettoergebnis)', self.brokergebuehren),
            ('Alle Gebühren in USD (Info; Handelsgebühren bereits im Nettoergebnis)', self.alle_gebuehren_in_usd),
            ('Alle Gebühren in EUR (Info; Handelsgebühren bereits im Nettoergebnis)', self.alle_gebuehren_in_euro),
            (fund_gain_label, self.investmentfondsgewinne),
            (fund_loss_label, self.investmentfondsverluste),
            (kap_inv_label, self.anlage_kap_inv),
            (fund_distribution_gross_label, self.fondsausschuettungen_brutto),
            (fund_distribution_exempt_label, self.fondsausschuettungen_steuerfrei),
            (fund_distribution_taxable_label, self.fondsausschuettungen_steuerpflichtig),
            (stock_gain_label, self.aktiengewinne_z20),
            (stock_loss_label, self.aktienverluste_z23),
            (stock_total_label, self.aktien_gesamt),
            ('Stillhalter Gewinne', self.stillhalter_gewinne),
            ('Stillhalter Verluste', self.stillhalter_verluste),
            ('Stillhalter Gesamt', self.stillhalter_gesamt),
            ('Long-Optionen-Gewinne', self.long_optionen_gewinne),
            ('Long-Optionen-Verluste', self.long_optionen_verluste),
            ('Long-Optionen-Verluste aus wertlosem Verfall', self.long_optionen_verfallverluste),
            ('Long-Optionen-Gesamt', self.long_optionen_gesamt),
            ('Optionsgebühren (Info; bereits im Nettoergebnis)', self.zusatzliche_ordergebuehren),
            ('Dividenden', self.dividenden),
            ('bezahlte Dividenden', self.bezahlte_dividenden),
            ('Quellensteuer Z41', self.quellensteuer_z41),
            ('Zinseinnahmen', self.zinseinnahmen),
            (debit_interest_label, self.zinsausgaben),
            (net_interest_label, self.zinsen_gesamt),
            ('Währungsergebnis USD (Rn. 131)', self.waehrungsergebnis_usd),
            (line_19_label, self.z19_auslaendische_kapitalertraege),
            *([] if is_vz_2025 else [
                ('Z21 Termingeschäfte+Stillhalter', self.z21_termingeschaefsgewinne),
                ('Z24 Termingeschäftsverluste', self.z24_termingeschaefte_verluste),
            ]),
            ('Wertpapierleihe Einkommen', self.wertpapierleihe_einkommen),
        ]
        fields.extend([
            ('KAP-INV Fonds-Veräußerungsgewinne brutto', self.fondveraeusserungsgewinne_brutto),
            ('KAP-INV Fonds-Veräußerungsverluste brutto', self.fondveraeusserungsverluste_brutto),
            ('Quellensteuer-Erstattung (Vorjahr/Z41 prüfen, nicht Z8/Z19)', self.quellensteuer_erstattung),
        ])
        if is_vz_2025:
            fields.append((
                'Anlage KAP Z22 Verluste ohne Aktienveräußerungen',
                self.z22_verluste_ohne_aktienveraeusserungen,
            ))
            mapping_note = (
                'NOTE: VZ 2025 mapping uses Anlage KAP lines 19, 22 and 23; '
                'losses remain negative in line 19 and are positive in lines 22/23.\n'
            )
        else:
            mapping_note = (
                '*** ANLAGE KAP MAPPING NOT OFFICIALLY VALIDATED FOR '
                f'ASSESSMENT YEAR {self.assessment_year or "UNSPECIFIED"} - '
                'NOT FILING-READY ***\n'
            )
        diagnostics = []
        if is_vz_2025:
            diagnostics = [
                ('Diagnose: ehemalige Zeile 21 Gewinne', self.z21_termingeschaefsgewinne),
                ('Diagnose: ehemalige Zeile 24 Verluste', self.z24_termingeschaefte_verluste),
            ]
        fund_note = ''
        if self.fund_tax_review_required:
            fund_note = (
                '*** FUND YEAR - KAP-INV NOT FILING-READY ***\n'
                'Vorabpauschale and per-fund KAP-INV lines are manual. Gross '
                'distributions and disposals above are not a completed KAP-INV.\n'
            )
        return (
            ''.join(_format_german_report_line(label, value) for label, value in fields)
            + ''.join(_format_german_report_line(label, value) for label, value in diagnostics)
            + mapping_note
            + fund_note
            + 'NOTE: Soli/KESt are not computed; the Finanzamt computes German tax.\n'
        )


class Printer(object):
    def __init__(
        self,
        values: Values,
        closed_trades: list,
        assessment_year: int | None = None,
    ) -> None:
        self.values = values
        self.closed_trades = closed_trades
        self.assessment_year = assessment_year

    def generateGermanTaxReport(self) -> GermanTaxReport:
        report = GermanTaxReport()
        report.assessment_year = self.assessment_year
        report.fund_tax_review_required = _has_fund_data(self.values)
        report.einzahlungen = self.values.deposit.eur
        report.auszahlungen = self.values.withdrawal.eur
        report.brokergebuehren = self.values.stockFees.eur
        report.alle_gebuehren_in_usd = self.values.fee.usd
        report.alle_gebuehren_in_euro = self.values.fee.eur
        report.zinseinnahmen = self.values.creditInterest.eur
        report.zinsausgaben = self.values.debitInterest.eur
        report.dividenden = self.values.dividend.eur
        report.bezahlte_dividenden = self.values.paidDividend.eur
        report.quellensteuer_z41 = self.values.withholdingTax.eur
        report.quellensteuer_erstattung = self.values.withholdingTaxRefund.eur
        report.zusatzliche_ordergebuehren = self.values.otherFees.eur
        report.aktiengewinne_z20 = self.values.stockProfits.eur
        report.aktienverluste_z23 = self.values.stockLosses.eur
        report.aktien_gesamt = self.values.stockProfits.eur + self.values.stockLosses.eur
        report.investmentfondsgewinne = self.values.fundProfits.eur
        report.investmentfondsverluste = self.values.fundLosses.eur
        report.fondsausschuettungen_brutto = self.values.fundDistributions.eur
        report.fondsausschuettungen_steuerfrei = self.values.fundDistributionExempt.eur
        report.fondsausschuettungen_steuerpflichtig = self.values.fundDistributionTaxable.eur
        report.fondveraeusserungsgewinne_brutto = self.values.fundGrossProfits.eur
        report.fondveraeusserungsverluste_brutto = self.values.fundGrossLosses.eur
        report.anlage_kap_inv = (
            self.values.fundProfits.eur
            + self.values.fundLosses.eur
            + self.values.fundDistributionTaxable.eur
        )
        report.stillhalter_gewinne = self.values.shortOptionProfits.eur
        report.stillhalter_verluste = self.values.shortOptionLosses.eur
        report.stillhalter_gesamt = (
            self.values.shortOptionProfits.eur
            + self.values.shortOptionLosses.eur
        )
        report.long_optionen_gewinne = self.values.longOptionProfits.eur
        report.long_optionen_verluste = self.values.longOptionLosses.eur
        report.long_optionen_verfallverluste = self.values.longOptionTotalLosses.eur
        report.long_optionen_gesamt = (
            self.values.longOptionProfits.eur
            + self.values.longOptionLosses.eur
            + self.values.longOptionTotalLosses.eur
        )
        report.z21_termingeschaefsgewinne = self.values.z21_termingeschaefsgewinne.eur
        report.z24_termingeschaefte_verluste = self.values.z24_termingeschaefte_verluste.eur
        report.wertpapierleihe_einkommen = self.values.securitiesLendingIncome.eur
        report.zinsen_gesamt = self.values.creditInterest.eur + self.values.debitInterest.eur
        report.waehrungsergebnis_usd = (
            self.values.currencyGains.eur + self.values.currencyLosses.eur
        )
        line_19, line_22, line_23 = _kap_fields(self.values)
        report.z19_auslaendische_kapitalertraege = line_19
        if self.assessment_year == 2025:
            report.z22_verluste_ohne_aktienveraeusserungen = line_22
            report.aktienverluste_z23 = line_23
        return report
