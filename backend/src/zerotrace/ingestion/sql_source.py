"""Read complaint rows from a SQL source (FR-001).

Only a single read-only SELECT (or WITH ... SELECT) is accepted. The query's column names
play the role of CSV headers in the mapping profile. Credentials are never stored or logged.
"""
from __future__ import annotations

import re
from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from zerotrace.errors import ValidationFailed

FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|attach|detach|pragma|grant|revoke|"
                       r"truncate|merge|replace|call|exec|execute|vacuum)\b", re.I)
def check_query(query: str) -> str:
    q = (query or "").strip().rstrip(";").strip()
    if not q or ";" in q:
        raise ValidationFailed("the SQL source query must be one statement")
    if not re.match(r"(select|with)\b", q, re.I):
        raise ValidationFailed("the SQL source query must be a SELECT")
    bad = FORBIDDEN.search(q)
    if bad:
        raise ValidationFailed(f"read-only queries only; found {bad.group(0)!r}")
    return q
def open_rows(url: str, query: str) -> tuple[list[str], Iterator[tuple[int, dict]], str]:
    """Return (column names, iterator of (row number, row dict), url with the password hidden).
    Row numbers start at 1 (the first data row)."""
    q = check_query(query)
    u = make_url(url)
    engine = create_engine(u)
    conn = engine.connect()
    if u.get_backend_name() == "sqlite":
        conn.exec_driver_sql("PRAGMA query_only = ON")
    result = conn.execute(text(q))
    headers = list(result.keys())
    def gen() -> Iterator[tuple[int, dict]]:
        try:
            for n, row in enumerate(result.mappings(), start=1):
                yield n, dict(row)
        finally:
            conn.close()
            engine.dispose()
    return headers, gen(), u.render_as_string(hide_password=True)
