"""
app/auth.py
Authentication & RBAC backend with persistent Supabase PostgreSQL support
and preserved local SQLite rollback/reference storage.
- Passwords hashed with PBKDF2-HMAC-SHA256 (600,000 iterations, random 16-byte salt)
  and verified using hmac.compare_digest.
- Parameterized SQL throughout ('%s' for PostgreSQL, '?' for SQLite).
- Per-email failed-login lockout persisted in the active database.
- Self-registration ALWAYS assigns lowest signed-in role ('viewer').
- Optional initial admin seed ONLY from AUTH_ADMIN_EMAIL / AUTH_ADMIN_PASSWORD.
- When DATABASE_URL is configured (or AUTH_STORAGE_BACKEND='postgres'), DB failures
  return a safe generic error and NEVER silently fall back to SQLite or leak secrets.
- Zero Streamlit UI imports so unit tests run completely headless.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = REPO_ROOT / ".auth_local" / "users.db"

PBKDF2_ALGO = "sha256"
PBKDF2_ITERATIONS = 600_000
PBKDF2_PREFIX = "pbkdf2_sha256"
SALT_BYTES = 16

VALID_ROLES = ("guest", "viewer", "analyst", "admin")
STORED_ROLES = ("viewer", "analyst", "admin")

GENERIC_LOGIN_ERROR = "Invalid email or password."
GENERIC_DB_ERROR = "Authentication service is temporarily unavailable. Please try again shortly."
MISSING_PG_URL_ERROR = "PostgreSQL backend is selected, but DATABASE_URL is not configured."
MISSING_PG_DRIVER_ERROR = "PostgreSQL driver (psycopg) is not installed."

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_LOCAL_PG_HOSTS = {"localhost", "127.0.0.1", "::1"}
_ROLE_PERMISSIONS: dict[str, set[str]] = {
    "view_dashboard": {"guest", "viewer", "analyst", "admin"},
    "use_ai_analyst": {"guest", "viewer", "analyst", "admin"},
    "use_voice_analyst": {"guest", "viewer", "analyst", "admin"},
    "view_alerts": {"guest", "viewer", "analyst", "admin"},
    "view_ml": {"guest", "viewer", "analyst", "admin"},
    "export_reports": {"guest", "viewer", "analyst", "admin"},
    "send_dry_run_email": {"guest", "viewer", "analyst", "admin"},
    "send_live_email": {"analyst", "admin"},
    "manage_users": {"admin"},
}

# Precomputed dummy hash so unknown-email login still spends PBKDF2 work.
_DUMMY_SALT_HEX = "00" * SALT_BYTES
_DUMMY_HASH = f"{PBKDF2_PREFIX}${PBKDF2_ITERATIONS}${_DUMMY_SALT_HEX}${'00' * 32}"

POSTGRES_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS public.users (
    id              BIGSERIAL PRIMARY KEY,
    email           TEXT NOT NULL,
    display_name    TEXT NOT NULL,
    password_hash   TEXT NOT NULL,
    role            TEXT NOT NULL DEFAULT 'viewer'
                    CHECK (role IN ('viewer', 'analyst', 'admin')),
    failed_attempts INTEGER NOT NULL DEFAULT 0 CHECK (failed_attempts >= 0),
    locked_until    DOUBLE PRECISION NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_login_at   TIMESTAMPTZ
);
"""
POSTGRES_INDEX_SQL = """
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower
    ON public.users (LOWER(email));
"""


class AuthBackendError(RuntimeError):
    """Raised internally when the configured auth database cannot be reached safely."""


def _get_setting(name: str, default: str = "") -> str:
    """Read optional setting from st.secrets first, then os.environ (safe outside Streamlit)."""
    try:
        import streamlit as st

        if hasattr(st, "secrets") and name in st.secrets:
            val = str(st.secrets[name]).strip()
            if val != "":
                return val
    except Exception:
        pass
    return os.environ.get(name, default).strip()


def _parse_bool(raw: str, default: bool) -> bool:
    val = str(raw or "").strip().lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    return default


def _parse_int(raw: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(str(raw).strip()))
    except (TypeError, ValueError):
        return default


def get_auth_config() -> dict:
    """Return authentication configuration from st.secrets / os.environ with safe defaults."""
    db_raw = _get_setting("AUTH_DB_PATH", "")
    db_path = Path(db_raw) if db_raw else DEFAULT_DB_PATH
    database_url = _get_setting("DATABASE_URL", "")
    backend_pref = _get_setting("AUTH_STORAGE_BACKEND", "auto").lower()
    if backend_pref not in ("auto", "postgres", "sqlite"):
        backend_pref = "auto"
    return {
        "auth_required": _parse_bool(_get_setting("AUTH_REQUIRED", "true"), True),
        "allow_guest": _parse_bool(_get_setting("AUTH_ALLOW_GUEST", "true"), True),
        "database_url": database_url,
        "storage_backend": backend_pref,
        "db_sslmode": _get_setting("AUTH_DB_SSLMODE", ""),
        "db_connect_timeout": _parse_int(_get_setting("AUTH_DB_CONNECT_TIMEOUT", "8"), 8, minimum=1),
        "db_path": db_path,
        "min_password_len": _parse_int(_get_setting("AUTH_MIN_PASSWORD_LEN", "8"), 8, minimum=6),
        "max_failed_attempts": _parse_int(_get_setting("AUTH_MAX_FAILED_ATTEMPTS", "5"), 5, minimum=1),
        "lockout_seconds": _parse_int(_get_setting("AUTH_LOCKOUT_SECONDS", "300"), 300, minimum=1),
        "admin_email": _get_setting("AUTH_ADMIN_EMAIL", "").lower(),
        "admin_password": _get_setting("AUTH_ADMIN_PASSWORD", ""),
    }


def active_backend(db_path: str | Path | None = None) -> str:
    """
    Determine active storage backend.
    - Explicit db_path always targets SQLite (preserves headless SQLite unit tests & rollback).
    - AUTH_STORAGE_BACKEND='postgres' forces PostgreSQL.
    - AUTH_STORAGE_BACKEND='sqlite' forces SQLite rollback.
    - 'auto' picks PostgreSQL whenever DATABASE_URL is configured, else SQLite.
    """
    if db_path is not None:
        return "sqlite"
    cfg = get_auth_config()
    pref = cfg["storage_backend"]
    if pref == "postgres":
        return "postgres"
    if pref == "sqlite":
        return "sqlite"
    return "postgres" if cfg["database_url"] else "sqlite"


def normalize_postgres_dsn(dsn: str, default_sslmode: str = "") -> str:
    """
    Ensure non-local PostgreSQL DSNs (e.g. Supabase) enforce SSL ('sslmode=require')
    unless sslmode is already present in the query string.
    """
    raw = str(dsn or "").strip()
    if not raw:
        return ""
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://"):]
    parts = urlsplit(raw)
    if parts.scheme not in ("postgresql", "postgres"):
        return raw
    query_pairs = dict(parse_qsl(parts.query, keep_blank_values=True))
    host = (parts.hostname or "").lower()
    if "sslmode" not in query_pairs:
        if default_sslmode:
            query_pairs["sslmode"] = default_sslmode
        elif host and host not in _LOCAL_PG_HOSTS:
            query_pairs["sslmode"] = "require"
    new_query = urlencode(query_pairs)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, parts.fragment))


def redact_dsn(dsn: str) -> str:
    """Return DSN with username/password masked for safe diagnostics."""
    raw = str(dsn or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
        host = parts.hostname or "<host>"
        port = f":{parts.port}" if parts.port else ""
        return f"{parts.scheme}://***:***@{host}{port}{parts.path}"
    except Exception:
        return "<redacted-dsn>"


def _resolve_db_path(db_path: str | Path | None = None) -> Path:
    return Path(db_path) if db_path is not None else get_auth_config()["db_path"]


def _connect_sqlite(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path), timeout=10)
    con.row_factory = sqlite3.Row
    return con


def _import_psycopg():
    try:
        import psycopg
        from psycopg.rows import dict_row
        return psycopg, dict_row
    except ImportError as exc:
        raise AuthBackendError(MISSING_PG_DRIVER_ERROR) from exc


def _connect_postgres(cfg: dict | None = None):
    """Open a short-lived PostgreSQL connection safe for Supabase Pooler (PgBouncer)."""
    conf = cfg if cfg is not None else get_auth_config()
    raw_dsn = conf["database_url"]
    if not raw_dsn:
        raise AuthBackendError(MISSING_PG_URL_ERROR)
    dsn = normalize_postgres_dsn(raw_dsn, conf["db_sslmode"])
    psycopg, dict_row = _import_psycopg()
    try:
        # prepare_threshold=None disables server-side prepared statements for Supabase transaction pooler compatibility.
        return psycopg.connect(
            dsn,
            row_factory=dict_row,
            connect_timeout=int(conf["db_connect_timeout"]),
            prepare_threshold=None,
        )
    except AuthBackendError:
        raise
    except Exception as exc:
        raise AuthBackendError(GENERIC_DB_ERROR) from exc


def _is_unique_violation(exc: Exception) -> bool:
    """Detect PostgreSQL unique constraint violations without requiring hard import."""
    if isinstance(exc, sqlite3.IntegrityError):
        return True
    name = type(exc).__name__
    pgcode = getattr(exc, "sqlstate", None) or getattr(exc, "pgcode", None)
    return name == "UniqueViolation" or pgcode == "23505"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_ts(val) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is None:
            val = val.replace(tzinfo=timezone.utc)
        return val.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(val)


def _normalize_email(email: str) -> str:
    return str(email or "").strip().lower()


def _public_user(row) -> dict:
    """Return safe user dict — NEVER includes password_hash."""
    return {
        "id": int(row["id"]),
        "email": str(row["email"]),
        "display_name": str(row["display_name"]),
        "role": str(row["role"]),
        "created_at": _fmt_ts(row["created_at"]),
        "last_login_at": _fmt_ts(row["last_login_at"]),
    }


def make_guest_user() -> dict:
    return {
        "id": None,
        "email": "",
        "display_name": "Guest Viewer",
        "role": "guest",
        "created_at": None,
        "last_login_at": None,
    }


def hash_password(password: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    """Hash password with PBKDF2-HMAC-SHA256 and a random 16-byte salt."""
    if not isinstance(password, str) or not password:
        raise ValueError("Password must be a non-empty string.")
    salt = secrets.token_bytes(SALT_BYTES)
    dk = hashlib.pbkdf2_hmac(PBKDF2_ALGO, password.encode("utf-8"), salt, iterations)
    return f"{PBKDF2_PREFIX}${iterations}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify password against versioned PBKDF2 hash using constant-time comparison."""
    if not isinstance(password, str) or not isinstance(stored_hash, str):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 4 or parts[0] != PBKDF2_PREFIX:
        return False
    try:
        iterations = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected = bytes.fromhex(parts[3])
    except (ValueError, TypeError):
        return False
    if iterations < 1 or not salt or not expected:
        return False
    candidate = hashlib.pbkdf2_hmac(PBKDF2_ALGO, password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(candidate, expected)


def validate_email(email: str) -> bool:
    norm = _normalize_email(email)
    return bool(norm) and len(norm) <= 254 and bool(_EMAIL_RE.match(norm))


def validate_display_name(name: str) -> bool:
    cleaned = str(name or "").strip()
    if len(cleaned) < 2 or len(cleaned) > 80:
        return False
    return not any(ord(ch) < 32 for ch in cleaned)


def validate_password(password: str, min_len: int | None = None) -> list[str]:
    """Return list of human-readable password policy errors (empty list == valid)."""
    req_len = int(min_len) if min_len is not None else get_auth_config()["min_password_len"]
    pwd = str(password or "")
    errors: list[str] = []
    if len(pwd) < req_len:
        errors.append(f"Password must be at least {req_len} characters long.")
    if not re.search(r"[A-Za-z]", pwd):
        errors.append("Password must include at least one letter.")
    if not re.search(r"[0-9]", pwd):
        errors.append("Password must include at least one digit.")
    return errors


def _init_sqlite_db(cfg: dict, path: Path) -> Path:
    con = _connect_sqlite(path)
    try:
        with con:
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT UNIQUE NOT NULL COLLATE NOCASE,
                    display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('viewer', 'analyst', 'admin')) DEFAULT 'viewer',
                    failed_attempts INTEGER NOT NULL DEFAULT 0,
                    locked_until REAL NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    last_login_at TEXT
                );
                """
            )
            admin_email = cfg["admin_email"]
            admin_pwd = cfg["admin_password"]
            if admin_email and admin_pwd and validate_email(admin_email) and not validate_password(admin_pwd, cfg["min_password_len"]):
                exists = con.execute(
                    "SELECT 1 FROM users WHERE email = ?;",
                    (admin_email,),
                ).fetchone()
                if exists is None:
                    con.execute(
                        """
                        INSERT INTO users (email, display_name, password_hash, role, failed_attempts, locked_until, created_at)
                        VALUES (?, ?, ?, 'admin', 0, 0, ?);
                        """,
                        (admin_email, "Admin", hash_password(admin_pwd), _now_iso()),
                    )
    finally:
        con.close()
    return path


def _init_postgres_db(cfg: dict) -> str:
    con = _connect_postgres(cfg)
    try:
        with con:
            with con.cursor() as cur:
                cur.execute(POSTGRES_SCHEMA_SQL)
                cur.execute(POSTGRES_INDEX_SQL)
                # Use a SAVEPOINT so a permission error on non-owner roles cannot abort the transaction.
                cur.execute("SAVEPOINT sp_rls;")
                try:
                    cur.execute("ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;")
                    cur.execute("RELEASE SAVEPOINT sp_rls;")
                except Exception:
                    cur.execute("ROLLBACK TO SAVEPOINT sp_rls;")
                admin_email = cfg["admin_email"]
                admin_pwd = cfg["admin_password"]
                if admin_email and admin_pwd and validate_email(admin_email) and not validate_password(admin_pwd, cfg["min_password_len"]):
                    cur.execute(
                        "SELECT 1 FROM public.users WHERE LOWER(email) = %s;",
                        (admin_email,),
                    )
                    if cur.fetchone() is None:
                        cur.execute(
                            """
                            INSERT INTO public.users (email, display_name, password_hash, role, failed_attempts, locked_until, created_at)
                            VALUES (%s, %s, %s, 'admin', 0, 0, %s)
                            ON CONFLICT DO NOTHING;
                            """,
                            (admin_email, "Admin", hash_password(admin_pwd), _now_iso()),
                        )
    except AuthBackendError:
        raise
    except Exception as exc:
        raise AuthBackendError(GENERIC_DB_ERROR) from exc
    finally:
        con.close()
    return "postgres"


def init_auth_db(db_path: str | Path | None = None):
    """Initialize users table on the active backend (PostgreSQL or SQLite rollback)."""
    cfg = get_auth_config()
    backend = active_backend(db_path)
    if backend == "postgres":
        return _init_postgres_db(cfg)
    return _init_sqlite_db(cfg, _resolve_db_path(db_path))


def check_db_health(db_path: str | Path | None = None) -> dict:
    """Safely check auth backend connectivity without leaking secrets or DSNs."""
    backend = active_backend(db_path)
    try:
        init_auth_db(db_path)
        return {"ok": True, "backend": backend, "error": None}
    except AuthBackendError as exc:
        return {"ok": False, "backend": backend, "error": str(exc)}
    except Exception:
        return {"ok": False, "backend": backend, "error": GENERIC_DB_ERROR}


def _lockout_message(remaining_seconds: int) -> str:
    if remaining_seconds >= 60:
        mins = (remaining_seconds + 59) // 60
        return f"Account temporarily locked after repeated failed attempts. Try again in {mins} minute(s)."
    return f"Account temporarily locked after repeated failed attempts. Try again in {remaining_seconds} second(s)."


def register_user(
    email: str,
    display_name: str,
    password: str,
    db_path: str | Path | None = None,
) -> dict:
    """Register a new user. Self-registration ALWAYS forces role='viewer'."""
    cfg = get_auth_config()
    norm_email = _normalize_email(email)
    clean_name = str(display_name or "").strip()

    if not validate_display_name(clean_name):
        return {"ok": False, "user": None, "error": "Display name must be 2–80 characters."}
    if not validate_email(norm_email):
        return {"ok": False, "user": None, "error": "Please enter a valid email address."}
    pwd_errors = validate_password(password, cfg["min_password_len"])
    if pwd_errors:
        return {"ok": False, "user": None, "error": " ".join(pwd_errors)}

    backend = active_backend(db_path)
    pwd_hash = hash_password(password)
    created_ts = _now_iso()

    if backend == "postgres":
        try:
            _init_postgres_db(cfg)
            con = _connect_postgres(cfg)
            try:
                with con:
                    with con.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO public.users (email, display_name, password_hash, role, failed_attempts, locked_until, created_at)
                            VALUES (%s, %s, %s, 'viewer', 0, 0, %s)
                            RETURNING id, email, display_name, role, created_at, last_login_at;
                            """,
                            (norm_email, clean_name, pwd_hash, created_ts),
                        )
                        row = cur.fetchone()
                return {"ok": True, "user": _public_user(row), "error": None}
            except Exception as exc:
                if _is_unique_violation(exc):
                    return {"ok": False, "user": None, "error": "An account with this email already exists."}
                return {"ok": False, "user": None, "error": GENERIC_DB_ERROR}
            finally:
                con.close()
        except AuthBackendError as exc:
            return {"ok": False, "user": None, "error": str(exc)}
        except Exception:
            return {"ok": False, "user": None, "error": GENERIC_DB_ERROR}

    # SQLite rollback / local dev path
    try:
        path = _init_sqlite_db(cfg, _resolve_db_path(db_path))
        con = _connect_sqlite(path)
        try:
            try:
                with con:
                    con.execute(
                        """
                        INSERT INTO users (email, display_name, password_hash, role, failed_attempts, locked_until, created_at)
                        VALUES (?, ?, ?, 'viewer', 0, 0, ?);
                        """,
                        (norm_email, clean_name, pwd_hash, created_ts),
                    )
            except sqlite3.IntegrityError:
                return {"ok": False, "user": None, "error": "An account with this email already exists."}

            row = con.execute(
                "SELECT id, email, display_name, role, created_at, last_login_at FROM users WHERE email = ?;",
                (norm_email,),
            ).fetchone()
            return {"ok": True, "user": _public_user(row), "error": None}
        finally:
            con.close()
    except Exception:
        return {"ok": False, "user": None, "error": GENERIC_DB_ERROR}


def authenticate_user(
    email: str,
    password: str,
    db_path: str | Path | None = None,
    now: float | None = None,
) -> dict:
    """Authenticate email/password with persistent failed-attempt lockout."""
    cfg = get_auth_config()
    norm_email = _normalize_email(email)
    ts = float(now) if now is not None else time.time()

    if not norm_email or not password:
        return {"ok": False, "user": None, "error": GENERIC_LOGIN_ERROR}

    backend = active_backend(db_path)

    if backend == "postgres":
        try:
            _init_postgres_db(cfg)
            con = _connect_postgres(cfg)
            try:
                with con:
                    with con.cursor() as cur:
                        cur.execute(
                            """
                            SELECT id, email, display_name, password_hash, role,
                                   failed_attempts, locked_until, created_at, last_login_at
                            FROM public.users
                            WHERE LOWER(email) = %s
                            FOR UPDATE;
                            """,
                            (norm_email,),
                        )
                        row = cur.fetchone()
                        if row is None:
                            verify_password(password, _DUMMY_HASH)
                            return {"ok": False, "user": None, "error": GENERIC_LOGIN_ERROR}

                        locked_until = float(row["locked_until"] or 0.0)
                        if locked_until > ts:
                            remaining = int(max(1, round(locked_until - ts)))
                            return {"ok": False, "user": None, "error": _lockout_message(remaining)}

                        if not verify_password(password, str(row["password_hash"])):
                            prior_fails = 0 if (0 < locked_until <= ts) else int(row["failed_attempts"] or 0)
                            new_fails = prior_fails + 1
                            new_locked = (ts + cfg["lockout_seconds"]) if new_fails >= cfg["max_failed_attempts"] else 0.0
                            cur.execute(
                                "UPDATE public.users SET failed_attempts = %s, locked_until = %s WHERE id = %s;",
                                (new_fails, new_locked, int(row["id"])),
                            )
                            if new_locked > ts:
                                mins = max(1, (cfg["lockout_seconds"] + 59) // 60)
                                return {"ok": False, "user": None, "error": f"Too many failed attempts. Account locked for {mins} minute(s)."}
                            return {"ok": False, "user": None, "error": GENERIC_LOGIN_ERROR}

                        login_ts = _now_iso()
                        cur.execute(
                            """
                            UPDATE public.users
                            SET failed_attempts = 0, locked_until = 0, last_login_at = %s
                            WHERE id = %s
                            RETURNING id, email, display_name, role, created_at, last_login_at;
                            """,
                            (login_ts, int(row["id"])),
                        )
                        updated = cur.fetchone()
                return {"ok": True, "user": _public_user(updated), "error": None}
            finally:
                con.close()
        except AuthBackendError as exc:
            return {"ok": False, "user": None, "error": str(exc)}
        except Exception:
            return {"ok": False, "user": None, "error": GENERIC_DB_ERROR}

    # SQLite rollback / local dev path
    try:
        path = _init_sqlite_db(cfg, _resolve_db_path(db_path))
        con = _connect_sqlite(path)
        try:
            row = con.execute(
                """
                SELECT id, email, display_name, password_hash, role,
                       failed_attempts, locked_until, created_at, last_login_at
                FROM users
                WHERE email = ?;
                """,
                (norm_email,),
            ).fetchone()

            if row is None:
                verify_password(password, _DUMMY_HASH)
                return {"ok": False, "user": None, "error": GENERIC_LOGIN_ERROR}

            locked_until = float(row["locked_until"] or 0.0)
            if locked_until > ts:
                remaining = int(max(1, round(locked_until - ts)))
                return {"ok": False, "user": None, "error": _lockout_message(remaining)}

            if not verify_password(password, str(row["password_hash"])):
                prior_fails = 0 if (0 < locked_until <= ts) else int(row["failed_attempts"] or 0)
                new_fails = prior_fails + 1
                new_locked = (ts + cfg["lockout_seconds"]) if new_fails >= cfg["max_failed_attempts"] else 0.0
                with con:
                    con.execute(
                        "UPDATE users SET failed_attempts = ?, locked_until = ? WHERE id = ?;",
                        (new_fails, new_locked, int(row["id"])),
                    )
                if new_locked > ts:
                    mins = max(1, (cfg["lockout_seconds"] + 59) // 60)
                    return {
                        "ok": False,
                        "user": None,
                        "error": f"Too many failed attempts. Account locked for {mins} minute(s).",
                    }
                return {"ok": False, "user": None, "error": GENERIC_LOGIN_ERROR}

            login_ts = _now_iso()
            with con:
                con.execute(
                    "UPDATE users SET failed_attempts = 0, locked_until = 0, last_login_at = ? WHERE id = ?;",
                    (login_ts, int(row["id"])),
                )
            updated = con.execute(
                "SELECT id, email, display_name, role, created_at, last_login_at FROM users WHERE id = ?;",
                (int(row["id"]),),
            ).fetchone()
            return {"ok": True, "user": _public_user(updated), "error": None}
        finally:
            con.close()
    except Exception:
        return {"ok": False, "user": None, "error": GENERIC_DB_ERROR}


def change_password(
    email: str,
    current_password: str,
    new_password: str,
    db_path: str | Path | None = None,
) -> dict:
    """Change a user's password after verifying the current password and policy rules."""
    cfg = get_auth_config()
    norm_email = _normalize_email(email)
    if not validate_email(norm_email):
        return {"ok": False, "user": None, "error": "Invalid account email."}

    pwd_errors = validate_password(new_password, cfg["min_password_len"])
    if pwd_errors:
        return {"ok": False, "user": None, "error": " ".join(pwd_errors)}
    if current_password == new_password:
        return {"ok": False, "user": None, "error": "New password must be different from your current password."}

    backend = active_backend(db_path)

    if backend == "postgres":
        try:
            _init_postgres_db(cfg)
            con = _connect_postgres(cfg)
            try:
                with con:
                    with con.cursor() as cur:
                        cur.execute(
                            """
                            SELECT id, email, display_name, password_hash, role, created_at, last_login_at
                            FROM public.users
                            WHERE LOWER(email) = %s
                            FOR UPDATE;
                            """,
                            (norm_email,),
                        )
                        row = cur.fetchone()
                        if row is None or not verify_password(current_password, str(row["password_hash"])):
                            return {"ok": False, "user": None, "error": "Current password is incorrect."}

                        new_hash = hash_password(new_password)
                        cur.execute(
                            """
                            UPDATE public.users
                            SET password_hash = %s, failed_attempts = 0, locked_until = 0
                            WHERE id = %s;
                            """,
                            (new_hash, int(row["id"])),
                        )
                return {"ok": True, "user": _public_user(row), "error": None}
            finally:
                con.close()
        except AuthBackendError as exc:
            return {"ok": False, "user": None, "error": str(exc)}
        except Exception:
            return {"ok": False, "user": None, "error": GENERIC_DB_ERROR}

    # SQLite rollback / local dev path
    try:
        path = _init_sqlite_db(cfg, _resolve_db_path(db_path))
        con = _connect_sqlite(path)
        try:
            row = con.execute(
                "SELECT id, email, display_name, password_hash, role, created_at, last_login_at FROM users WHERE email = ?;",
                (norm_email,),
            ).fetchone()
            if row is None or not verify_password(current_password, str(row["password_hash"])):
                return {"ok": False, "user": None, "error": "Current password is incorrect."}

            new_hash = hash_password(new_password)
            with con:
                con.execute(
                    "UPDATE users SET password_hash = ?, failed_attempts = 0, locked_until = 0 WHERE id = ?;",
                    (new_hash, int(row["id"])),
                )
            return {"ok": True, "user": _public_user(row), "error": None}
        finally:
            con.close()
    except Exception:
        return {"ok": False, "user": None, "error": GENERIC_DB_ERROR}


def can_access(role: str, action: str) -> bool:
    """Centralized RBAC check (deny by default)."""
    allowed = _ROLE_PERMISSIONS.get(str(action or "").strip())
    if not allowed:
        return False
    return str(role or "").strip().lower() in allowed
