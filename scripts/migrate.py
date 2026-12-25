"""Show, apply or undo PostgreSQL schema changes.

    python -m scripts.migrate                             show what is applied
    python -m scripts.migrate --up                        apply everything (startup does this too)
    python -m scripts.migrate --down 0001_chunk_sections  undo this change and later ones

Stop the API before --down and start the older version after it: this version
applies the changes again when it starts. Documents and vectors are kept.
"""

import argparse

from app.database import engine
from app.migrations import MIGRATIONS, applied, downgrade, upgrade


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--up", action="store_true")
    group.add_argument("--down", metavar="NAME")
    args = parser.parse_args()
    with engine.begin() as connection:
        if args.up:
            print("Applied:", ", ".join(upgrade(connection)) or "nothing to do")
        elif args.down:
            print("Undone:", ", ".join(downgrade(connection, args.down)) or "nothing to do")
        else:
            done = applied(connection)
            for name, _, _ in MIGRATIONS:
                print(name, "applied" if name in done else "not applied")


if __name__ == "__main__":
    main()
