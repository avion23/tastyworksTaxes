# Accounting, Tax Rules, and Reconciliation

This document describes the German tax-law mapping, FX conversion, lot accounting, bundled configuration files, and internal reconciliation checks implemented in `tastyworksTaxes`.

## VZ 2025 `Anlage KAP` mapping

For assessment year `2025` (`--year 2025`), `Anlage KAP` maps covered foreign capital income and repeats losses as positive amounts according to the VZ 2025 form instructions:

- **Line 19 (`Anlage KAP Z19 Ausländische Kapitalerträge`)**: Net sum of dividends, credit interest, securities lending income, individual stock profits/losses, option profits/losses (including open `Stillhalter` premiums in the inflow year under § 20 Abs. 1 Nr. 11 and § 11 Abs. 1 EStG, BFH VIII R 55/13), and—when `--fx-mode include` is active—realized USD currency gains/losses. Excludes non-deductible `Zinsausgaben` (§ 20 Abs. 9 EStG), `Quellensteuer-Erstattung`, and `Anlage KAP-INV` fund items.
- **Line 20 (`Anlage KAP Z20 Aktienveräußerungsgewinne`)**: Gross individual-stock disposal profits (after fees).
- **Line 22 (`Anlage KAP Z22 Verluste ohne Aktienveräußerungen`)**: Repeats applicable non-stock losses (option losses plus USD currency losses when `--fx-mode include` is active) as a positive amount.
- **Line 23 (`Anlage KAP Z23 Aktienveräußerungsverluste`)**: Repeats individual-stock disposal losses as a positive amount.
- **Line 41 (`Quellensteuer Z41`)**: Foreign withholding tax on dividends.

Additional report lines and rules:

- **`Quellensteuer-Erstattung`**: Prior-year US NRA withholding-tax refunds booked by TastyTrade as `Deposit` rows (matched by security symbol or matching dividend-issuer description) are reported on `Quellensteuer-Erstattung` and excluded from line 19.
- **`Zinsausgaben`**: Debit interest is shown diagnostically as non-deductible under § 20 Abs. 9 EStG and excluded from line 19.
- **Derivative loss offset limit**: The former EUR 20,000 cap for derivative losses was repealed retroactively for open cases by the Jahressteuergesetz 2024; option gains and losses are reported without that cap.
- **Non-2025 assessment years**: Years other than `2025` retain legacy diagnostic line labels (`Z21 Termingeschäfte+Stillhalter`, `Z24 Termingeschäftsverluste`) and emit `*** ANLAGE KAP MAPPING NOT OFFICIALLY VALIDATED ... - NOT FILING-READY ***`.
- **Tax computation**: German `Abgeltungsteuer` and `Solidaritätszuschlag` are not calculated; the Finanzamt computes the final assessment.

## USD-to-EUR conversion of cash flows

USD amounts and fees convert to EUR using the ECB reference rates bundled with `currencyconverter`.

- Within the bundled ECB date range, non-publication dates (weekends and ECB holidays) convert using the nearest earlier available ECB reference rate for both securities transactions and `Money Movement` cash flows (deposits, withdrawals, dividends, interest, fees). The loader logs a warning with the count of rows that used an earlier publication date.
- Dates outside the bundled ECB rate range fail with an explicit error prompting an update of the bundled ECB reference-rate data; direct exact-date rate queries reject non-publication days.
- A zero amount returns `0` EUR without a rate lookup.
- Internal arithmetic retains exact `Decimal` precision throughout the pipeline; only rendered report lines round half-up (`ROUND_HALF_UP`) to two decimal places.

## Currency results of the USD cash balance (BMF Rn. 131)

Because TastyTrade cash balances earn credit interest, the pipeline applies the BMF letter of 14 May 2025 (IV C 1 - S 2252/00075/016/070), Rn. 131: currency gains and losses on an interest-bearing foreign-currency balance are capital income under § 20 Abs. 2 S. 1 Nr. 7 and Abs. 4 S. 1 EStG.

- **FIFO mechanics**: Every positive net USD cash inflow (`Amount - Fees > 0`: deposits, sale proceeds, option premiums, dividends, credit interest) acquires a USD lot at that day's ECB rate. Every outflow (`Amount - Fees < 0`: purchases, fees, withdrawals) disposes of the earliest acquired USD first, whether or not converted into EUR.
- **Interest-bearing start**: If the transaction history contains credit interest (`Credit Interest` or `Deposit` with description `INTEREST ON CREDIT BALANCE`), the balance counts as acquired on the earliest interest credit date (existing lots from prior inflows are re-costed to that date's ECB rate); movements strictly before that date yield no taxable currency result. Histories without any interest credit produce no currency results.
- **Margin debt**: Outflows exceeding the held USD balance increase margin debt and yield no currency result; later inflows repay existing margin debt before creating new USD FIFO lots. Any margin-funded outflow total is logged as a warning.
- **Loss bucket**: Realized USD currency losses are general capital losses, not restricted to the stock-loss pot.
- **`--fx-mode` toggle**: By default (`--fx-mode include`), `Währungsergebnis USD (Rn. 131)` is included in `Anlage KAP` line 19 (with USD currency losses repeated positively in line 22 for VZ 2025), and `Info: Z19 ohne Währungsergebnis` is printed alongside it. Treating a securities purchase from a foreign-currency balance as a taxable USD disposal is the tax administration's reading and is contested (FG Rheinland-Pfalz, 08.10.2025, 4 V 1436/25). Pass `--fx-mode exclude` to omit Rn. 131 currency results from lines 19 and 22 while keeping the computed figure in the detail section (`nicht in Z19/Z22 enthalten`), and disclose any deviation in your filing.
- **Full history requirement**: Always run the pipeline on your complete account history (passing multiple export files if needed); a partial export lacks the opening USD FIFO lots.

## FIFO lots, option settlements, and asset registry

Securities positions are tracked per instrument in chronological FIFO lot queues:

- **Option assignments and exercises**: Physical settlements follow German tax law (BMF letter of 18 January 2016):
  - Short (`Stillhalter`) assignments keep option premiums as separate income under § 20 Abs. 1 Nr. 11 EStG and book delivered shares at strike price. Short options spanning year-end split opening and closing legs into their respective cash-flow years, and open short options at period end remain taxable in the inflow year.
  - Long option exercises integrate the option premium into the resulting stock cost basis (long call, Rz. 22) or disposal proceeds (long put, Rz. 29).
- **Bundled asset registry (`tastyworksTaxes/asset_registry.csv`)**: Each row specifies `symbol`, `classification`, `tax_category`, `teilfreistellung_pct`, `verified`, `effective_from`, `effective_to`, and `evidence`. Supported classifications and partial exemptions (`Teilfreistellung`) are:
  - `INDIVIDUAL_STOCK` (`KAP`, 0%)
  - `EQUITY_ETF` (`KAP-INV`, 30%)
  - `MIXED_FUND_ETF` (`KAP-INV`, 15%)
  - `REAL_ESTATE_ETF` (`KAP-INV`, 60%)
  - `FOREIGN_REAL_ESTATE_ETF` (`KAP-INV`, 80%)
  - `BOND_ETF`, `OTHER_FUND` (`KAP-INV`, 0%)
  - `CRYPTO` (`SO`, 0% — flagged as unsupported tax category)
- **Registry validation and fallbacks**: The loader rejects malformed rows, unknown classifications, inconsistent `(tax_category, teilfreistellung_pct)` pairs, missing evidence, and overlapping effective date ranges. Any unknown symbol or `verified=false` row is treated as `INDIVIDUAL_STOCK` (0% exemption) and marks affected annual output `NOT FILING-READY`. Verify share classes by ISIN against binding investment terms before editing the registry; do not infer fund status from a ticker or product name.

## Corporate actions

Configured reverse and forward split ratios live in `tastyworksTaxes/corporate_actions.csv` (`date,symbol,ratio,source`).

- An ambiguous split without an explicit, finite, positive ratio—or with fractional share residuals requiring unknown cash-in-lieu basis—fails before mutating any lots.
- Symbol changes, stock mergers, and conversion-leg special dividends preserve original lot basis and fail if close/open legs cannot be paired uniquely.
- Option reverse-split Close/Open bookkeeping requires an OCC option token (`YYMMDD[C|P]SSSSSSSS`), an explicit `Open`/`Close` operation, and valid option fields (`Call/Put`, positive `Strike`, valid `Expiration Date`).
- Changes to `tastyworksTaxes/asset_registry.csv` or `tastyworksTaxes/corporate_actions.csv` are source changes: review them, retain evidence, run `pytest`, and rebuild the package. The CLI does not load external user registry paths.

## Standalone `Vorabpauschale` utility and `Anlage KAP-INV`

The official VZ 2025 `Anlage KAP-INV` instructions require gross amounts before `Teilfreistellung` and separate disposal lines per fund type. Because `tastyworksTaxes` lacks external year-start/year-end redemption prices and per-fund form lines, the batch pipeline never computes `Vorabpauschale` and marks every detected fund year `*** FUND YEAR - KAP-INV NOT FILING-READY ***` with a note that `Vorabpauschale` and per-fund `KAP-INV` lines are manual.

For standalone calculations under §§ 18–19 InvStG (and BMF guidance of 25 July 2023), `tastyworksTaxes.vorabpauschale` exposes `calculate_vorabpauschale` (with `BASISZINS` values for 2018–2026) and `vorabpauschale_deemed_received_year`. The caller must supply all EUR inputs: opening redemption/exchange/market price, distributions, value increase, `Basiszins`, partial-exemption percentage (`0`, `15`, `30`, `60`, or `80`), and full calendar months before acquisition (`months_before_acquisition`, 0–11).

## Internal reconciliation invariants

Every pipeline run finishes with an automated reconciliation check that fails closed (`ValueError` subclass) if any invariant drifts beyond `1e-6`, and prints `Plausibilitäts- & Abstimmungsprüfung: PASS` with max EUR/USD discrepancy across three checks:

1. `Jahresergebnisse (Closed Trades <-> Values)`: annual EUR category sums match closed trades (including open `Stillhalter` inflow-year legs).
2. `USD-Kassenfluss (Flows <-> Ending Lots - Debt)`: net USD cash flows equal ending USD FIFO lots minus ending margin debt.
3. `Gebührenabgleich (Trade Fees <-> stockFees + otherFees)`: annual closed-trade fees in USD and EUR match `stockFees + otherFees`.

## Known limitations

- Closed short-stock trades that can require a 30% substitute assessment base under § 43a Abs. 2 S. 7 EStG are detected and flagged (`NOT FILING-READY`), not calculated.
- Fee treatment must be checked against the applicable form instructions and broker statement.
- The bundled `asset_registry.csv` currently contains no verified domestic or foreign real-estate fund entries; missing or unverified classifications require manual review.
- Unsupported or ambiguous corporate actions fail rather than being estimated.
- `Vorabpauschale` and per-fund `Anlage KAP-INV` schedules remain outside the batch report.
