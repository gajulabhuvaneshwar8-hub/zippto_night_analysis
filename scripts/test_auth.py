"""
scripts/test_auth.py
Headless unit & security test suite for app/auth.py (Login, Register, Lockout, RBAC, Admin Seed).
Uses tempfile.TemporaryDirectory() so zero stray database files are left in the repo.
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

import auth  # noqa: E402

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


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    with tempfile.TemporaryDirectory() as tmpdir:
        db = Path(tmpdir) / "users.db"

        print("=== 1. PASSWORD HASHING & VALIDATION ===")
        h1 = auth.hash_password("SecurePass123")
        h2 = auth.hash_password("SecurePass123")
        check("Salted hash produces distinct outputs", h1 != h2)
        check("Hash uses versioned PBKDF2-SHA256 600k format", h1.startswith("pbkdf2_sha256$600000$"), h1.split("$")[0] + "$" + h1.split("$")[1])
        check("verify_password accepts correct password", auth.verify_password("SecurePass123", h1))
        check("verify_password rejects wrong password", not auth.verify_password("WrongPass123", h1))
        check("verify_password rejects malformed hash", not auth.verify_password("SecurePass123", "not-a-hash"))
        check("validate_password rejects weak inputs", len(auth.validate_password("short")) == 2 and len(auth.validate_password("12345678")) == 1)
        check("validate_password accepts strong input", len(auth.validate_password("ValidPass9")) == 0)
        check("validate_email checks format", auth.validate_email("a@b.com") and not auth.validate_email("bad-email"))

        print("\n=== 2. REGISTRATION, ROLE LOCKDOWN & PLAINTEXT CHECK ===")
        r_ok = auth.register_user("  Alice@Zippto.Test  ", "Alice Analyst", "AlphaPass1", db_path=db)
        check("Register succeeds & normalizes email", r_ok["ok"] and r_ok["user"]["email"] == "alice@zippto.test")
        check("Self-registration forces role == 'viewer'", r_ok["user"]["role"] == "viewer")
        check("Returned user dict omits password_hash", "password_hash" not in r_ok["user"])

        r_dup = auth.register_user("ALICE@zippto.test", "Alice Two", "BetaPass2", db_path=db)
        check("Duplicate email rejected case-insensitively", not r_dup["ok"] and "already exists" in r_dup["error"].lower())

        r_weak = auth.register_user("weak@zippto.test", "Weak User", "abcdefg", db_path=db)
        check("Weak password rejected on register", not r_weak["ok"])

        r_bad_email = auth.register_user("not-an-email", "Bad Email", "StrongPass1", db_path=db)
        check("Invalid email rejected on register", not r_bad_email["ok"])

        con = sqlite3.connect(str(db))
        try:
            stored = con.execute("SELECT password_hash, role FROM users WHERE email = ?;", ("alice@zippto.test",)).fetchone()
        finally:
            con.close()
        check("Stored DB row contains no plaintext password", stored is not None and "AlphaPass1" not in stored[0] and stored[1] == "viewer")

        print("\n=== 3. SQL INJECTION & GENERIC ENUMERATION ERROR ===")
        sqli_reg = auth.register_user("' OR 1=1 --@evil.com", "Bad' --", "StrongPass1", db_path=db)
        check("SQLi-like register email rejected cleanly", not sqli_reg["ok"])
        sqli_login = auth.authenticate_user("' OR 1=1 --", "' OR 1=1 --", db_path=db)
        check("SQLi login fails cleanly", not sqli_login["ok"])

        bad_unknown = auth.authenticate_user("nobody@zippto.test", "AlphaPass1", db_path=db)
        bad_wrong = auth.authenticate_user("alice@zippto.test", "WrongPass9", db_path=db)
        check("Generic error identical for unknown email vs wrong password",
              bad_unknown["error"] == bad_wrong["error"] == auth.GENERIC_LOGIN_ERROR,
              repr(bad_unknown["error"]))

        # Verify table row count intact (only Alice)
        con = sqlite3.connect(str(db))
        try:
            cnt = int(con.execute("SELECT COUNT(*) FROM users;").fetchone()[0])
        finally:
            con.close()
        check("SQLi left users table intact (1 row)", cnt == 1, f"rows={cnt}")

        print("\n=== 4. FAILED-LOGIN LOCKOUT & COOLDOWN ===")
        lock_db = Path(tmpdir) / "lockout.db"
        auth.register_user("bob@zippto.test", "Bob Viewer", "BobPass123", db_path=lock_db)
        t0 = 1_700_000_000.0
        for i in range(4):
            res = auth.authenticate_user("bob@zippto.test", "WrongPass1", db_path=lock_db, now=t0 + i)
            assert not res["ok"]
        res5 = auth.authenticate_user("bob@zippto.test", "WrongPass1", db_path=lock_db, now=t0 + 4)
        check("5th consecutive failure triggers lockout", not res5["ok"] and "locked" in res5["error"].lower(), res5["error"])

        blocked_valid = auth.authenticate_user("bob@zippto.test", "BobPass123", db_path=lock_db, now=t0 + 60)
        check("Valid password blocked during lockout window", not blocked_valid["ok"] and "locked" in blocked_valid["error"].lower())

        after_cd = auth.authenticate_user("bob@zippto.test", "BobPass123", db_path=lock_db, now=t0 + 305)
        check("Valid password accepted after cooldown expires", after_cd["ok"] and "password_hash" not in after_cd["user"])

        print("\n=== 5. CHANGE PASSWORD ===")
        cp_bad = auth.change_password("bob@zippto.test", "WrongOld1", "NewBobPass9", db_path=lock_db)
        check("change_password rejects wrong current password", not cp_bad["ok"])
        cp_ok = auth.change_password("bob@zippto.test", "BobPass123", "NewBobPass9", db_path=lock_db)
        check("change_password succeeds with valid current password", cp_ok["ok"] and "password_hash" not in cp_ok["user"])
        old_fail = auth.authenticate_user("bob@zippto.test", "BobPass123", db_path=lock_db)
        new_ok = auth.authenticate_user("bob@zippto.test", "NewBobPass9", db_path=lock_db)
        check("Old password invalidated & new password accepted", (not old_fail["ok"]) and new_ok["ok"])

        print("\n=== 6. ENV-BASED ADMIN SEED (IDEMPOTENT) ===")
        seed_db = Path(tmpdir) / "seed.db"
        env_seed = {
            "AUTH_ADMIN_EMAIL": "admin@zippto.test",
            "AUTH_ADMIN_PASSWORD": "InitialAdmin9",
            "AUTH_DB_PATH": str(seed_db),
        }
        with patch.dict(os.environ, env_seed, clear=False):
            auth.init_auth_db(seed_db)
            a_ok = auth.authenticate_user("admin@zippto.test", "InitialAdmin9", db_path=seed_db)
            check("Env admin seed creates admin user", a_ok["ok"] and a_ok["user"]["role"] == "admin")
            auth.change_password("admin@zippto.test", "InitialAdmin9", "RotatedAdmin8", db_path=seed_db)
            auth.init_auth_db(seed_db)
            old_adm = auth.authenticate_user("admin@zippto.test", "InitialAdmin9", db_path=seed_db)
            rot_adm = auth.authenticate_user("admin@zippto.test", "RotatedAdmin8", db_path=seed_db)
            check("Second init_auth_db does NOT overwrite rotated admin password", (not old_adm["ok"]) and rot_adm["ok"])

        print("\n=== 7. RBAC & CONFIG PARSING ===")
        check("guest/viewer denied send_live_email", not auth.can_access("guest", "send_live_email") and not auth.can_access("viewer", "send_live_email"))
        check("guest/viewer allowed view_dashboard & export_reports",
              auth.can_access("guest", "view_dashboard")
              and auth.can_access("guest", "export_reports")
              and auth.can_access("viewer", "use_ai_analyst")
              and auth.can_access("viewer", "send_dry_run_email"))
        check("analyst/admin allowed send_live_email", auth.can_access("analyst", "send_live_email") and auth.can_access("admin", "send_live_email"))
        check("only admin allowed manage_users", auth.can_access("admin", "manage_users") and not auth.can_access("analyst", "manage_users"))
        check("unknown RBAC action denied by default", not auth.can_access("admin", "drop_database"))

        with patch.dict(os.environ, {"AUTH_ALLOW_GUEST": "false"}, clear=False):
            check("AUTH_ALLOW_GUEST='false' parsed False", auth.get_auth_config()["allow_guest"] is False)
        with patch.dict(os.environ, {"AUTH_ALLOW_GUEST": "true"}, clear=False):
            check("AUTH_ALLOW_GUEST='true' parsed True", auth.get_auth_config()["allow_guest"] is True)

    print(f"\n=== SUMMARY: {passed} PASSED, {failed} FAILED ===")
    if failed > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
