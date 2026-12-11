# CSV Input Schemas and Deduplication

## Exporting from TastyTrade

Export **Transactions** history from the TastyTrade activity page (not Orders or Activity summaries). If broker row limits require splitting your account history across multiple exports, pass all CSV files directly to `tastyworks-taxes` instead of merging them by hand.

Input CSV files must be UTF-8 encoded (UTF-8 BOM is accepted) and non-empty.

## Supported CSV schemas

### 1. TastyTrade 20-column and 21-column exports

The TastyTrade export header must match the ordered 20-column schema:

`Date`, `Type`, `Sub Type`, `Action`, `Symbol`, `Instrument Type`, `Description`, `Value`, `Quantity`, `Average Price`, `Commissions`, `Fees`, `Multiplier`, `Root Symbol`, `Underlying Symbol`, `Expiration Date`, `Strike Price`, `Call or Put`, `Order #`, `Currency`

A 21-column variant with `Total` between `Order #` and `Currency` is also accepted; `Total` is ignored.

Validation rules for TastyTrade exports:

- `Date`: ISO 8601 timestamp with an explicit timezone offset (`Z`, `+HH:MM`, `+HHMM`, or `+HH`).
- `Currency`: must be `USD`.
- `Value`, `Quantity`, `Fees`: non-blank US-format numbers (optional `,` thousands separators, `.` decimal point) on all rows; fees combine `abs(Commissions) + abs(Fees)`.
- Position rows (`Trade` or `Receive Deliver`): non-blank `Symbol` and `Instrument Type` (`Equity` or `Equity Option`).
- `Trade` rows: non-blank `Action`, `Average Price`, `Commissions`, and `Order #`.
- Option rows (`Equity Option`): valid `Expiration Date` (`%m/%d/%y`), `Call or Put` (`C`, `P`, `CALL`, or `PUT`), positive `Strike Price`, and positive `Multiplier`. Option `Average Price` is divided by `100` internally.

### 2. Normalized 14-column internal schema

For programmatic workflows, a normalized 14-column internal CSV schema is accepted (all 14 columns required, any column order):

`Date/Time`, `Transaction Code`, `Transaction Subcode`, `Symbol`, `Buy/Sell`, `Open/Close`, `Quantity`, `Expiration Date`, `Strike`, `Call/Put`, `Price`, `Fees`, `Amount`, `Description`

Optional columns and defaults:

| Column | Default when absent or blank |
| --- | --- |
| `Underlying Symbol` | Falls back to `Symbol` |
| `Multiplier` | `100` |
| `Order #` | `""` (empty string) |
| `Currency` | `USD` (must be `USD` if provided) |

Validation rules for the internal schema:

- `Date/Time`: ISO 8601 timestamp (timezone offset optional; naive timestamps use UTC for chronological ordering).
- `Amount`: required non-blank finite US-format number.
- `Fees`: required non-blank on `Trade` rows and nonnegative everywhere.
- Option rows (any row with `Call/Put` in `{C, P}`, a non-blank `Expiration Date`, or nonzero `Strike`): require `Call/Put` in `{C, P}`, valid `Expiration Date`, positive `Strike`, and positive `Multiplier`.

## Intra-file duplicate rows (`--duplicates`)

TastyTrade exports partial fills of a single order as byte-identical rows sharing the same `Order #`. Those rows represent distinct fills: dropping them breaks position balances (`Position close exceeds available position`).

- **`--duplicates keep` (default)**: Keeps all byte-identical rows within each single input file and logs a warning with the count loaded (plus an extra warning if any intra-file identical rows are non-`Trade` rows).
- **`--duplicates fail`**: Rejects any single input file containing byte-identical rows and lists the CSV line numbers for manual review. Use this flag if a single file was assembled manually from overlapping exports:

```bash
tastyworks-taxes --duplicates fail transactions.csv
```

## Multi-file exports and cross-file deduplication

Pass multiple export files directly to the CLI:

```bash
tastyworks-taxes 2023.csv 2024.csv 2025.csv
```

Multi-file loading follows three rules:

1. **Per-file normalization**: Each CSV is loaded and normalized individually first, preserving intra-file partial fills.
2. **Cross-file multiset deduplication**: Overlaps across files are removed by multiset multiplicity (keeping up to the maximum count observed in any prior file, adding only extra occurrences beyond that count). The composite identity key uses 18 normalized fields: absolute UTC timestamp, `Order #`, `Currency`, `Transaction Code`, `Transaction Subcode`, `Symbol`, `Underlying Symbol`, `Multiplier`, `Buy/Sell`, `Open/Close`, `Quantity`, `Expiration Date`, `Strike`, `Call/Put`, `Price`, `Fees`, `Amount`, and `Description`. This removes overlapping export rows even when files mix 20- and 21-column headers or different timezone offsets, while preserving legitimate split fills within a single file.
3. **Deterministic ordering**: Combined rows are stably sorted by absolute UTC timestamp, tie-broken by `Order #` and source row order. Physical option settlements and corporate-action close/open legs apply deterministic same-timestamp tie-breaking during processing so close legs and option assignments run before dependent open or stock-delivery legs.
