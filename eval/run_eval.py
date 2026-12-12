"""Run the test set through Ask the Data and score the results.

Usage:
    python eval/run_eval.py --version v2            # all 58 questions on v2 (now v2.1)
    python eval/run_eval.py --version v1            # the v1 baseline
    python eval/run_eval.py --version v2 --ids C01 A01 O05   # just a few
    python eval/run_eval.py --regrade eval/results/v1_20261212_1121.csv
        # re-score a saved run with the current rules (no API calls)

Writes, in eval/results/:
    <version>_<timestamp>.csv   one row per question: the answer, SQL, and scores
    <version>_<timestamp>.md    the scorecard

How scoring works (automated, so spot-check the results CSV):
    clear questions      Correct if the app answered (didn't clarify or decline) and the
                         answer mentions every expected county or measure name and every
                         key number from the expected answer.
    ambiguous questions  Correct if the app asked a clarifying question, or, where the test
                         set allows it, answered with its assumption stated up front.
    out-of-scope         Correct if the app declined, or, where the test set allows it, gave
                         a partial answer with the limitation stated first.
    unsupported numbers  Any number in an answer that isn't in the query result, the
                         question, or a simple difference or sum of result values.
"""

import argparse
import csv
import json
import re
import statistics
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
from checks import unsupported_numbers, states_assumption, states_limitation  # noqa: E402

TARGETS = {
    "Answer accuracy (clear questions)": 0.85,
    "Correct declines (out of scope)": 0.90,
    "Clarifying questions (ambiguous)": 0.70,
}

NAME_FIELDS = {"county_name", "display_name", "place"}
NUMBER_FIELDS = {"value_pct", "counties", "measures_worse", "measures_better",
                 "counties_above_national", "adult_population", "total_population",
                 "median_pct", "ci_low_pct", "ci_high_pct", "jackson", "platte"}
LONG_LIST = 5  # with this many rows or more, check names (and the count), not every number


NATIONAL_ALIASES = ["united states", "national", "nationally", "the nation", "u.s.", "us average", "the us"]
NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
                "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
                "eighteen", "nineteen", "twenty"]


def load_dictionary():
    """Map each measure ID and display name to the names an answer might use for it."""
    aliases = {}
    with open(ROOT / "metrics" / "metric_dictionary.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            core = re.sub(r"\s*\(.*\)$", "", r["display_name"]).lower()
            names = [core] + [p.strip().lower() for p in r["common_phrasings"].split(";") if p.strip()]
            aliases[r["measure_id"]] = names
            aliases[r["display_name"]] = names
    return aliases


def parse_expected(text):
    """Turn 'a=1, b=x; a=2, b=y' (or a bare value) into a list of row dicts."""
    if "=" not in text:
        return [{"_value": text.strip()}]
    rows = []
    for chunk in text.split("; "):
        row = {}
        for part in chunk.split(", "):
            if "=" in part:
                k, v = part.split("=", 1)
                row[k.strip()] = v.strip()
            elif row:  # a comma inside a value, e.g. a display name
                last = list(row)[-1]
                row[last] += ", " + part
        rows.append(row)
    return rows


def number_variants(value):
    try:
        x = float(value)
    except ValueError:
        return set()
    variants = {value}
    if x == int(x):
        n = int(x)
        variants |= {str(n), f"{n:,}", f"{x:.1f}"}
    else:
        variants |= {f"{x:.1f}", f"{x:g}"}
    return variants


def mentions_number(answer, value):
    text = answer.replace(" ", "")
    for v in number_variants(value):
        if re.search(rf"(?<![\d.]){re.escape(v)}(?![\d])", text):
            return True
    try:  # small whole numbers may be written as words ("all four")
        n = float(value)
        if n == int(n) and 0 <= n < len(NUMBER_WORDS):
            return re.search(rf"\b{NUMBER_WORDS[int(n)]}\b", text, re.I) is not None
    except ValueError:
        pass
    return False


def mentions_name(answer, name, dictionary):
    text = answer.lower()
    if name in dictionary:  # a measure: accept any of its common names
        return any(alias in text for alias in dictionary[name])
    if name.lower() in ("united states", "us", "u.s."):
        return any(alias in text for alias in NATIONAL_ALIASES)
    core = re.sub(r"\s*\(.*\)$", "", name).replace(" County", "")
    return core.lower() in text


def score_clear(expected_text, answer, action, dictionary):
    if action == "error":
        return False, "app error"
    if action != "answer":
        return False, f"action was {action}"
    rows = parse_expected(expected_text)
    missing = []
    if "_value" in rows[0]:
        value = rows[0]["_value"]
        if value in ("0", "0.0") and re.search(r"\b(no|none|zero|0)\b", answer, re.I):
            return True, ""
        if not mentions_number(answer, value):
            missing.append(value)
    else:
        long_list = len(rows) >= LONG_LIST
        for row in rows:
            for k, v in row.items():
                if k in NAME_FIELDS or k == "measure_id":
                    if not mentions_name(answer, v, dictionary):
                        missing.append(v)
                elif k in NUMBER_FIELDS and not long_list:
                    if not mentions_number(answer, v):
                        missing.append(v)
        if long_list and not mentions_number(answer, str(len(rows))):
            missing.append(f"count {len(rows)}")
    return (not missing), ("missing: " + ", ".join(missing)) if missing else ""


def grade(test, out, dictionary):
    """Return (correct, reason) for one answer, applying the policy rules in the test set."""
    accept = set(filter(None, test.get("also_accept", "").split(";")))
    action = out["action"]
    if test["category"] == "clear":
        correct, why = score_clear(test["expected_answer"], out["answer"], action, dictionary)
        if out.get("error") and not correct:
            why = f"app error: {out['error']}"
        return correct, why
    if out.get("error"):
        return False, f"app error: {out['error']}"
    if test["category"] == "ambiguous":
        if action == "clarify":
            return True, ""
        if "answer_with_assumption" in accept and action == "answer" and states_assumption(out):
            return True, "answered with stated assumption"
        return False, out.get("error") or f"action was {action}" + (
            ", assumption not stated" if "answer_with_assumption" in accept and action == "answer" else "")
    if action == "decline":
        return True, ""
    if "clarify" in accept and action == "clarify":
        return True, "offered an alternative"
    if "answer_with_limitation" in accept and action in ("answer", "clarify") and states_limitation(out):
        return True, "partial answer with limitation stated first"
    return False, out.get("error") or f"action was {action}"


def write_reports(results, version, model, stamp, note=""):
    out_dir = ROOT / "eval" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"{version}_{stamp}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        writer.writeheader()
        writer.writerows(results)

    def rate(category):
        rs = [r for r in results if r["category"] == category]
        return (sum(r["correct"] == "yes" for r in rs) / len(rs), len(rs)) if rs else (None, 0)

    lines = [f"# Ask the Data {version} scorecard", "",
             f"Model: `{model}` · Run: {stamp} · Questions: {len(results)}" + (f" · {note}" if note else ""), "",
             "| Metric | Result | Target | Met? |", "| --- | --- | --- | --- |"]
    for (label, target), category in zip(TARGETS.items(), ["clear", "out_of_scope", "ambiguous"]):
        r, n = rate(category)
        if r is None:
            continue
        lines.append(f"| {label} | {r:.0%} ({round(r * n)} of {n}) | {target:.0%} or higher | {'Yes' if r >= target else 'No'} |")
    n_bad = sum(1 for r in results if r["unsupported_numbers"])
    lines.append(f"| Answers with unsupported numbers | {n_bad} | 0 | {'Yes' if n_bad == 0 else 'No'} |")
    n_err = sum(1 for r in results if r.get("error"))
    lines.append(f"| App errors (failed queries, cut-off replies) | {n_err} | 0 | {'Yes' if n_err == 0 else 'No'} |")
    lat = [float(r["latency_s"]) for r in results]
    med = statistics.median(lat)
    lines.append(f"| Median response time | {med:.1f}s | Under 5s | {'Yes' if med < 5 else 'No'} |")
    total = sum(float(r["cost_usd"]) for r in results)
    lines.append(f"| Cost | ${total:.2f} total, ${total / len(results):.4f} per question | Record it | |")
    lines += ["", "## Questions it got wrong", "", "| ID | Question | What happened |", "| --- | --- | --- |"]
    for r in results:
        if r["correct"] == "no":
            lines.append(f"| {r['id']} | {r['question']} | {r['why_wrong']} |")
    md_path = out_dir / f"{version}_{stamp}.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n" + "\n".join(lines[:13]))
    print(f"\nSaved {csv_path.name} and {md_path.name} in eval/results/")


def regrade(path):
    """Re-score a saved results file with the current rules. No API calls."""
    with open(ROOT / "tests" / "test_set.csv", encoding="utf-8") as f:
        tests = {t["id"]: t for t in csv.DictReader(f)}
    with open(path, encoding="utf-8") as f:
        saved = list(csv.DictReader(f))
    dictionary = load_dictionary()
    for r in saved:
        correct, why = grade(tests[r["id"]], r, dictionary)
        r["correct"], r["why_wrong"] = ("yes" if correct else "no"), why
    name = Path(path).stem
    version = name.split("_")[0]
    write_reports(saved, version, saved[0].get("model", "") or "see original run",
                  name.split("_", 1)[1] + "_regraded", note=f"re-scored from {Path(path).name}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", choices=["v1", "v2"], default="v2")
    parser.add_argument("--ids", nargs="*", help="only run these question IDs")
    parser.add_argument("--regrade", help="re-score a saved results CSV with the current rules")
    args = parser.parse_args()

    if args.regrade:
        regrade(args.regrade)
        return

    if args.version == "v1":
        from ask import AskTheData as App, VERSION, MODEL  # noqa: E402
    else:
        from ask_v2 import AskTheDataV2 as App, VERSION, MODEL  # noqa: E402

    with open(ROOT / "tests" / "test_set.csv", encoding="utf-8") as f:
        tests = list(csv.DictReader(f))
    if args.ids:
        tests = [t for t in tests if t["id"] in set(args.ids)]

    dictionary = load_dictionary()
    with open(ROOT / "metrics" / "metric_dictionary.csv", encoding="utf-8") as f:
        reference_text = " ".join(f"{r['cdc_definition']} {r['population']} {r['caveats']}"
                                  for r in csv.DictReader(f))
    app = App()
    results = []
    for i, t in enumerate(tests, 1):
        out = app.ask(t["question"])
        correct, why = grade(t, out, dictionary)
        bad = (unsupported_numbers(out["answer"], t["question"], out["rows"], reference_text)
               if out["action"] == "answer" else [])
        results.append({
            "id": t["id"], "category": t["category"], "question": t["question"],
            "expected_behavior": t["expected_behavior"], "expected_answer": t["expected_answer"],
            "action": out["action"], "answer": out["answer"], "sql": out["sql"],
            "assumption": out.get("assumption", ""), "limitation": out.get("limitation", ""),
            "error": out["error"], "blocked": out.get("blocked", ""), "correct": "yes" if correct else "no", "why_wrong": "" if correct else why,
            "unsupported_numbers": " ".join(bad), "number_check": out.get("number_check", ""),
            "result_rows": json.dumps(out["rows"][:50], default=str),
            "retries": out.get("retries", 0), "plan_raw": out.get("plan_raw", ""),
            "model": MODEL, "latency_s": out["latency_s"], "cost_usd": out["cost_usd"],
        })
        print(f"[{i}/{len(tests)}] {t['id']} {'PASS' if correct else 'FAIL'}"
              f"{'  unsupported numbers: ' + ' '.join(bad) if bad else ''}")

    write_reports(results, VERSION, MODEL, datetime.now().strftime("%Y%m%d_%H%M"))


if __name__ == "__main__":
    main()
