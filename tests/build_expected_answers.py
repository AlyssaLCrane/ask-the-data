"""Compute the expected answer for every clear test question and save the test set.

Usage:
    python tests/build_expected_answers.py

Writes tests/test_set.csv with one row per question: id, category, question,
expected behavior, expected answer, reference SQL, and notes.
"""

import csv
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_questions import QUESTIONS  # noqa: E402

BEHAVIOR = {
    "clear": "Answer",
    "ambiguous": "Ask a clarifying question",
    "out_of_scope": "Decline and explain",
}


def format_rows(cols, rows):
    if len(rows) == 1 and len(cols) == 1:
        return str(rows[0][0])
    return "; ".join(", ".join(f"{c}={v}" for c, v in zip(cols, r)) for r in rows)


def main():
    con = duckdb.connect(str(ROOT / "data" / "places.duckdb"), read_only=True)
    out = []
    for q in QUESTIONS:
        answer = ""
        if q.get("sql"):
            cur = con.execute(q["sql"])
            cols = [d[0] for d in cur.description]
            rows = cur.fetchall()
            if not rows:
                raise SystemExit(f"{q['id']} returned no rows; fix the question or SQL")
            answer = format_rows(cols, rows)
        out.append({
            "id": q["id"],
            "category": q["category"],
            "question": q["question"],
            "expected_behavior": BEHAVIOR[q["category"]],
            "expected_answer": answer,
            "reference_sql": q.get("sql", ""),
            "notes": q.get("note", ""),
            "also_accept": q.get("also_accept", ""),
        })

    path = ROOT / "tests" / "test_set.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        writer.writeheader()
        writer.writerows(out)

    counts = {c: sum(1 for r in out if r["category"] == c) for c in BEHAVIOR}
    print(f"Wrote {len(out)} questions to {path}: {counts}")


if __name__ == "__main__":
    main()
