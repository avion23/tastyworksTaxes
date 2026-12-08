from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import logging

from tastyworksTaxes.money import ZERO, to_decimal
from tastyworksTaxes.values import Values

logger = logging.getLogger(__name__)


def _round_for_presentation(value) -> Decimal:
    """Round only rendered values half-up to cents and normalize negative zero."""
    rounded = to_decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return Decimal("0.00") if rounded == 0 else rounded


def _format_german_number(value) -> str:
    """Format a number deterministically without changing process-wide locale."""
    rounded = _round_for_presentation(value)
    return f"{rounded:,.2f}".translate(str.maketrans({",": ".", ".": ","}))


def _format_report_line(label: str, value, width: int = 40) -> str:
    """Helper to format tax report lines consistently."""
    rounded = _round_for_presentation(value)
    return f"{label:<{width}}{rounded: .2f}\n"


def _format_german_report_line(
    label: str,
    value,
    width: int = 64,
    value_width: int = 12,
) -> str:
    formatted = _format_german_number(value)
    return f"{label:<{width}} {formatted:>{value_width}}\n"


def _kap_fields(
    values: Values, *, include_fx: bool = True
) -> tuple[Decimal, Decimal, Decimal]:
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
    fx_gains = values.currencyGains.eur if include_fx else ZERO
    fx_losses = values.currencyLosses.eur if include_fx else ZERO
    line_19 = sum(
        (
            values.dividend.eur,
            values.creditInterest.eur,
            values.securitiesLendingIncome.eur,
            values.stockProfits.eur,
            values.stockLosses.eur,
            values.z21_termingeschaefsgewinne.eur,
            values.z24_termingeschaefte_verluste.eur,
            fx_gains,
            fx_losses,
        ),
        ZERO,
    )
    line_22 = (
        max(ZERO, -values.z24_termingeschaefte_verluste.eur)
        - fx_losses
    )
    line_23 = max(ZERO, -values.stockLosses.eur)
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


@dataclass
class GermanTaxReport(object):
    """Represents the German tax report.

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
    einzahlungen: Decimal = ZERO
    auszahlungen: Decimal = ZERO
    brokergebuehren: Decimal = ZERO
    alle_gebuehren_in_usd: Decimal = ZERO
    alle_gebuehren_in_euro: Decimal = ZERO
    investmentfondsgewinne: Decimal = ZERO
    investmentfondsverluste: Decimal = ZERO
    anlage_kap_inv: Decimal = ZERO
    fondsausschuettungen_brutto: Decimal = ZERO
    fondsausschuettungen_steuerfrei: Decimal = ZERO
    fondsausschuettungen_steuerpflichtig: Decimal = ZERO
    aktiengewinne_z20: Decimal = ZERO
    aktienverluste_z23: Decimal = ZERO
    aktien_gesamt: Decimal = ZERO
    stillhalter_gewinne: Decimal = ZERO
    stillhalter_verluste: Decimal = ZERO
    stillhalter_gesamt: Decimal = ZERO
    long_optionen_gewinne: Decimal = ZERO
    long_optionen_verluste: Decimal = ZERO
    long_optionen_gesamt: Decimal = ZERO
    zusatzliche_ordergebuehren: Decimal = ZERO
    dividenden: Decimal = ZERO
    bezahlte_dividenden: Decimal = ZERO
    quellensteuer_z41: Decimal = ZERO
    zinseinnahmen: Decimal = ZERO
    zinsausgaben: Decimal = ZERO
    zinsen_gesamt: Decimal = ZERO
    z19_auslaendische_kapitalertraege: Decimal = ZERO
    waehrungsergebnis_usd: Decimal = ZERO
    # Former line names are retained as diagnostic component identifiers.
    z21_termingeschaefsgewinne: Decimal = ZERO
    z24_termingeschaefte_verluste: Decimal = ZERO
    wertpapierleihe_einkommen: Decimal = ZERO
    long_optionen_verfallverluste: Decimal = ZERO
    # Appended fields preserve all legacy positional constructor positions.
    z22_verluste_ohne_aktienveraeusserungen: Decimal = ZERO
    fondveraeusserungsgewinne_brutto: Decimal = ZERO
    fondveraeusserungsverluste_brutto: Decimal = ZERO
    assessment_year: int | None = None
    fund_tax_review_required: bool = False
    quellensteuer_erstattung: Decimal = ZERO
    include_fx: bool = True

    def __post_init__(self) -> None:
        skip_fields = {"assessment_year", "fund_tax_review_required", "include_fx"}
        for field_name in self.__dataclass_fields__:
            if field_name in skip_fields:
                continue
            setattr(self, field_name, to_decimal(getattr(self, field_name)))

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
        fx_label = (
            'Währungsergebnis USD (Rn. 131)'
            if self.include_fx
            else 'Währungsergebnis USD (Rn. 131; nicht in Z19/Z22 enthalten, --fx-mode exclude)'
        )

        z19_bridge = (
            self.aktien_gesamt
            + self.stillhalter_gesamt
            + self.long_optionen_gesamt
            + self.dividenden
            + self.zinseinnahmen
            + self.wertpapierleihe_einkommen
            + (self.waehrungsergebnis_usd if self.include_fx else ZERO)
        )

        if is_vz_2025:
            kap_header = f"--- Anlage KAP (VZ {self.assessment_year}: Eintragung für diesen Broker) ---"
            kap_rows = [
                (line_19_label, self.z19_auslaendische_kapitalertraege),
                (stock_gain_label, self.aktiengewinne_z20),
                (
                    'Anlage KAP Z22 Verluste ohne Aktienveräußerungen',
                    self.z22_verluste_ohne_aktienveraeusserungen,
                ),
                (stock_loss_label, self.aktienverluste_z23),
                ('Quellensteuer Z41', self.quellensteuer_z41),
            ]
            mapping_note = (
                'NOTE: VZ 2025 mapping uses Anlage KAP lines 19, 22 and 23; '
                'losses remain negative in line 19 and are positive in lines 22/23 (WISO/ELSTER).\n'
            )
        else:
            kap_header = "--- Anlage KAP ---"
            kap_rows = [
                (line_19_label, self.z19_auslaendische_kapitalertraege),
                (stock_gain_label, self.aktiengewinne_z20),
                (stock_loss_label, self.aktienverluste_z23),
                ('Quellensteuer Z41', self.quellensteuer_z41),
                ('Z21 Termingeschäfte+Stillhalter', self.z21_termingeschaefsgewinne),
                ('Z24 Termingeschäftsverluste', self.z24_termingeschaefte_verluste),
            ]
            mapping_note = (
                '*** ANLAGE KAP MAPPING NOT OFFICIALLY VALIDATED FOR '
                f'ASSESSMENT YEAR {self.assessment_year or "UNSPECIFIED"} - '
                'NOT FILING-READY ***\n'
            )

        if self.include_fx:
            kap_rows.append(
                ('Prüfsumme Z19 (Aktien+Stillh.+LongOpt+Div+Zins+Leihe+FX)', z19_bridge)
            )
            kap_rows.append(
                (
                    'Info: Z19 ohne Währungsergebnis',
                    self.z19_auslaendische_kapitalertraege - self.waehrungsergebnis_usd,
                )
            )
        else:
            kap_rows.append(
                ('Prüfsumme Z19 (Aktien+Stillh.+LongOpt+Div+Zins+Leihe; ohne FX)', z19_bridge)
            )

        kap_inv_rows = [
            (fund_distribution_gross_label, self.fondsausschuettungen_brutto),
            (fund_distribution_exempt_label, self.fondsausschuettungen_steuerfrei),
            (fund_distribution_taxable_label, self.fondsausschuettungen_steuerpflichtig),
            ('KAP-INV Fonds-Veräußerungsgewinne brutto', self.fondveraeusserungsgewinne_brutto),
            ('KAP-INV Fonds-Veräußerungsverluste brutto', self.fondveraeusserungsverluste_brutto),
            (fund_gain_label, self.investmentfondsgewinne),
            (fund_loss_label, self.investmentfondsverluste),
            (kap_inv_label, self.anlage_kap_inv),
        ]

        detail_rows = [
            (stock_total_label, self.aktien_gesamt),
            ('Stillhalter Gewinne', self.stillhalter_gewinne),
            ('Stillhalter Verluste', self.stillhalter_verluste),
            ('Stillhalter Gesamt', self.stillhalter_gesamt),
            ('Long-Optionen-Gewinne', self.long_optionen_gewinne),
            ('Long-Optionen-Verluste', self.long_optionen_verluste),
            ('Long-Optionen-Verluste aus wertlosem Verfall', self.long_optionen_verfallverluste),
            ('Long-Optionen-Gesamt', self.long_optionen_gesamt),
            ('Dividenden', self.dividenden),
            ('bezahlte Dividenden', self.bezahlte_dividenden),
            ('Zinseinnahmen', self.zinseinnahmen),
            ('Wertpapierleihe Einkommen', self.wertpapierleihe_einkommen),
            (fx_label, self.waehrungsergebnis_usd),
        ]

        diagnostic_rows = [
            (debit_interest_label, self.zinsausgaben),
            (net_interest_label, self.zinsen_gesamt),
            ('Quellensteuer-Erstattung (Vorjahr/Z41 prüfen, nicht Z8/Z19)', self.quellensteuer_erstattung),
            ('Einzahlungen', self.einzahlungen),
            ('Auszahlungen', self.auszahlungen),
            ('Aktiengebühren (Info; bereits im Nettoergebnis)', self.brokergebuehren),
            ('Optionsgebühren (Info; bereits im Nettoergebnis)', self.zusatzliche_ordergebuehren),
            ('Alle Gebühren in USD (Info; Handelsgebühren bereits im Nettoergebnis)', self.alle_gebuehren_in_usd),
            ('Alle Gebühren in EUR (Info; Handelsgebühren bereits im Nettoergebnis)', self.alle_gebuehren_in_euro),
        ]
        if is_vz_2025:
            diagnostic_rows.extend([
                ('Diagnose: ehemalige Zeile 21 Gewinne', self.z21_termingeschaefsgewinne),
                ('Diagnose: ehemalige Zeile 24 Verluste', self.z24_termingeschaefte_verluste),
            ])

        sections = [
            (kap_header, kap_rows, mapping_note),
            ("--- Anlage KAP-INV (Investmentfonds — manuelle Prüfung) ---", kap_inv_rows, ""),
            ("--- Aufschlüsselung Kapitalerträge (Detail) ---", detail_rows, ""),
            ("--- Nicht abziehbar / Nachrichtlich / Diagnose ---", diagnostic_rows, ""),
        ]

        all_rows = [row for _, rows, _ in sections for row in rows]
        label_width = max(64, max(len(label) for label, _ in all_rows) + 2)
        value_width = max(12, max(len(_format_german_number(val)) for _, val in all_rows))

        parts: list[str] = []
        for header, rows, section_note in sections:
            parts.append(f"{header}\n")
            for label, val in rows:
                parts.append(
                    _format_german_report_line(
                        label, val, width=label_width, value_width=value_width
                    )
                )
            if section_note:
                parts.append(section_note)
            parts.append("\n")

        if self.fund_tax_review_required:
            parts.append(
                '*** FUND YEAR - KAP-INV NOT FILING-READY ***\n'
                'Vorabpauschale and per-fund KAP-INV lines are manual. Gross '
                'distributions and disposals above are not a completed KAP-INV.\n'
            )
        parts.append('NOTE: Soli/KESt are not computed; the Finanzamt computes German tax.\n')
        return "".join(parts)


class Printer(object):
    def __init__(
        self,
        values: Values,
        closed_trades: list,
        assessment_year: int | None = None,
        include_fx: bool = True,
    ) -> None:
        self.values = values
        self.closed_trades = closed_trades
        self.assessment_year = assessment_year
        self.include_fx = include_fx

    def generateGermanTaxReport(self) -> GermanTaxReport:
        report = GermanTaxReport()
        report.assessment_year = self.assessment_year
        report.include_fx = self.include_fx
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
        line_19, line_22, line_23 = _kap_fields(
            self.values, include_fx=self.include_fx
        )
        report.z19_auslaendische_kapitalertraege = line_19
        if self.assessment_year == 2025:
            report.z22_verluste_ohne_aktienveraeusserungen = line_22
            report.aktienverluste_z23 = line_23
        return report
