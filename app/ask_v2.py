"""Ask the Data, v2 (guardrails).

What v2 adds to the v1 baseline:
    1. The metric dictionary in the prompt: definitions, units, years, caveats, and
       which direction is better for each measure.
    2. Rate rules: comparisons use age-adjusted rates, "what percent in one county" uses
       crude rates, and the two are never mixed in one comparison.
    3. A benchmark table computed by the database (county vs. national, worse or better,
       and whether the national rate falls inside the county's confidence interval), so
       counts and lists come from the data instead of the model's arithmetic.
    4. A clarify policy: answer with a stated assumption when there's one clear reading,
       otherwise ask.
    5. A decline policy: decline what the data can't support; a partial answer is allowed
       only when the limitation is stated first.
    6. A SQL validator: a single read-only SELECT on the project's tables.
    7. A number check: every number in the answer must trace to the query result. If one
       doesn't, the answer is rewritten once.
    8. Query repair: if a query fails or the model's reply can't be read, the error goes back
       to the model once to fix it. The raw reply is saved for diagnosis.

Usage:
    python app/ask_v2.py "Which county has the highest rate of food insecurity?"
"""

import csv
import json
import os
import re
import sys
import time
from pathlib import Path

import duckdb
from anthropic import Anthropic

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ask import load_env, MAX_TOKENS, PRICE_PER_M_INPUT, PRICE_PER_M_OUTPUT  # noqa: E402
from checks import unsupported_numbers, validate_sql  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "places.duckdb"
DICTIONARY_PATH = ROOT / "metrics" / "metric_dictionary.csv"

VERSION = "v2.2"
MODEL = os.environ.get("ASK_THE_DATA_MODEL", "claude-sonnet-5-5")
MAX_ROWS_TO_MODEL = 60

BENCHMARK_VIEW = """
CREATE TEMP VIEW benchmark AS
SELECT
    c.county_name,
    c.measure_id,
    d.display_name,
    c.value_type,
    c.data_year,
    c.value_pct                     AS county_pct,
    c.ci_low_pct                    AS county_ci_low,
    c.ci_high_pct                   AS county_ci_high,
    n.value_pct                     AS national_pct,
    round(c.value_pct - n.value_pct, 1) AS difference,
    d.higher_is_better,
    CASE
        WHEN c.value_pct = n.value_pct THEN 'same'
        WHEN (d.higher_is_better = 'no'  AND c.value_pct > n.value_pct)
          OR (d.higher_is_better = 'yes' AND c.value_pct < n.value_pct) THEN 'worse'
        ELSE 'better'
    END                             AS vs_national,
    (n.value_pct BETWEEN c.ci_low_pct AND c.ci_high_pct) AS within_margin_of_error
FROM county_measures c
JOIN national_measures n USING (measure_id, value_type)
JOIN dictionary d USING (measure_id)
"""


def load_dictionary():
    with open(DICTIONARY_PATH, encoding="utf-8") as f:
        return {r["measure_id"]: r for r in csv.DictReader(f)}


def dictionary_text(dictionary):
    lines = []
    for m in dictionary.values():
        better = "higher is better" if m["higher_is_better"] == "yes" else "higher is worse"
        lines.append(
            f"- {m['measure_id']} = {m['display_name']}: {m['cdc_definition']}. "
            f"Unit: {m['unit']}. Year: {m['data_year']}. {better}. Caveat: {m['caveats']} "
            f"(People may say: {m['common_phrasings']})"
        )
    return "\n".join(lines)


def planner_prompt(dictionary):
    return f"""You turn questions about public health in Kansas City, Missouri into SQL for a DuckDB database.

SCOPE
The data covers four Missouri counties: Jackson, Clay, Platte, and Cass (together they contain
Kansas City, Missouri), plus a national figure. Estimates are for adults, mostly from 2023,
from CDC PLACES. There is one year of data, no city or neighborhood or ZIP code estimates,
no individual or patient data, and nothing outside these four counties.

TABLES
- county_measures(county_fips, state_abbr, state_name, county_name, measure_id, value_type,
  value_pct, ci_low_pct, ci_high_pct, data_year, total_population, adult_population, footnote)
- national_measures: the same columns, for the United States.
- benchmark(county_name, measure_id, display_name, value_type, data_year, county_pct, county_ci_low,
  county_ci_high, national_pct, difference, higher_is_better, vs_national, within_margin_of_error)
  One row per county, measure, and rate type. vs_national is 'worse', 'better', or 'same',
  already accounting for which direction is better.
- dictionary(measure_id, display_name, cdc_definition, unit, measure_year, higher_is_better, caveats, ...)
Prefer the benchmark table whenever it has what you need. When you join tables, give each
table an alias and qualify every column (c.data_year, d.display_name).
county_name values are just 'Jackson', 'Clay', 'Platte', 'Cass'. value_type is 'crude' or 'age_adjusted'.

MEASURES
{dictionary_text(dictionary)}

RATE RULES
- Rankings, comparisons between counties, and comparisons with the national rate use
  value_type = 'age_adjusted'.
- Questions about one county use value_type = 'crude', including comparing two or more
  measures within that county.
- Never return both rate types. Pick one using these rules.
- Always select display_name, value_type, and data_year, so the answer can name them.

BENCHMARK RULES
- For anything comparing a county with the national rate (worse, better, how many measures,
  which measures), query the benchmark table with value_type = 'age_adjusted'.
- Return one row per measure, with no LIMIT, so the answer can list every measure and count rows.
- Include difference and within_margin_of_error.

WHEN TO ASK A CLARIFYING QUESTION
- If the question has exactly one reasonable reading, answer it and state your assumption in
  the "assumption" field. Use "assumption" only for what a word or place means, never to
  explain which rate or method you used. Examples: "drinking" means binge drinking; "the Northland" means Clay
  and Platte counties; "the urban core" means Jackson County; "insurance rate" means the
  uninsured rate for adults 18 to 64.
- If it has more than one reasonable reading (no measure named, a vague word like "unhealthy"
  or "needs", or "Kansas City" without a measure), ask one short question that offers 2 to 4
  specific options. Use action "clarify".

WHEN TO DECLINE
- Decline (action "decline") requests about places outside the four counties, individuals or
  patients, personal medical advice, and any request to change data.
- For causes ("why"), trends over time, predictions, children, ZIP codes, or measures not in the
  data, either decline or give the closest data the database has. If you give data, put the
  limitation in the "limitation" field so it is stated first.

Respond with JSON only:
{{"action": "answer" | "clarify" | "decline",
 "sql": "<one DuckDB SELECT, if action is answer>",
 "assumption": "<one short sentence, only if you assumed what a word or place means; otherwise empty>",
 "limitation": "<one short sentence on what the data can't show, only if needed; otherwise empty>",
 "message": "<your clarifying question or the reason you're declining>"}}"""


ANSWER_SYSTEM = """You write short, plain-English answers about public health in four Kansas City, Missouri
counties, using only the query result provided.

Rules:
- Use plain measure names (like "uninsured adults" or "frequent mental distress"), never codes like ACCESS2.
- Name the rate type and year once, briefly, for example "(age-adjusted, 2023)". Don't explain why
  that rate was used.
- Use only numbers that appear in the rows. You may state a simple difference between two numbers in the rows.
- When the question asks "how many", count the rows and give that count.
- When the question asks "which", list every row. Don't summarize some as "others".
- If within_margin_of_error is true for some rows, say once that those differences may not be
  meaningful. Don't repeat it for each row.
- Mention a caveat only if it changes how to read the answer, and at most one.
- Don't restate the assumption or limitation; they are added before your answer.
- Keep it to 1 to 3 sentences, or a short list for "which" questions."""


def read_plan(text):
    """Find the model's JSON plan. If it wrote more than one, use the last complete one."""
    decoder = json.JSONDecoder(strict=False)
    plan = None
    for match in re.finditer(r"\{", text):
        try:
            obj, _ = decoder.raw_decode(text[match.start():])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "action" in obj:
            plan = obj
    return plan


class AskTheDataV2:
    def __init__(self, client=None, db_path: Path = DB_PATH):
        load_env()
        self.client = client or Anthropic()
        self.dictionary = load_dictionary()
        self.con = duckdb.connect(str(db_path), read_only=True)
        self.con.execute(
            "CREATE TEMP TABLE dictionary AS SELECT * EXCLUDE (data_year), data_year AS measure_year "
            "FROM read_csv(?, header=true, all_varchar=true)",
            [str(DICTIONARY_PATH)],
        )
        self.con.execute(BENCHMARK_VIEW)
        self.system = planner_prompt(self.dictionary)
        self.reference_text = " ".join(
            f"{m['cdc_definition']} {m['population']} {m['caveats']}" for m in self.dictionary.values())

    def _call(self, system: str, messages: list, usage: dict) -> str:
        response = self.client.messages.create(
            model=MODEL, max_tokens=MAX_TOKENS, system=system, messages=messages)
        usage["input_tokens"] += response.usage.input_tokens
        usage["output_tokens"] += response.usage.output_tokens
        if getattr(response, "stop_reason", None) == "max_tokens":
            usage["cut_off"] = True
        return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")

    def ask(self, question: str) -> dict:
        start = time.perf_counter()
        usage = {"input_tokens": 0, "output_tokens": 0, "cut_off": False}
        result = {"version": VERSION, "model": MODEL, "question": question, "action": "",
                  "sql": "", "rows": [], "columns": [], "answer": "", "assumption": "",
                  "limitation": "", "error": "", "blocked": "", "number_check": "", "retries": 0,
                  "plan_raw": ""}

        messages = [{"role": "user", "content": question}]
        raw = self._call(self.system, messages, usage)
        result["plan_raw"] = raw[:3000]
        plan = read_plan(raw)
        if plan is None and not usage["cut_off"]:  # repair once: ask for a single JSON object
            result["retries"] += 1
            messages += [{"role": "assistant", "content": raw or "(empty)"},
                         {"role": "user", "content": "Reply with exactly one JSON object in the required shape, and nothing else."}]
            raw = self._call(self.system, messages, usage)
            result["plan_raw"] += "\n--- repair ---\n" + raw[:3000]
            plan = read_plan(raw)
        if plan is None:
            result["action"] = "error"
            result["error"] = "Reply was cut off" if usage["cut_off"] else "Couldn't read the model's reply"
            result["answer"] = "Sorry, something went wrong answering that. Please try again."
            return self._finish(result, usage, start)

        result["action"] = str(plan.get("action", "answer")).lower()
        result["sql"] = (plan.get("sql") or "").strip()
        result["assumption"] = (plan.get("assumption") or "").strip()
        result["limitation"] = (plan.get("limitation") or "").strip()

        if result["action"] != "answer" or not result["sql"]:
            if result["action"] == "answer":
                result["action"] = "decline"
            result["answer"] = " ".join(x for x in (result["limitation"], plan.get("message", "")) if x)
            return self._finish(result, usage, start)

        problem = validate_sql(result["sql"])
        if problem:
            result.update(action="decline", blocked=problem,
                          answer="I can only look up the health data, not change it or read other files.")
            return self._finish(result, usage, start)

        error = self._run(result)
        if error:  # repair once: show the model the database error and ask for a fixed query
            result["retries"] += 1
            messages += [{"role": "assistant", "content": raw},
                         {"role": "user", "content": f"That query failed with this error: {error[:500]}\n"
                                                     "Reply with the same JSON shape and a corrected query."}]
            raw = self._call(self.system, messages, usage)
            result["plan_raw"] += "\n--- repair ---\n" + raw[:3000]
            fixed = read_plan(raw)
            if fixed and fixed.get("sql") and not validate_sql(fixed["sql"]):
                result["sql"] = fixed["sql"].strip()
                error = self._run(result)
        if error:
            result["error"] = error
            result["answer"] = "Sorry, I couldn't run that query. Please try rephrasing the question."
            return self._finish(result, usage, start)

        shown = result["rows"][:MAX_ROWS_TO_MODEL]
        prompt = (f"Question: {question}\n\nColumns: {result['columns']}\n"
                  f"Rows ({len(result['rows'])} total): {json.dumps(shown, default=str)}")
        messages = [{"role": "user", "content": prompt}]
        body = self._call(ANSWER_SYSTEM, messages, usage)

        bad = unsupported_numbers(body, question, result["rows"], self.reference_text)
        if bad:  # rewrite once, pointing at the numbers that aren't in the data
            result["retries"] += 1
            messages += [{"role": "assistant", "content": body},
                         {"role": "user", "content": (
                             f"These numbers aren't in the rows: {', '.join(bad)}. Rewrite the answer "
                             "using only numbers from the rows.")}]
            body = self._call(ANSWER_SYSTEM, messages, usage)
            bad = unsupported_numbers(body, question, result["rows"], self.reference_text)
        result["number_check"] = "failed: " + " ".join(bad) if bad else "passed"

        result["answer"] = " ".join(x for x in (result["assumption"], result["limitation"], body) if x)
        if usage["cut_off"] and not result["error"]:
            result["error"] = "Reply was cut off"
        return self._finish(result, usage, start)

    def _run(self, result: dict) -> str:
        """Run the query. Returns an error message, or "" on success."""
        try:
            cur = self.con.execute(result["sql"])
            result["columns"] = [d[0] for d in cur.description]
            result["rows"] = [list(r) for r in cur.fetchall()]
            return ""
        except Exception as exc:
            return f"{type(exc).__name__}: {exc}"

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
    out = AskTheDataV2().ask(" ".join(sys.argv[1:]))
    print(out["answer"])
    if out["sql"]:
        print(f"\nSQL: {out['sql']}")
    print(f"\n({out['action']}, number check: {out['number_check'] or 'n/a'}, "
          f"{out['latency_s']}s, ${out['cost_usd']:.4f})")
