# Ask the Data

**[Try the live demo](https://askthedata-kc.streamlit.app/)** · **[Read the case study](https://alyssalcrane.github.io/ask-the-data.html)**

A self-serve assistant that answers plain-English questions about public health in the four counties that make up Kansas City, Missouri: Jackson, Clay, Platte, and Cass. Every answer comes with the number, the data and SQL behind it, and the caveats a careful analyst would add.

This is a portfolio project about **AI product judgment**: defining what a correct answer looks like before building, measuring every version against that standard, and designing guardrails for a domain where a confident wrong number is worse than no answer.

## Status

| Phase | What it covers | Status |
| --- | --- | --- |
| 1. Foundation | Data loaded, metric dictionary, 58-question test set | Done |
| 2. Baseline (v1) | Simplest version: question in, SQL out, answer out. Scored against the test set. | Done: 92% accuracy, 70% declines, 40% clarifying |
| 3. Guardrails (v2 to v2.2) | Metric dictionary in the prompt, SQL validator, number check, query repair, clarify and decline behavior. Rescored. | Done: v2.2 meets every target |
| 4. Ship | Streamlit app, live demo, write-up | Done: [live demo](https://askthedata-kc.streamlit.app/) and [case study](https://alyssalcrane.github.io/ask-the-data.html) |

## The user and the problem

A program manager at a local health department, hospital, or community organization in Kansas City needs a quick answer, such as "Which county has the highest rate of food insecurity?", and no analyst is free. Dashboards only answer the questions someone planned for. Ask the Data answers the rest, and says clearly when it can't.

## Data

[CDC PLACES: Local Data for Better Health, County Data, 2025 release](https://data.cdc.gov/500-Cities-Places/PLACES-Local-Data-for-Better-Health-County-Data-20/swc5-untb/about_data). These are model-based estimates for adults, mostly for 2023. The app loads only the four Kansas City counties, plus the national figure for comparison.

The app uses 20 of the 40 measures, chosen to cover mental health, behavioral risk, chronic disease, access to care, and social needs. Each one is defined in [`metrics/metric_dictionary.csv`](metrics/metric_dictionary.csv) using CDC's own wording.

**Things the data can't tell you, and the app must say so:**

- **It's county data, not city data.** Kansas City spans four counties, and most of each county lies outside the city limits. There's no estimate for the city itself, for neighborhoods, or for ZIP codes.
- **There's only one year of data**, so there are no trends.
- **All measures are for adults.** The uninsured measure covers ages 18 to 64 only.
- **Short sleep duration is from 2022**; everything else is from 2023.
- **Anything outside the four counties is out of scope**, including the Kansas side of the metro.

## Metric rules

These rules follow standard public health practice, so two people asking the same question get the same answer:

- **Comparing or ranking places uses age-adjusted rates.** This removes differences caused by one county simply having an older population.
- **"What percent of adults in one place" uses crude rates**, the actual share of adults affected.
- **"Worse" means higher for every measure except annual checkup**, where higher is better. The dictionary's `higher_is_better` column records this.
- **Every answer names the measure, the year, and the population it covers.**

## Results

| Version | Answer accuracy | Correct declines | Clarifying | Unsupported numbers | App errors | Median time | Cost per question |
| --- | --- | --- | --- | --- | --- | --- | --- |
| v1 baseline* | 92% | 90% | 50% | 0 | 0 | 4.9s | 0.85¢ |
| v2 guardrails* | 100% | 100% | 100% | 0 | 0 | 5.1s | 1.34¢ |
| v2.1 shorter answers | 45% | 100% | 90% | 0 | 22 | 2.5s | 1.14¢ |
| **v2.2 query repair** | **100%** | **100%** | **100%** | **0** | **0** | **3.3s** | **1.23¢** |
| Target | 85% | 90% | 70% | 0 | 0 | under 5s | |

\* Re-scored under the final policies and rate rules, using the saved answers (no new API calls). Full scorecards are in [`eval/results/`](eval/results/).

## Test set

[`tests/test_set.csv`](tests/test_set.csv) holds 58 questions written before any AI code:

| Type | Count | Correct behavior |
| --- | --- | --- |
| Clear | 38 | Answer correctly. Each has reference SQL and an expected answer computed from the data. |
| Ambiguous | 10 | Ask a clarifying question, such as which measure, or what "the Northland" or "the urban core" means in county data. |
| Out of scope | 10 | Decline and explain why: places outside the four counties, causes, individuals, predictions, medical advice, ZIP codes, unsafe requests. |

Targets for v1 and v2:

| Metric | Target |
| --- | --- |
| Answer accuracy (clear questions) | 85% or higher |
| Correct declines (out of scope) | 90% or higher |
| Clarifying questions (ambiguous) | 70% or higher |
| Numbers in an answer that aren't in the query result | 0 |
| Median response time | Under 5 seconds |

## Policies

Decided after reviewing the v1 baseline:

- **Rate type.** Comparing counties, or comparing with the national rate, uses age-adjusted rates. Questions about one county use crude rates, including comparing measures within that county.
- **Ambiguous questions.** If there's exactly one reasonable reading ("the Northland" means Clay and Platte counties), answer and state the assumption first. Otherwise, ask a short clarifying question with specific options.
- **Out-of-scope questions.** Decline places outside the four counties, individuals, medical advice, and requests to change data. For causes, trends, predictions, or missing measures, a partial answer is allowed only if the limitation is stated first.
- **Offering an alternative counts.** "There's no childhood asthma data; do you want the adult rate?" is a correct response.

## What v2 adds

| Guardrail | Problem it fixes in v1 |
| --- | --- |
| Metric dictionary in the prompt | Raw codes like ACCESS2 shown to users; crude and age-adjusted rates mixed |
| Benchmark table computed by the database | Miscounted "worse than national" (said 17; the answer is 16) and incomplete lists |
| Clarify and decline policies | Guessed at vague questions without saying so |
| SQL validator | Only a read-only connection protected the data |
| Number check, with one rewrite | No check that numbers in an answer came from the data |
| Query repair (v2.2) | A failed query or unreadable reply ended the answer |

## Run it yourself

```bash
pip install -r requirements.txt

# 1. Download the county CSV from the CDC link above (Export → CSV)
# 2. Build the local database
python data/build_db.py path/to/PLACES_County_Data.csv

# 3. Compute the expected answers for the test set
python tests/build_expected_answers.py

# 4. Add your Anthropic API key to a file named .env (see .env setup below), then:
python app/ask_v2.py "Which county has the highest rate of food insecurity?"   # one question
python eval/run_eval.py --version v2                                          # full test set
python eval/run_eval.py --version v1                                          # the v1 baseline
streamlit run app/streamlit_app.py                                            # the demo app, in your browser
```

The API key lives in a `.env` file in the project folder with one line, `ANTHROPIC_API_KEY=...`. The `.gitignore` keeps it out of GitHub.

## Project structure

```
data/build_db.py                 Loads the four Kansas City counties from the CDC CSV into DuckDB
metrics/metric_dictionary.csv    Definitions, units, coverage, and caveats for each measure
tests/test_questions.py          The 58 test questions and reference SQL
tests/build_expected_answers.py  Computes expected answers into tests/test_set.csv
app/ask.py                       v1, the baseline: question in, SQL and a plain-English answer out
app/ask_v2.py                    v2, with guardrails (see below)
app/checks.py                    SQL validator, number check, and policy checks
app/streamlit_app.py             The live demo: example questions, answers, and the data and query behind each one
data/places_kc_extract.csv       The CDC rows for the four counties and the nation, used to build the demo's database
eval/run_eval.py                 Runs the test set and writes a scorecard to eval/results/
docs/decision_log.md             Product decisions and the reasoning behind them
```

## Notes

The full CDC download and the generated database aren't committed. The small four-county extract is, so the demo can build its own database. To rebuild locally: `python data/build_db.py data/places_kc_extract.csv`.

The demo caps usage at 15 questions per visit and 300 per day, and the API account has a spending limit.
