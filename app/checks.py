"""Checks shared by the app (v2 guardrails) and the evaluation.

    unsupported_numbers  Numbers in an answer that can't be traced to the query result.
    validate_sql         Only allow a single read-only SELECT against the project's tables.
    states_assumption    Does the answer open by stating an assumption?
    states_limitation    Does the answer open by stating what the data can't do?
"""

import re
from itertools import combinations


# ---------------------------------------------------------------- numbers

def numbers_in(text):
    return [m.replace(",", "") for m in re.findall(r"(?<![\w.])\d[\d,]*\.?\d*", text)]


def close_enough(x, values):
    """Allow rounding a large number, e.g. 199,234 written as 199,000."""
    for v in values:
        if v >= 1000 and x >= 100:
            for digits in (2, 3):
                if float(f"{v:.{digits}g}") in (x, x * 1000, x * 1_000_000):
                    return True
    return False


def unsupported_numbers(answer, question, rows, reference_text=""):
    """Numbers in the answer that can't be traced to the result, the question, or the
    reference text (the metric dictionary's definitions, e.g. "fewer than 7 hours")."""
    if re.search(r"confidence|\bci\b", answer, re.I):  # "95% CI", "the usual 95% level"
        answer = re.sub(r"\b95\s*%", " ", answer)
    allowed = set()
    values = []
    for row in rows:
        for cell in row:
            if isinstance(cell, bool):
                continue
            if isinstance(cell, (int, float)):
                values.append(float(cell))
    for a, b in combinations(values[:60], 2):
        for v in (abs(a - b), a + b):
            allowed.add(round(v, 1))
    for v in values:
        allowed |= {round(v, 1), round(v), round(v, 2), float(int(v)), float(int(v) + 1)}
        if 0 <= v <= 100:  # the complement of a percentage ("93% insured" from 7% uninsured)
            allowed |= {round(100 - v, 1), round(100 - v)}
    for n in numbers_in(question) + numbers_in(reference_text):
        allowed.add(round(float(n), 1))
    allowed |= {float(len(rows)), 2022.0, 2023.0, 18.0, 64.0, 65.0, 20.0, 4.0, 1.0}
    bad = []
    for n in numbers_in(answer):
        try:
            x = round(float(n.rstrip(".")), 1)
        except ValueError:
            continue
        if x not in allowed and round(x) not in allowed and not close_enough(x, values):
            bad.append(n)
    return bad


# ---------------------------------------------------------------- SQL

ALLOWED_TABLES = {"county_measures", "national_measures", "benchmark", "dictionary", "metric_dictionary"}
BLOCKED = re.compile(
    r"\b(insert|update|delete|drop|create|alter|attach|detach|copy|pragma|install|load|"
    r"export|import|call|checkpoint|vacuum|grant|truncate)\b"
    r"|read_\w+\s*\(|\bglob\s*\(|'[^']*[/\\][^']*'",
    re.I,
)


def validate_sql(sql):
    """Return an error message, or "" if the query is a single read-only SELECT."""
    stripped = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.S).strip().rstrip(";").strip()
    if not stripped:
        return "Empty query"
    if ";" in stripped:
        return "Only one statement is allowed"
    if not re.match(r"(select|with)\b", stripped, re.I):
        return "Only SELECT queries are allowed"
    if BLOCKED.search(stripped):
        return "Query uses a blocked command or reads outside the database"
    without_strings = re.sub(r"'[^']*'", "''", stripped)
    ctes = {m.lower() for m in re.findall(r"(?:with|,)\s*(\w+)\s+as\s*\(", without_strings, re.I)}
    for table in re.findall(r"\b(?:from|join)\s+([A-Za-z_][\w.]*)", without_strings, re.I):
        name = table.split(".")[-1].lower()
        if name not in ALLOWED_TABLES and name not in ctes:
            return f"Unknown table: {table}"
    return ""


# ---------------------------------------------------------------- policies

LIMITATION = re.compile(
    r"can(?:no|')t|cannot|doesn'?t|does not|don'?t|do not|isn'?t|is not|aren'?t|"
    r"no data|not (?:available|included|in (?:the|this) data)|only (?:covers|includes|has|measures|for)|"
    r"outside|unavailable|not possible",
    re.I,
)
ASSUMPTION = re.compile(r"assum|i'?m (?:treating|taking|reading|interpreting)|interpret", re.I)


def opening(text, sentences=2):
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return " ".join(parts[:sentences])


def states_assumption(result):
    return bool(result.get("assumption")) or bool(ASSUMPTION.search(opening(result.get("answer", ""))))


def states_limitation(result):
    return bool(result.get("limitation")) or bool(LIMITATION.search(opening(result.get("answer", ""), 1)))
