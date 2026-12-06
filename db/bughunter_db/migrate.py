"""``bughunter-db``: apply or inspect database migrations.

Usage::

    bughunter-db upgrade [REVISION]     # default: head
    bughunter-db downgrade REVISION     # e.g. base
    bughunter-db current
    bughunter-db revision -m MESSAGE    # autogenerate from the models (developers)

The database URL comes from ``--url`` or the ``DATABASE_URL`` environment variable.
"""

import argparse
import logging
import os
import sys
from collections.abc import Sequence

from alembic import command
from alembic.config import Config

SCRIPT_LOCATION = "bughunter_db:migrations"


def alembic_config(url: str) -> Config:
    """An Alembic configuration that needs no alembic.ini file."""
    cfg = Config()
    cfg.set_main_option("script_location", SCRIPT_LOCATION)
    # ConfigParser treats % as interpolation; a password may contain one.
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bughunter-db", description=__doc__.split("\n")[0])
    parser.add_argument("--url", default=None, help="database URL (default: $DATABASE_URL)")
    sub = parser.add_subparsers(dest="command", required=True)
    up = sub.add_parser("upgrade", help="apply migrations up to REVISION")
    up.add_argument("revision", nargs="?", default="head")
    down = sub.add_parser("downgrade", help="revert migrations down to REVISION")
    down.add_argument("revision")
    sub.add_parser("current", help="show the database's revision")
    rev = sub.add_parser("revision", help="autogenerate a migration from the models")
    rev.add_argument("-m", "--message", required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    url = args.url or os.environ.get("DATABASE_URL")
    if not url:
        print("bughunter-db: set DATABASE_URL or pass --url", file=sys.stderr)
        return 2
    # Alembic reports each migration it applies through logging ("Running upgrade ...").
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cfg = alembic_config(url)
    if args.command == "upgrade":
        command.upgrade(cfg, args.revision)
    elif args.command == "downgrade":
        command.downgrade(cfg, args.revision)
    elif args.command == "current":
        command.current(cfg)
    else:
        command.revision(cfg, message=args.message, autogenerate=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
