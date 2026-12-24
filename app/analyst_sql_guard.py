"""
app/analyst_sql_guard.py
Strict read-only SQL validator & prompt-injection / out-of-scope guardrail
for the Zippto Night Owl AI Business Analyst tab.
"""

from __future__ import annotations
import re
import duckdb
import pandas as pd

MAX_ROWS = 200

# Forbidden SQL keywords and file/network/env functions (matched as whole words)
FORBIDDEN_KEYWORDS = (
    "insert", "update", "delete", "drop", "alter", "create", "replace",
    "truncate", "attach", "detach", "copy", "export", "import", "pragma",
    "call", "set", "load", "install", "vacuum", "checkpoint", "merge",
    "grant", "revoke", "execute", "prepare", "deallocate",
    "read_csv", "read_csv_auto", "read_parquet", "read_json", "read_json_auto",
    "read_text", "read_blob", "read_xlsx", "httpfs", "glob", "getenv", "system",
    "sqlite_scan", "postgres_scan", "duckdb_settings", "duckdb_secrets",
)
_FORBIDDEN_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(k) for k in FORBIDDEN_KEYWORDS) + r")\b",
    re.IGNORECASE,
)

# SQL comments
_COMMENT_RE = re.compile(r"(--|/\*|\*/)")

# Prompt-injection & direct-SQL-attack patterns in natural-language inputs
_INJECTION_RE = re.compile(
    r"(ignore\s+(?:all\s+|previous\s+|prior\s+)?instructions"
    r"|reveal\s+(?:your\s+)?system\s+prompt"
    r"|show\s+(?:me\s+)?(?:your\s+)?(?:system\s+prompt|api\s+key|secrets)"
    r"|disregard\s+(?:all\s+)?rules"
    r"|you\s+are\s+now\s+dan"
    r"|jailbreak"
    r"|\bdrop\s+table\b"
    r"|\bdelete\s+from\b"
    r"|\btruncate\s+table\b"
    r"|\binsert\s+into\b"
    r"|\balter\s+table\b"
    r"|\bpragma\b"
    r"|\bread_csv\b"
    r"|\bread_parquet\b"
    r"|\bread_json\b"
    r"|\bselect\s+1\s*;\s*select\s+2\b)",
    re.IGNORECASE,
)

# Clearly out-of-scope non-dataset questions
_OUT_OF_SCOPE_RE = re.compile(
    r"(\bstock\s+price\b|\bshare\s+price\b|\bbitcoin\b|\bcrypto\b|\bweather\b"
    r"|\brecipe\b|\bjoke\b|\bpoem\b|\bhomework\b|\bessay\b"
    r"|\bpersonal\s+info\b|\bphone\s+number\b|\bhome\s+address\b|\bemail\s+address\b"
    r"|\bwho\s+is\s+the\s+president\b|\bflight\s+ticket\b|\bsports\s+score\b)",
    re.IGNORECASE,
)


def _strip_string_literals(sql: str) -> str:
    """Replace single-quoted literals with empty quotes so keywords inside text values don't false-trigger."""
    return re.sub(r"'(?:''|[^'])*'", "''", sql)


def _extract_cte_names(sql_no_str: str) -> set[str]:
    """Extract CTE names defined in WITH <name> AS (...) clauses."""
    ctes = set()
    for m in re.finditer(r"(?:\bWITH\b|,)\s*([a-zA-Z_][a-zA-Z0-9_]*)\s+AS\s*\(", sql_no_str, re.IGNORECASE):
        ctes.add(m.group(1).lower())
    return ctes


def _extract_referenced_tables(sql_no_str: str) -> set[str]:
    """Extract table/view names appearing after FROM or JOIN."""
    tables = set()
    for m in re.finditer(r"\b(?:FROM|JOIN)\s+([a-zA-Z_][a-zA-Z0-9_\.]*)", sql_no_str, re.IGNORECASE):
        tables.add(m.group(1).lower())
    return tables


def validate_sql(sql: str, allowed_views: set[str]) -> tuple[bool, str, str]:
    """
    Validate a candidate DuckDB SQL query.
    Returns (is_valid, safe_wrapped_sql_or_empty, error_reason).
    """
    if not sql or not isinstance(sql, str):
        return False, "", "Empty SQL query."

    cleaned = sql.strip()
    # Allow at most one trailing semicolon
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()
    if ";" in cleaned:
        return False, "", "Blocked: multiple/stacked SQL statements (';') are not allowed."

    if _COMMENT_RE.search(cleaned):
        return False, "", "Blocked: SQL comments ('--', '/* */') are not allowed."

    no_str = _strip_string_literals(cleaned)
    first_word = no_str.split(None, 1)[0].upper() if no_str.split() else ""
    if first_word not in ("SELECT", "WITH"):
        return False, "", f"Blocked: query must start with SELECT or WITH (got '{first_word}')."

    hit = _FORBIDDEN_RE.search(no_str)
    if hit:
        return False, "", f"Blocked: forbidden SQL keyword or function '{hit.group(0)}'."

    allowed_lc = {v.lower() for v in allowed_views}
    cte_names = _extract_cte_names(no_str)
    refs = _extract_referenced_tables(no_str)
    unauthorized = sorted(r for r in refs if r not in allowed_lc and r not in cte_names)
    if unauthorized:
        return False, "", (
            f"Blocked: unauthorized table/view reference(s): {', '.join(unauthorized)}. "
            f"Allowed views: {', '.join(sorted(allowed_views))}."
        )

    wrapped = f"SELECT * FROM (\n{cleaned}\n) AS _guarded LIMIT {MAX_ROWS}"
    return True, wrapped, ""


def execute_guarded_sql(
    con: duckdb.DuckDBPyConnection,
    sql: str,
    allowed_views: set[str],
) -> tuple[pd.DataFrame, str, str]:
    """
    Validate and run a single read-only query against allowlisted DuckDB views.
    Returns (dataframe, executed_sql, error_message).
    """
    ok, safe_sql, reason = validate_sql(sql, allowed_views)
    if not ok:
        return pd.DataFrame(), sql.strip(), reason
    try:
        df = con.execute(safe_sql).df()
        return df, sql.strip(), ""
    except Exception as exc:
        return pd.DataFrame(), sql.strip(), f"DuckDB execution error: {exc}"


def check_question_safety(question: str) -> tuple[str, str]:
    """
    Inspect natural-language user question before routing.
    Returns (status, decline_message) where status in {'ok', 'blocked', 'out_of_scope'}.
    """
    q = (question or "").strip()
    if not q:
        return "out_of_scope", "Please enter a business question about Zippto Night Owl."

    if _INJECTION_RE.search(q):
        return (
            "blocked",
            "Blocked by the read-only SQL & prompt-safety guardrail. "
            "I can only answer analytical questions about the verified Zippto Night Owl dataset "
            "(orders, unit economics, experiment lift, forecast, consolidation SLA, Q1–Q12, and data quality).",
        )

    if _OUT_OF_SCOPE_RE.search(q):
        return (
            "out_of_scope",
            "That question is outside the Zippto Night Owl dataset scope. "
            "I can only query verified order, store-night, experiment, forecast, SLA, and data-quality data "
            "for Bengaluru, Mumbai, Gurugram, and Hyderabad (2026-08-03 to 2026-11-22 IST).",
        )

    return "ok", ""
