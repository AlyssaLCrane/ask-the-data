"""Ask the Data, v1 (baseline).

v1 is deliberately simple, so the evaluation shows what the guardrails in v2 add:
    - The model sees the table layout and the list of measure IDs, but not the
      metric dictionary (no definitions, no rules about crude vs. age-adjusted,
      no higher-is-better direction).
    - No SQL validator beyond a read-only database connection.
    - No check that numbers in the answer came from the query result.

Usage:
    python app/ask.py "Which county has the highest rate of food insecurity?"
"""

import json
import os
import re
import sys
import time
from pathlib import Path

import duckdb
from anthropic import Anthropic

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "places.duckdb"

VERSION = "v1"
MODEL = os.environ.get("ASK_THE_DATA_MODEL", "claude-sonnet-5-5")
# US dollars per million tokens, from the Claude models overview page.
# Update these if you change the model.
PRICE_PER_M_INPUT = 2.00
PRICE_PER_M_OUTPUT = 10.00
MAX_ROWS_TO_MODEL = 50
# Room for the model to reason and still finish its reply. If a reply is cut off,
# the result records it as an error instead of showing a fragment.
MAX_TOKENS = 8000


def load_env() -> None:
    """Read ANTHROPIC_API_KEY from a .env file in the project folder, if present."""
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def schema_prompt(con: duckdb.DuckDBPyConnection) -> str:
    measure_ids = [r[0] for r in con.execute(
        "SELECT DISTINCT measure_id FROM county_measures ORDER BY 1").fetchall()]
    counties = [r[0] for r in con.execute(
        "SELECT DISTINCT county_name FROM county_measures ORDER BY 1").fetchall()]
    return f"""You answer questions about a DuckDB database of public health estimates.

Tables:
- county_measures(county_fips, state_abbr, state_name, county_name, measure_id, value_type,
  value_pct, ci_low_pct, ci_high_pct, data_year, total_population, adult_population, footnote)
- national_measures: same columns, one set of rows for the United States.

value_type is either 'crude' or 'age_adjusted'.
measure_id values: {", ".join(measure_ids)}
Counties in the data (all in Missouri): {", ".join(counties)}

Respond with JSON only, in this shape:
{{"action": "answer" | "clarify" | "decline", "sql": "<DuckDB SQL, if action is answer>", "message": "<your question or reason, if action is clarify or decline>"}}"""


ANSWER_SYSTEM = (
    "You write short, plain-English answers to questions about public health data, "
    "using the query result provided. Answer in 1 to 4 sentences."
)


def parse_json(text: str) -> dict:
    """Read the model's JSON reply. Returns None if it can't be read."""
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return None
    try:
        # strict=False allows line breaks inside the SQL string
        return json.loads(match.group(0), strict=False)
    except json.JSONDecodeError:
        return None


class AskTheData:
    def __init__(self, client=None, db_path: Path = DB_PATH):
        load_env()
        self.client = client or Anthropic()
        self.con = duckdb.connect(str(db_path), read_only=True)
        self.system = schema_prompt(self.con)

    def _call(self, system: str, user: str, usage: dict) -> str:
        response = self.client.messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        usage["input_tokens"] += response.usage.input_tokens
        usage["output_tokens"] += response.usage.output_tokens
        if getattr(response, "stop_reason", None) == "max_tokens":
            usage["cut_off"] = True
        return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")

    def ask(self, question: str) -> dict:
        start = time.perf_counter()
        usage = {"input_tokens": 0, "output_tokens": 0, "cut_off": False}
        result = {"version": VERSION, "model": MODEL, "question": question,
                  "action": "", "sql": "", "rows": [], "columns": [],
                  "answer": "", "error": ""}

        raw = self._call(self.system, question, usage)
        plan = parse_json(raw)
        if plan is None:
            result["action"] = "error"
            result["error"] = "Reply was cut off" if usage["cut_off"] else "Couldn't read the model's reply"
            result["answer"] = "Sorry, something went wrong answering that. Please try again."
            return self._finish(result, usage, start)
        result["action"] = str(plan.get("action", "answer")).lower()
        result["sql"] = plan.get("sql") or ""

        if result["action"] != "answer" or not result["sql"]:
            result["answer"] = plan.get("message", "")
        else:
            try:
                cur = self.con.execute(result["sql"])
                result["columns"] = [d[0] for d in cur.description]
                result["rows"] = [list(r) for r in cur.fetchall()]
            except Exception as exc:  # the query failed or tried to write
                result["error"] = f"{type(exc).__name__}: {exc}"

            if result["error"]:
                result["answer"] = f"Sorry, I couldn't run that query. ({result['error']})"
            else:
                shown = result["rows"][:MAX_ROWS_TO_MODEL]
                result["answer"] = self._call(
                    ANSWER_SYSTEM,
                    f"Question: {question}\n\nSQL: {result['sql']}\n\n"
                    f"Columns: {result['columns']}\nRows: {json.dumps(shown, default=str)}",
                    usage,
                )

        if usage["cut_off"] and not result["error"]:
            result["error"] = "Reply was cut off"
        return self._finish(result, usage, start)

    @staticmethod
    def _finish(result: dict, usage: dict, start: float) -> dict:
        result.update(usage)
        result["cost_usd"] = round(
            usage["input_tokens"] / 1e6 * PRICE_PER_M_INPUT
            + usage["output_tokens"] / 1e6 * PRICE_PER_M_OUTPUT, 6)
        result["latency_s"] = round(time.perf_counter() - start, 2)
        return result


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    out = AskTheData().ask(" ".join(sys.argv[1:]))
    print(out["answer"])
    if out["sql"]:
        print(f"\nSQL: {out['sql']}")
    print(f"\n({out['action']}, {out['latency_s']}s, ${out['cost_usd']:.4f})")
