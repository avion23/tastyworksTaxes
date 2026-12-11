# `tastyworksTaxes`

`tastyworksTaxes` is a batch accounting and tax-reporting pipeline for
TastyTrade/Tastyworks USD transaction exports under German private investment
taxation (`Anlage KAP`). It ingests one or more CSV exports, normalizes and
deduplicates overlapping histories, converts USD amounts and fees to EUR at ECB
reference rates using exact `Decimal` arithmetic, computes FIFO securities and
USD cash lots, and prints annual German tax categories with closed-trade export
and fail-closed reconciliation.

This project is an open-source tax-preparation aid and **does not represent
binding tax advice**. Tax law, broker exports, ECB reference-rate data, and
individual circumstances change; review generated figures against broker
statements and consult a qualified tax advisor before filing. Output for
non-2025 assessment years or any run emitting a `NOT FILING-READY` warning
requires manual review.

## Install and quickstart

Requires Python >= 3.10. Install the package and the `tastyworks-taxes` command:

```bash
python -m pip install .
```

Pass your full chronological account history to `tastyworks-taxes` (or
`python -m tastyworksTaxes.main`). When broker row limits split your history,
pass all CSV exports directly rather than merging them manually:

```bash
tastyworks-taxes --year 2025 -w closed-trades.csv 2024.csv 2025.csv
```

Annual reports and reconciliation status print to standard output; warnings and
debug logs print to standard error. Export **Transactions** history from
TastyTrade (20- or 21-column USD exports, or the normalized 14-column schema).

| Option | Default | Description |
| --- | --- | --- |
| `-w`, `--write-closed-trades <file.csv>` | off | Write closed trades CSV (parent directory must exist; cannot overwrite an input file) |
| `--duplicates {fail,keep}` | `keep` | Intra-file identical row policy (`keep` preserves split fills; `fail` rejects identical rows) |
| `--year <YYYY>` | all years | Filter report output to specific assessment year(s); repeatable |
| `--fx-mode {include,exclude}` | `include` | Include or exclude BMF Rn. 131 USD currency gains/losses in `Anlage KAP` lines 19 and 22 |
| `-v`, `--verbose` | `WARNING` | Enable debug logging to standard error |

## Scope and caveats

- **VZ 2025 `Anlage KAP`**: Maps covered foreign capital income to line 19 (including open
  `Stillhalter` option premiums in the inflow year), repeats non-stock losses positively in
  line 22 and stock disposal losses positively in line 23, separates prior-year US
  withholding-tax refunds under `Quellensteuer-Erstattung`, excludes non-deductible
  `Zinsausgaben`, and omits the former EUR 20,000 derivative loss offset limit (repealed
  retroactively by JStG 2024). Non-2025 years retain legacy labels and emit `NOT FILING-READY`.
- **USD cash balance (BMF Rn. 131)**: Tracks FIFO USD lots from the earliest credit-interest
  date and includes realized USD currency results in lines 19 and 22 by default. Treating
  security purchases from a USD balance as taxable USD disposals is contested (FG
  Rheinland-Pfalz, 08.10.2025, 4 V 1436/25); pass `--fx-mode exclude` to omit Rn. 131
  results from lines 19 and 22 while keeping the diagnostic figure. Always run full history.
- **Funds (`Anlage KAP-INV`) and `Vorabpauschale`**: Verified registry entries apply partial
  exemptions (30% equity, 15% mixed, 60% domestic / 80% foreign real estate; the bundled
  registry currently contains no verified real-estate fund entries). The batch report never
  computes `Vorabpauschale` or per-fund `KAP-INV` lines and marks fund years `NOT FILING-READY`;
  a standalone `Vorabpauschale` helper is available.
- **Bundled asset and split configuration**: Classifications (`tastyworksTaxes/asset_registry.csv`)
  and split ratios (`tastyworksTaxes/corporate_actions.csv`) are validated at startup; the CLI
  does not load external registry paths. Unknown or `verified=false` symbols fall back to
  individual stock treatment (0% exemption) and trigger `NOT FILING-READY`.
- **Missing equity and corporate-action edge cases**: Closed short-stock trades requiring a
  potential 30% substitute assessment base (§ 43a Abs. 2 S. 7 EStG) are flagged `NOT FILING-READY`,
  not calculated. Unsupported or ambiguous corporate actions, missing reverse-split ratios,
  fractional split residuals, and incomplete option reverse-split Close/Open records fail closed
  rather than estimating. Every run checks EUR/USD conservation invariants within `1e-6`.

## Supporting documentation

- [Accounting, tax rules, and reconciliation](docs/accounting.md) — VZ 2025 `Anlage KAP`
  mapping, BMF Rn. 131 USD currency rules, ECB nearest-prior FX conversion, asset registry,
  corporate actions, `Vorabpauschale`, and `1e-6` reconciliation invariants.
- [CSV input schemas and deduplication](docs/input-schema.md) — 20/21-column TastyTrade
  exports, 14-column internal schema defaults, intra-file split-fill handling, and cross-file
  multiset deduplication.

## Verification

Install the test extra (`python -m pip install '.[test]'`) and run:

```bash
python -m pytest test/
```

## License

MIT. See [LICENSE](LICENSE).
