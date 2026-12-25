"""
scripts/test_auth_postgres.py
Comprehensive PostgreSQL auth tests for app/auth.py and scripts/migrate_auth_sqlite_to_postgres.py.
- Always runs full in-memory mocked psycopg tests verifying parameterized %s SQL, SSL DSN
  normalization, secret redaction, cross-session persistence, lockout, role lockdown,
  graceful DB failure (ZERO silent fallback to SQLite), and SQLite->Postgres migration.
- When TEST_DATABASE_URL or DATABASE_URL is set in env, also runs a live PostgreSQL
  integration check (creating & cleaning up a temporary test email only).
"""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "scripts"))

import auth  # noqa: E402
import migrate_auth_sqlite_to_postgres as mig  # noqa: E402

passed = 0
failed = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"  [PASS] {name}" + (f" ({detail})" if detail else ""))
    else:
        failed += 1
        print(f"  [FAIL] {name}" + (f" — {detail}" if detail else ""))


class FakeUniqueViolation(Exception):
    sqlstate = "23505"


class FakePgStore:
    """In-memory relational stand-in for public.users to test cross-session Postgres logic."""

    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}
        self.next_id = 1
        self.queries: list[tuple[str, tuple | None]] = []
        self.rls_enabled = False
        self.schema_created = False
        self.index_created = False


class FakeCursor:
    def __init__(self, store: FakePgStore) -> None:
        self.store = store
        self._last_row = None
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql: str, params=None):
        s = " ".join(sql.split())
        self.store.queries.append((s, params))
        self._last_row = None
        self.rowcount = 0

        if s.startswith("CREATE TABLE IF NOT EXISTS public.users"):
            self.store.schema_created = True
            return
        if s.startswith("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower"):
            self.store.index_created = True
            return
        if s.startswith(("SAVEPOINT", "RELEASE SAVEPOINT", "ROLLBACK TO SAVEPOINT")):
            return
        if s.startswith("ALTER TABLE public.users ENABLE ROW LEVEL SECURITY"):
            self.store.rls_enabled = True
            return
        if s.startswith("SELECT 1 FROM public.users WHERE LOWER(email) = %s"):
            key = str(params[0]).lower()
            self._last_row = {"?column?": 1} if key in self.store.rows else None
            return
        if s.startswith("INSERT INTO public.users"):
            if "VALUES (%s, %s, %s, 'viewer'" in s:
                email, name, phash, created_at = params
                role, fails, locked, last_login = "viewer", 0, 0.0, None
            elif "VALUES (%s, %s, %s, 'admin'" in s:
                email, name, phash, created_at = params
                role, fails, locked, last_login = "admin", 0, 0.0, None
            else:
                email, name, phash, role, fails, locked, created_at, last_login = params
            key = str(email).lower()
            if key in self.store.rows:
                if "ON CONFLICT DO NOTHING" in s:
                    self.rowcount = 0
                    return
                raise FakeUniqueViolation("duplicate key value violates unique constraint")
            rec = {
                "id": self.store.next_id,
                "email": str(email),
                "display_name": str(name),
                "password_hash": str(phash),
                "role": str(role),
                "failed_attempts": int(fails),
                "locked_until": float(locked),
                "created_at": str(created_at),
                "last_login_at": last_login,
            }
            self.store.next_id += 1
            self.store.rows[key] = rec
            self.rowcount = 1
            if "RETURNING" in s:
                self._last_row = dict(rec)
            return
        if "FROM public.users WHERE LOWER(email) = %s" in s:
            key = str(params[0]).lower()
            rec = self.store.rows.get(key)
            self._last_row = dict(rec) if rec is not None else None
            return
        if s.startswith("UPDATE public.users SET failed_attempts = %s, locked_until = %s WHERE id = %s"):
            fails, locked, uid = params
            for rec in self.store.rows.values():
                if rec["id"] == int(uid):
                    rec["failed_attempts"] = int(fails)
                    rec["locked_until"] = float(locked)
                    self.rowcount = 1
            return
        if s.startswith("UPDATE public.users SET failed_attempts = 0, locked_until = 0, last_login_at = %s WHERE id = %s"):
            login_ts, uid = params
            for rec in self.store.rows.values():
                if rec["id"] == int(uid):
                    rec["failed_attempts"] = 0
                    rec["locked_until"] = 0.0
                    rec["last_login_at"] = str(login_ts)
                    self._last_row = dict(rec)
                    self.rowcount = 1
            return
        if s.startswith("UPDATE public.users SET password_hash = %s, failed_attempts = 0, locked_until = 0 WHERE id = %s"):
            new_hash, uid = params
            for rec in self.store.rows.values():
                if rec["id"] == int(uid):
                    rec["password_hash"] = str(new_hash)
                    rec["failed_attempts"] = 0
                    rec["locked_until"] = 0.0
                    self.rowcount = 1
            return
        raise AssertionError(f"Unhandled SQL in FakeCursor: {s}")

    def fetchone(self):
        return self._last_row


class FakePgConn:
    def __init__(self, store: FakePgStore) -> None:
        self.store = store
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def cursor(self):
        return FakeCursor(self.store)

    def close(self):
        self.closed = True


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    print("=== 1. BACKEND SELECTION, SSL DSN & SECRET REDACTION ===")
    with patch.dict(os.environ, {"DATABASE_URL": "", "AUTH_STORAGE_BACKEND": "auto"}, clear=False):
        check("Empty DATABASE_URL selects sqlite", auth.active_backend() == "sqlite")
    with patch.dict(os.environ, {"DATABASE_URL": "postgresql://u:p@db.example.supabase.co:5432/postgres", "AUTH_STORAGE_BACKEND": "auto"}, clear=False):
        check("Set DATABASE_URL auto-selects postgres", auth.active_backend() == "postgres")
        check("Explicit db_path keeps sqlite rollback/tests", auth.active_backend(Path("tmp.db")) == "sqlite")
    with patch.dict(os.environ, {"DATABASE_URL": "postgresql://u:p@db.example.supabase.co:5432/postgres", "AUTH_STORAGE_BACKEND": "sqlite"}, clear=False):
        check("AUTH_STORAGE_BACKEND='sqlite' forces rollback", auth.active_backend() == "sqlite")
    with patch.dict(os.environ, {"DATABASE_URL": "", "AUTH_STORAGE_BACKEND": "postgres"}, clear=False):
        h_miss = auth.check_db_health()
        check("postgres backend without DATABASE_URL fails gracefully", not h_miss["ok"] and "DATABASE_URL" in h_miss["error"])

    dsn_supa = auth.normalize_postgres_dsn("postgres://postgres.ref:secret123@aws-0-ap-south-1.pooler.supabase.com:6543/postgres")
    check("postgres:// normalized & sslmode=require appended", dsn_supa.startswith("postgresql://") and "sslmode=require" in dsn_supa, auth.redact_dsn(dsn_supa))
    dsn_local = auth.normalize_postgres_dsn("postgresql://postgres:pw@localhost:5432/postgres")
    check("localhost DSN does not force sslmode=require", "sslmode=require" not in dsn_local)
    redacted = auth.redact_dsn("postgresql://postgres.ref:SuperSecretPw9@aws-0.pooler.supabase.com:6543/postgres?sslmode=require")
    check("redact_dsn masks password & username", "SuperSecretPw9" not in redacted and "***:***" in redacted, redacted)

    print("\n=== 2. POSTGRESQL AUTH LIFECYCLE (MOCKED PSYCOPG, CROSS-SESSION) ===")
    store = FakePgStore()
    pg_env = {
        "DATABASE_URL": "postgresql://postgres.ref:SecretPw99@aws-0-ap-south-1.pooler.supabase.com:6543/postgres",
        "AUTH_STORAGE_BACKEND": "auto",
        "AUTH_ADMIN_EMAIL": "admin@zippto.test",
        "AUTH_ADMIN_PASSWORD": "AdminSeedPass9",
    }

    def fake_connect(cfg=None):
        return FakePgConn(store)

    with patch.dict(os.environ, pg_env, clear=False), patch.object(auth, "_connect_postgres", side_effect=fake_connect):
        h = auth.check_db_health()
        check("Postgres init creates table, unique index & enables RLS", h["ok"] and store.schema_created and store.index_created and store.rls_enabled)
        check("Env admin seed created 'admin' role in Postgres", "admin@zippto.test" in store.rows and store.rows["admin@zippto.test"]["role"] == "admin")

        # Register in session 1
        r1 = auth.register_user("  Priya@Zippto.Test  ", "Priya Analyst", "PriyaPass123")
        check("Postgres register succeeds & forces 'viewer'", r1["ok"] and r1["user"]["role"] == "viewer" and "password_hash" not in r1["user"])
        check("Stored Postgres hash has NO plaintext password", "PriyaPass123" not in store.rows["priya@zippto.test"]["password_hash"] and store.rows["priya@zippto.test"]["password_hash"].startswith("pbkdf2_sha256$600000$"))

        r_dup = auth.register_user("PRIYA@zippto.test", "Duplicate", "OtherPass9")
        check("Duplicate email rejected cleanly (UniqueViolation)", not r_dup["ok"] and "already exists" in r_dup["error"].lower())

        # New session login check (fresh connection object every call)
        l_bad1 = auth.authenticate_user("nobody@zippto.test", "PriyaPass123")
        l_bad2 = auth.authenticate_user("priya@zippto.test", "WrongPass99")
        check("Generic error identical for unknown vs wrong password", l_bad1["error"] == l_bad2["error"] == auth.GENERIC_LOGIN_ERROR)

        # Lockout across calls (1 wrong attempt already recorded above -> 4 more lock)
        t0 = 1_700_000_000.0
        for i in range(3):
            auth.authenticate_user("priya@zippto.test", "WrongPass99", now=t0 + i)
        l_lock = auth.authenticate_user("priya@zippto.test", "WrongPass99", now=t0 + 3)
        check("5th consecutive Postgres failure triggers lockout", not l_lock["ok"] and "locked" in l_lock["error"].lower())
        l_blk = auth.authenticate_user("priya@zippto.test", "PriyaPass123", now=t0 + 60)
        check("Valid password blocked during Postgres lockout", not l_blk["ok"] and "locked" in l_blk["error"].lower())
        l_ok = auth.authenticate_user("priya@zippto.test", "PriyaPass123", now=t0 + 305)
        check("Valid password succeeds in new session after cooldown", l_ok["ok"] and l_ok["user"]["email"] == "priya@zippto.test" and l_ok["user"]["last_login_at"] is not None)

        # Change password
        cp_bad = auth.change_password("priya@zippto.test", "WrongOld1", "PriyaNew999")
        check("Postgres change_password rejects wrong current password", not cp_bad["ok"])
        cp_ok = auth.change_password("priya@zippto.test", "PriyaPass123", "PriyaNew999")
        check("Postgres change_password succeeds", cp_ok["ok"])
        check("Old password rejected & new password accepted", (not auth.authenticate_user("priya@zippto.test", "PriyaPass123")["ok"]) and auth.authenticate_user("priya@zippto.test", "PriyaNew999")["ok"])

        # SQL injection check
        sqli = auth.authenticate_user("' OR 1=1 --", "' OR 1=1 --")
        check("SQLi login fails cleanly & leaves row count intact", (not sqli["ok"]) and len(store.rows) == 2)

        # Verify parameterized SQL (%s used, zero raw password literals inside SQL strings)
        leaked_sql = [sql for sql, _ in store.queries if "PriyaPass123" in sql or "PriyaNew999" in sql or "AdminSeedPass9" in sql]
        check("Zero plaintext passwords embedded in SQL queries", len(leaked_sql) == 0, str(leaked_sql))

    print("\n=== 3. GRACEFUL DB FAILURE (NO SILENT SQLITE FALLBACK, NO SECRET LEAK) ===")
    with tempfile.TemporaryDirectory() as td:
        sentinel_sqlite = Path(td) / "should_not_exist.db"
        fail_env = {
            "DATABASE_URL": "postgresql://postgres.ref:TopSecretDbPw@aws-0.pooler.supabase.com:6543/postgres",
            "AUTH_STORAGE_BACKEND": "postgres",
            "AUTH_DB_PATH": str(sentinel_sqlite),
        }
        with patch.dict(os.environ, fail_env, clear=False), patch("psycopg.connect", side_effect=OSError("connection refused to TopSecretDbPw")):
            res_reg = auth.register_user("fail@zippto.test", "Fail User", "FailPass123")
            res_log = auth.authenticate_user("fail@zippto.test", "FailPass123")
            res_cp = auth.change_password("fail@zippto.test", "FailPass123", "FailPass456")
            check("DB outage returns ok=False with generic message", (not res_reg["ok"]) and (not res_log["ok"]) and (not res_cp["ok"]) and res_log["error"] == auth.GENERIC_DB_ERROR)
            check("Error message leaks ZERO password/host/DSN", "TopSecretDbPw" not in res_log["error"] and "supabase" not in res_log["error"])
            check("DB outage does NOT silently fall back to SQLite", not sentinel_sqlite.exists())

    print("\n=== 4. SQLITE -> POSTGRES MIGRATION TOOL ===")
    with tempfile.TemporaryDirectory() as td:
        src_db = Path(td) / "legacy.db"
        auth.register_user("legacy@zippto.test", "Legacy Viewer", "LegacyPass9", db_path=src_db)
        # Promote one user directly in SQLite to simulate an existing analyst account
        scon = sqlite3.connect(str(src_db))
        try:
            with scon:
                scon.execute("UPDATE users SET role='analyst' WHERE email='legacy@zippto.test';")
        finally:
            scon.close()

        dry = mig.migrate_users(src_db, apply=False)
        check("Migration dry-run reports 1 analyst without modifying Postgres", dry["mode"] == "dry_run" and dry["source_count"] == 1 and dry["roles"] == {"analyst": 1})

        mig_store = FakePgStore()
        app1 = mig.migrate_users(src_db, pg_conn=FakePgConn(mig_store), apply=True)
        app2 = mig.migrate_users(src_db, pg_conn=FakePgConn(mig_store), apply=True)
        check("Migration apply inserts 1 user & preserves analyst role", app1["inserted"] == 1 and mig_store.rows["legacy@zippto.test"]["role"] == "analyst")
        check("Migration re-run is idempotent (ON CONFLICT DO NOTHING)", app2["inserted"] == 0 and app2["skipped_existing"] == 1)

    print("\n=== 5. OPTIONAL LIVE POSTGRES INTEGRATION TEST ===")
    live_dsn = os.environ.get("TEST_DATABASE_URL", "").strip() or os.environ.get("DATABASE_URL", "").strip()
    if not live_dsn:
        print("  [SKIP] No live TEST_DATABASE_URL or DATABASE_URL configured in this environment.")
    else:
        import uuid
        tag_email = f"ci_probe_{uuid.uuid4().hex[:10]}@zippto.test"
        with patch.dict(os.environ, {"DATABASE_URL": live_dsn, "AUTH_STORAGE_BACKEND": "postgres"}, clear=False):
            reg_live = auth.register_user(tag_email, "CI Probe", "LiveProbePass9")
            log_live = auth.authenticate_user(tag_email, "LiveProbePass9")
            check("Live Postgres register & cross-session login succeeded", reg_live["ok"] and log_live["ok"])
            # Clean up probe row
            con = auth._connect_postgres()
            try:
                with con:
                    with con.cursor() as cur:
                        cur.execute("DELETE FROM public.users WHERE LOWER(email) = %s;", (tag_email,))
            finally:
                con.close()

    print(f"\n=== SUMMARY: {passed} PASSED, {failed} FAILED ===")
    if failed > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
