"""Relief data commands.

python -m packages.core.relief.cli import-mclr PATH [--dry-run] [--allow-correction]
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from packages.core.db import SessionFactory
from packages.core.relief.rates_store import RateImportError, import_rates, read_rates_csv


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    mclr = commands.add_parser("import-mclr", help="import SBI MCLR history from CSV")
    mclr.add_argument("path", type=Path)
    mclr.add_argument("--dry-run", action="store_true", help="validate, then roll back")
    mclr.add_argument(
        "--allow-correction",
        action="store_true",
        help="overwrite stored rates that differ from the file",
    )
    args = parser.parse_args(argv)

    session = SessionFactory()
    try:
        summary = import_rates(
            session, read_rates_csv(args.path), allow_correction=args.allow_correction
        )
        counts = (
            f"{summary.inserted} inserted, {summary.unchanged} unchanged, "
            f"{summary.corrected} corrected"
        )
        if args.dry_run:
            session.rollback()
            print(f"valid: {counts} (dry run, nothing written)")
        else:
            session.commit()
            print(counts)
        return 0
    except RateImportError as err:
        session.rollback()
        print(f"import refused: {err}", file=sys.stderr)
        return 1
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
