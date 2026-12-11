# `tastyworksTaxes`

[![Tests](https://github.com/avion23/tastyworksTaxes/actions/workflows/tests.yml/badge.svg)](https://github.com/avion23/tastyworksTaxes/actions)

`tastyworksTaxes` is a batch ETL-style accounting and reporting pipeline for
TastyTrade/Tastyworks transaction exports in the context of German private
investment taxation. It:

1. loads transactions from one or more CSV exports (deduplicating overlaps across files);
2. normalizes the supported schema and sorts transactions chronologically;
3. converts USD amounts and fees to EUR using exact `Decimal` arithmetic;
4. applies FIFO lot accounting, configured corporate actions, and reviewed
   asset classifications; and
5. prints annual German tax-report categories, runs internal reconciliation checks,
   and can export closed trades.

## Validation status and disclaimer

This project is an open-source tax-preparation aid, not tax advice. Tax law,
broker exports, exchange-rate data, and individual circumstances change. Review
the generated figures against broker statements and consult a qualified tax
advisor before filing.

A report is **not filing-ready** when the command emits a warning or an explicit
`NOT FILING-READY` marker. Unknown or unverified assets, unsupported tax
categories, ambiguous corporate actions, exchange-rate fallbacks, unmatched
option exercise records, and closed short-stock trades all require review.

The pipeline covers stocks, options, selected corporate actions, dividends,
interest, fees, and USD/EUR conversion. Verified registry entries can apply
partial exemptions of 30% for equity funds, 15% for mixed funds, 60% for
domestic real-estate funds, and 80% for foreign real-estate funds. Registry
coverage is instrument- and date-specific.

The former EUR 20,000 offset limit for derivative losses was removed by the
Jahressteuergesetz 2024 with retroactive effect for open cases. The program
reports option gains and losses without applying that former limit.

## Requirements and installation

CI verifies Python 3.10, 3.11, and 3.12. The direct runtime, test, and build
dependencies have exact pins in `pyproject.toml`. Their transitive dependencies
remain resolved by `pip` and can vary between installations. Install the package
inside an isolated Python environment:

```bash
python -m pip install .
```

This installs the `tastyworks-taxes` console command and both packaged data
resources. For development and scenario verification, install the test extra:

```bash
python -m pip install '.[test]'
python -m pytest test/
```

`python -m pip install -r requirements.txt` is an equivalent checkout-local
shortcut for the package plus its test extra. A system Python managed by an OS
package manager can reject global `pip` installs; use that platform's isolated
environment or application installer instead of overriding its protection.

## Obtain a supported export

Export **Transactions** history from the TastyTrade activity page, not Orders
or Activity data. If broker row limits require splitting history across
multiple exports, pass all CSV files directly to the CLI (see
[Multi-file exports and deduplication](#multi-file-exports-and-deduplication)).

The TastyTrade export header must match the ordered 20-column schema:

- `Date`, `Type`, `Sub Type`, `Action`, `Symbol`, `Instrument Type`,
  `Description`, `Value`, `Quantity`, `Average Price`, `Commissions`, `Fees`,
  `Multiplier`, `Root Symbol`, `Underlying Symbol`, `Expiration Date`,
  `Strike Price`, `Call or Put`, `Order #`, `Currency`

The 21-column variant with `Total` between `Order #` and `Currency` is also
accepted; `Total` is ignored. All listed columns are required, `Date` must be
ISO 8601 with a timezone offset, and `Currency` must be `USD`.

For programmatic workflows, a normalized 14-column internal schema is also
accepted (`Date/Time`, `Transaction Code`, `Transaction Subcode`, `Symbol`,
`Buy/Sell`, `Open/Close`, `Quantity`, `Expiration Date`, `Strike`, `Call/Put`,
`Price`, `Fees`, `Amount`, `Description`), filling defaults for absent optional
fields (`Underlying Symbol` falls back to `Symbol`, `Multiplier` defaults to
`100`, `Order #` to empty, and `Currency` to `USD`).

## Run the batch pipeline

```bash
tastyworks-taxes [-w <output-file.csv>] [--duplicates {fail,keep}] [--year YYYY] [--fx-mode {include,exclude}] [-v] <transactions.csv>...
```

For example:

```bash
tastyworks-taxes --year 2025 --write-closed-trades closed-trades.csv transactions.csv
```

Options:

- `-w`, `--write-closed-trades <output-file.csv>`: write closed trades to CSV
  (the output directory must exist and cannot overwrite any input file).
- `--duplicates {fail,keep}`: how to treat byte-identical rows within a single
  file (default: `keep`).
- `--year YYYY`: filter report output to specific assessment year(s);
  repeatable (default: print all years present in the transaction history).
- `--fx-mode {include,exclude}`: whether realized USD currency gains/losses
  (BMF Rn. 131) are included in `Anlage KAP` lines 19 and 22 (default:
  `include`).
- `-v`, `--verbose`: enable debug logging to standard error (default level is
  `WARNING`).

Each input must be an existing file. Annual reports and the reconciliation
summary go to standard output; warnings and diagnostics go to standard error.
The module entry point is equivalent:

```bash
python -m tastyworksTaxes.main transactions.csv
```

## Duplicate rows in exports

Tastytrade exports partial fills of one order as byte-identical rows with the
same `Order #`. They are real fills: removing them breaks position balances
("Position close exceeds available position"). The loader therefore keeps
identical rows within a single file by default (`--duplicates keep`) and logs a
warning with the count loaded (plus a separate warning if any identical
intra-file rows are non-trade rows).

If a single file was assembled manually from overlapping exports, pass
`--duplicates fail` to reject any intra-file identical rows for manual review:

```bash
tastyworks-taxes --duplicates fail transactions.csv
```

## Multi-file exports and deduplication

Pass multiple export files directly to the CLI instead of merging CSVs manually:

```bash
tastyworks-taxes 2023.csv 2024.csv 2025.csv
```

Each file is normalized individually (preserving intra-file partial fills), and
overlaps across files are deduplicated by multiset occurrence count using the
absolute UTC timestamp, `Order #`, `Currency`, transaction type/subcode,
symbol/underlying/option fields, quantity, price, fees, amount, and
description. This removes duplicate rows across overlapping exports even when
files mix 20- and 21-column headers or different timezone offsets, while keeping
legitimate split fills that occur multiple times within the same file. Combined
rows are sorted chronologically by UTC timestamp (tie-broken by `Order #` and
source row order).

## Configuration data

Asset classifications are bundled in `tastyworksTaxes/asset_registry.csv`.
Each row records the symbol, classification, tax category, partial-exemption
rate, verification state, effective dates, and evidence. The loader rejects
malformed rows, unknown categories, inconsistent rates, and overlapping date
ranges.

A `verified=false` row remains a review record only. The calculator treats it
as an individual stock for tax calculations, applies no partial exemption, and
marks affected annual output not filing-ready. Do not infer fund status from a
ticker or product name. Verify the exact share class, preferably by ISIN,
against applicable binding investment terms before changing registry data.

Configured reverse-split ratios are bundled in
`tastyworksTaxes/corporate_actions.csv`. An ambiguous split without an explicit,
finite, positive ratio fails before lot mutation. Changes to either bundled file
are source changes: review them, retain evidence, run the scenarios, and rebuild
the package. The current CLI does not load arbitrary user registry paths.

## USD to EUR conversion of cash flows

USD amounts convert to EUR with the ECB reference rates bundled with the
`currencyconverter` package. Within the bundled rate range, non-publication
dates (weekends and ECB holidays) use the nearest earlier ECB reference rate,
for both securities transactions and cash flows recorded as `Money Movement`
(deposits, withdrawals, dividends, interest, fees). Dates outside the bundled
rate range fail with an explicit error that asks to update the bundled ECB
reference-rate data; `get_used_rate` remains strict and only accepts exact ECB
publication dates. A zero amount returns `Decimal("0")` without any rate
lookup. Internal calculations retain exact `Decimal` precision; only rendered
report lines round half-up to two decimal places.

## Currency results of the USD cash balance

The TastyTrade cash balance earns credit interest, so the report follows BMF
letter of 14 May 2025 (Einzelfragen zur Abgeltungsteuer), Rn. 131: currency
gains and losses of an interest-bearing foreign-currency balance are capital
income under § 20 Absatz 2 Satz 1 Nummer 7 EStG. Every cash inflow (deposit,
sale proceeds, premium, dividend, interest) acquires USD at that day's ECB rate;
every outflow (purchase, fee, withdrawal) disposes of the earliest acquired USD
first, whether or not it is converted into euro. The balance counts as acquired
on the day of the first interest credit; earlier movements yield no result.
Outflows beyond the held USD are margin debt and yield no result; their total is
logged. Losses are general capital losses, not restricted to the stock-loss pot.

By default (`--fx-mode include`), `Währungsergebnis USD (Rn. 131)` is included
in `Anlage KAP` line 19 (with USD currency losses repeated in line 22 for VZ
2025), and `Info: Z19 ohne Währungsergebnis` is printed alongside it. Treating a
securities purchase from the balance as a disposal of USD is the
administration's reading and is contested (FG Rheinland-Pfalz, 08.10.2025,
4 V 1436/25). Pass `--fx-mode exclude` to omit Rn. 131 currency results from
lines 19 and 22 while keeping the computed figure in the detail section
(labelled `nicht in Z19/Z22 enthalten`), and disclose any deviation in your filing. Always
run the full account history (passing multiple export files if needed): a
partial export does not know the USD held at its start.

## VZ 2025 report mapping and reconciliation

For assessment year `2025` (`--year 2025`), `Anlage KAP` maps covered foreign
capital income to line 19 (including open `Stillhalter` option premiums in the
inflow year under § 20 Abs. 1 Nr. 11 and § 11 Abs. 1 EStG, and excluding
non-deductible `Zinsausgaben` under § 20 Abs. 9 EStG and `KAP-INV` fund items),
repeats non-stock losses as positive amounts in line 22, and repeats stock
disposal losses positively in line 23. Prior-year US withholding-tax refunds
booked as `Deposit` rows (identified by symbol or matching dividend-issuer
description) are reported separately on `Quellensteuer-Erstattung` and excluded
from line 19. Non-2025 assessment years retain legacy labels and emit a
`NOT FILING-READY` warning because their form line mapping is not validated.

Every pipeline run ends with `reconcile_pipeline`
(`tastyworksTaxes/engine/reconciliation.py`), which fails closed
(`ReconciliationError`) if any internal invariant drifts beyond `1e-6`, and
prints `Plausibilitäts- & Abstimmungsprüfung: PASS` with max EUR/USD discrepancy
for three checks:

- `Jahresergebnisse (Closed Trades <-> Values)`: annual EUR category sums
  match closed trades.
- `USD-Kassenfluss (Flows <-> Ending Lots - Debt)`: net USD cash flows equal
  ending USD lots minus ending margin debt.
- `Gebührenabgleich (Trade Fees <-> stockFees + otherFees)`: annual closed-trade
  fees in USD and EUR match `stockFees + otherFees`.

## Standalone Vorabpauschale utility

`tastyworksTaxes.vorabpauschale.calculate_vorabpauschale` is a standalone
utility. The report pipeline never computes Vorabpauschale and never emits
amounts for it, but for every detected fund year the report prints an
automatic "Vorabpauschale and per-fund KAP-INV lines are manual" note. The
caller must supply all applicable EUR values,
including the opening redemption/exchange/market price, distributions, value
increase, Basiszins, partial-exemption rate, and acquisition timing. Its result
does not account for holdings or distributions outside the supplied values.

## Current limitations

- Stock short-selling cases that can require a 30% substitute assessment base
  under § 43a Absatz 2 Satz 7 EStG are detected but not calculated.
- Fee treatment must be checked against the applicable form instructions and
  broker statement.
- Missing or unverified asset classifications require manual review. The
  bundled registry currently contains no verified domestic or foreign
  real-estate fund entries.
- Symbol changes and mergers preserve original basis. Unsupported or ambiguous
  corporate-action records fail rather than being estimated.
- Option reverse-split Close/Open bookkeeping requires an OCC contract token,
  explicit Open/Close operation, and valid option fields.
- Vorabpauschale remains outside the batch report.

## Verification

CI builds a wheel on Python 3.10, 3.11, and 3.12, installs it with the `test`
extra, verifies both packaged CSV resources and `tastyworks-taxes --help`, and
runs `pytest` against the installed wheel with no skipped tests allowed.

## License

MIT. See `LICENSE`.
