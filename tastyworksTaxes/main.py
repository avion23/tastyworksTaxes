import argparse
import logging
import pathlib
from dataclasses import asdict, fields

import pandas as pd

from tastyworksTaxes.currency_gains import CurrencyRealization
from tastyworksTaxes.engine.reconciliation import ReconciliationReport
from tastyworksTaxes.fifo_processor import TradeResult
from tastyworksTaxes.printer import Printer
from tastyworksTaxes.tasty import Tasty


logger = logging.getLogger(__name__)


def init_argparse() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "input",
        nargs="+",
        help="Input file path(s) to the tastyworks csv export",
        type=pathlib.Path,
    )
    parser.add_argument(
        "-w",
        "--write-closed-trades",
        help="optional output path for the closed trades csv",
        type=pathlib.Path,
        required=False,
    )
    parser.add_argument(
        "--write-fx-realizations",
        help="optional output path for realized USD FX lots csv (filtered by --year when set)",
        type=pathlib.Path,
        required=False,
    )
    parser.add_argument(
        "--duplicates",
        choices=["fail", "keep"],
        default="keep",
        help=(
            "how to treat byte-identical rows within a single file (default: keep). "
            "'keep' loads every identical row as a separate fill: tastytrade exports "
            "partial fills of one order as identical rows. 'fail' rejects such files."
        ),
    )
    parser.add_argument(
        "--year",
        type=int,
        action="append",
        default=None,
        help="Filter report output to specific assessment year(s) (repeatable)",
    )
    parser.add_argument(
        "--fx-mode",
        choices=["include", "exclude"],
        default="include",
        help=(
            "Whether realized USD currency gains/losses (BMF Rn. 131) are included "
            "in Anlage KAP Z19/Z22 (default: include)"
        ),
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose debug logging",
    )
    return parser


def main() -> None:
    parser = init_argparse()
    args = parser.parse_args()
    logging.basicConfig(
        format="%(message)s",
        level=logging.DEBUG if args.verbose else logging.WARNING,
    )

    for input_path in args.input:
        if not input_path.is_file():
            parser.error(f"input file does not exist or is not a file: {input_path}")

    for out_path, label in (
        (args.write_closed_trades, "closed-trades"),
        (args.write_fx_realizations, "FX-realizations"),
    ):
        if out_path:
            input_resolved = {p.resolve() for p in args.input}
            if out_path.resolve() in input_resolved:
                parser.error(f"{label} output must not overwrite the input CSV")
            if not out_path.parent.is_dir():
                parser.error(
                    f"output directory does not exist or is not a directory: {out_path.parent}"
                )

    tasty_input = args.input[0] if len(args.input) == 1 else args.input
    t = Tasty(path=tasty_input, duplicates=args.duplicates)
    t.run()

    available_years = sorted(t.yearValues)
    if args.year:
        missing_years = [y for y in args.year if y not in t.yearValues]
        if missing_years:
            parser.error(
                f"requested year(s) {missing_years} not found in transaction history; "
                f"available years: {available_years}"
            )
        years_to_print = sorted(set(args.year))
    else:
        years_to_print = available_years

    include_fx = args.fx_mode == "include"
    for year in years_to_print:
        values = t.yearValues[year]
        print(f"Values for year {year} in Euro:")
        unverified_symbols = t.unverified_asset_symbols_by_year.get(year, set())
        if unverified_symbols:
            symbols = ", ".join(sorted(unverified_symbols))
            print("*** INCOMPLETE ASSET CLASSIFICATION - NOT FILING-READY ***")
            print(
                "The following symbols lack a verified classification in the asset registry. "
                "No partial exemption was applied; unknown symbols were treated as individual stocks and may be funds requiring "
                "different German tax treatment:"
            )
            print(symbols)
            print("Verify each symbol's stock/fund status before using this report for a tax filing.\n")
        short_stock_trades = t.short_stock_trades_by_year.get(year, [])
        if short_stock_trades:
            symbols = ", ".join(sorted({trade.symbol for trade in short_stock_trades}))
            print("*** CLOSED SHORT-STOCK TRADES - NOT FILING-READY ***")
            print(
                "Closed short-stock trades were detected for the following symbols: "
                f"{symbols}. A potential 30% substitute assessment may require separate "
                "tax treatment; this rule is not calculated by this report."
            )
            print("Review these trades manually before using this annual report for a tax filing.\n")
        unsupported_symbols = getattr(
            t, "unsupported_tax_category_symbols_by_year", {}
        ).get(year, set())
        if unsupported_symbols:
            symbols = ", ".join(sorted(unsupported_symbols))
            print("*** UNSUPPORTED TAX CATEGORY - NOT FILING-READY ***")
            print(
                "The following symbols require a tax category that this report does "
                f"not calculate: {symbols}"
            )
            print(
                "Calculate these entries manually before using this annual report "
                "for a tax filing.\n"
            )
        p = Printer(
            values=values,
            closed_trades=t.position_manager.closed_trades,
            assessment_year=year,
            include_fx=include_fx,
        )
        print(p.generateGermanTaxReport())

    reconciliation = getattr(t, "reconciliation_report", None)
    if isinstance(reconciliation, ReconciliationReport):
        status = "PASS" if reconciliation.passed else "FAIL"
        print(
            f"Plausibilitäts- & Abstimmungsprüfung: {status} "
            f"(max. Abweichung {reconciliation.max_eur_diff:.6f} EUR / {reconciliation.max_usd_diff:.6f} USD)"
        )
        print(
            f"  Geprüfte Invarianten ({reconciliation.checks_run}): "
            + "; ".join(reconciliation.details)
        )

    if args.write_closed_trades:
        logging.info("Writing closed trades")
        closed_trades = t.position_manager.closed_trades
        trades_data = [asdict(trade) for trade in closed_trades]
        columns = [field.name for field in fields(TradeResult)]
        pd.DataFrame(trades_data, columns=columns).to_csv(
            args.write_closed_trades, index=False
        )
    if args.write_fx_realizations:
        currency_results = getattr(t, "_last_currency_results", None)
        realizations = currency_results.realizations if currency_results else ()
        if args.year:
            selected_years = set(years_to_print)
            realizations = tuple(
                item for item in realizations if item.disposal_date.year in selected_years
            )
        fx_data = [asdict(item) for item in realizations]
        fx_columns = [field.name for field in fields(CurrencyRealization)]
        pd.DataFrame(fx_data, columns=fx_columns).to_csv(
            args.write_fx_realizations, index=False
        )
    logging.info("Done")


if __name__ == "__main__":
    main()
