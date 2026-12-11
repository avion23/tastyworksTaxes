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

- **VZ 2025 `Anlage KAP`**: Maps line 19 (including open `Stillhalter` premiums in the inflow year), repeats non-stock losses on line 22 and stock losses on line 23, excludes non-deductible `Zinsausgaben` and prior-year `Quellensteuer-Erstattung`, and omits the repealed EUR 20,000 derivative loss cap. Non-2025 years retain legacy labels and emit `NOT FILING-READY`.
- **USD cash lots (BMF Rn. 131)**: Tracks FIFO USD lots from the earliest credit-interest date; pass `--fx-mode exclude` to omit Rn. 131 results from lines 19 and 22. Always pass full account history.
- **Funds & corporate actions**: Bundled `asset_registry.csv` and `corporate_actions.csv` are validated at startup (no external CLI registry flag). Fund years emit `NOT FILING-READY` (`Vorabpauschale` / `KAP-INV` are outside batch output; use standalone `tastyworksTaxes.vorabpauschale`), short-stock § 43a closeouts flag `NOT FILING-READY`, and ambiguous splits fail closed. Every run checks EUR/USD invariants within `1e-6`.

See [docs/accounting.md](docs/accounting.md) for tax-law mapping and reconciliation rules, and [docs/input-schema.md](docs/input-schema.md) for 20/21/14-column CSV schemas and deduplication.

## Verification

Install the test extra (`python -m pip install '.[test]'`) and run:

```bash
python -m pytest test/
```

## License

MIT. See [LICENSE](LICENSE).
