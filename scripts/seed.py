"""Load the demo data into the database.

Creates the tables first if they are missing. Refuses to run when the tables
already hold rows; pass --reset to clear them and reseed, or --if-empty for
safe first-boot setup guarded by a PostgreSQL advisory lock.

--dataset overwatch also books every desk for an Overwatch match in the
current (or next) time block.
"""

import argparse
import sys
from contextlib import closing

from esports.database import (
    DATASETS,
    clear,
    connect,
    create_tables,
    database_target,
    has_tables,
    row_count,
    seed,
    seed_if_empty,
    table_counts,
)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reset", action="store_true", help="Delete existing rows before seeding.")
    mode.add_argument(
        "--if-empty",
        action="store_true",
        help="Create missing tables and seed only if empty, guarded by a Postgres advisory lock.",
    )
    parser.add_argument(
        "--dataset",
        choices=["default", *DATASETS],
        default="default",
        help="Scenario to load on top of the demo data.",
    )
    args = parser.parse_args(argv)

    with closing(connect()) as db:
        if args.if_empty:
            if not seed_if_empty(db, args.dataset):
                print(f"{database_target()} already has data; skipping seed.")
                return
        elif not has_tables(db):
            create_tables(db)
            print(f"Created tables in {database_target()}")
            seed(db, args.dataset)
        elif row_count(db):
            if not args.reset:
                target = database_target()
                print(
                    f"{target} already has data. Run with --reset to replace it, or run scripts/clear.py first.",
                    file=sys.stderr,
                )
                sys.exit(1)
            clear(db)
            print("Cleared existing rows")
            seed(db, args.dataset)
        else:
            seed(db, args.dataset)

        for table, count in table_counts(db).items():
            print(f"  {table}: {count}")
        print(f"Seeded {database_target()} ({args.dataset})")


if __name__ == "__main__":
    main()
