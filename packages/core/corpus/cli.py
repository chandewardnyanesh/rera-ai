"""Load the curated legal corpus into the database.

python -m packages.core.corpus.cli corpus-data            # validate and load
python -m packages.core.corpus.cli corpus-data --dry-run  # validate only
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy.orm import Session

from packages.core.corpus.loader import load_corpus_dir
from packages.core.corpus.store import replace_corpus
from packages.core.corpus.validation import CorpusValidationError
from packages.core.db import SessionFactory


def load(directory: Path, session: Session) -> int:
    """Validate `directory` and replace the stored corpus in `session`'s transaction."""
    return replace_corpus(session, load_corpus_dir(directory))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("directory", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="validate, then roll back")
    args = parser.parse_args(argv)

    session = SessionFactory()
    try:
        count = load(args.directory, session)
        if args.dry_run:
            session.rollback()
            print(f"valid: {count} provision versions (dry run, nothing written)")
        else:
            session.commit()
            print(f"loaded {count} provision versions")
        return 0
    except CorpusValidationError as err:
        session.rollback()
        print(f"corpus invalid: {err}", file=sys.stderr)
        return 1
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
