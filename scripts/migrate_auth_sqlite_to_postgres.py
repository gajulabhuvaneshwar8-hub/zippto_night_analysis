"""
scripts/migrate_auth_sqlite_to_postgres.py
Safe, idempotent migration script to copy existing user accounts from local SQLite
(.auth_local/users.db) into Supabase PostgreSQL (DATABASE_URL).
- Preserves PBKDF2-SHA256 password_hash, role, timestamps, and lockout fields.
- NEVER prints plaintext passwords or password hashes.
- Defaults to --dry-run; pass --apply to write to PostgreSQL using ON CONFLICT DO NOTHING.
"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import auth  # noqa: E402


def read_sqlite_users(sqlite_path: Path) -> list[dict]:
    """Read existing accounts from SQLite safely (returns [] if DB missing)."""
    if not sqlite_path.exists():
        return []
    con = sqlite3.connect(str(sqlite_path))
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute(
            """
            SELECT email, display_name, password_hash, role,
                   failed_attempts, locked_until, created_at, last_login_at
            FROM users
            ORDER BY id ASC;
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


def migrate_users(
    sqlite_path: Path,
    pg_conn=None,
    apply: bool = False,
) -> dict:
    """Migrate accounts from SQLite into PostgreSQL with ON CONFLICT DO NOTHING."""
    users = read_sqlite_users(sqlite_path)
    role_counts = dict(Counter(str(u["role"]) for u in users))
    if not users:
        return {"source_count": 0, "inserted": 0, "skipped_existing": 0, "roles": {}, "mode": "dry_run" if not apply else "apply"}
    if not apply:
        return {"source_count": len(users), "inserted": 0, "skipped_existing": 0, "roles": role_counts, "mode": "dry_run"}

    owns_conn = pg_conn is None
    if owns_conn:
        cfg = auth.get_auth_config()
        auth._init_postgres_db(cfg)
        pg_conn = auth._connect_postgres(cfg)

    inserted = 0
    skipped = 0
    try:
        with pg_conn:
            with pg_conn.cursor() as cur:
                for u in users:
                    role = str(u["role"]).lower()
                    if role not in auth.STORED_ROLES:
                        role = "viewer"
                    cur.execute(
                        """
                        INSERT INTO public.users
                            (email, display_name, password_hash, role, failed_attempts, locked_until, created_at, last_login_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT DO NOTHING;
                        """,
                        (
                            str(u["email"]).strip().lower(),
                            str(u["display_name"]).strip(),
                            str(u["password_hash"]),
                            role,
                            max(0, int(u["failed_attempts"] or 0)),
                            float(u["locked_until"] or 0.0),
                            str(u["created_at"]),
                            u["last_login_at"],
                        ),
                    )
                    if cur.rowcount == 1:
                        inserted += 1
                    else:
                        skipped += 1
    finally:
        if owns_conn:
            pg_conn.close()

    return {
        "source_count": len(users),
        "inserted": inserted,
        "skipped_existing": skipped,
        "roles": role_counts,
        "mode": "apply",
    }


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="Migrate Zippto auth accounts from SQLite to Supabase PostgreSQL.")
    ap.add_argument("--sqlite-path", default=str(auth.DEFAULT_DB_PATH), help="Source SQLite users DB path.")
    ap.add_argument("--apply", action="store_true", help="Write accounts into DATABASE_URL (default is dry-run).")
    args = ap.parse_args()

    res = migrate_users(Path(args.sqlite_path), apply=args.apply)
    print(f"Migration mode: {res['mode']}")
    print(f"  Source SQLite accounts: {res['source_count']}")
    print(f"  Role breakdown:         {res['roles']}")
    if args.apply:
        print(f"  Inserted into Postgres: {res['inserted']}")
        print(f"  Skipped (already exist): {res['skipped_existing']}")
    else:
        print("  Dry-run complete. Re-run with --apply and DATABASE_URL set to execute migration.")


if __name__ == "__main__":
    main()
