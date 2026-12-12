# Ask the Data

A self-serve assistant that answers plain-English questions about public health in the four counties that make up Kansas City, Missouri: Jackson, Clay, Platte, and Cass. Every answer comes with the number, the SQL behind it, a chart, and the caveats a careful analyst would add.

This is a portfolio project about **AI product judgment**: defining what a correct answer looks like before building, measuring every version against that standard, and designing guardrails for a domain where a confident wrong number is worse than no answer.

## Status

| Phase | What it covers | Status |
| --- | --- | --- |
| 1. Foundation | Data loaded, metric dictionary, 50-question test set | Done |
| 2. Baseline (v1) | Simplest version: question in, SQL out, answer out. Scored against the test set. | Next |
| 3. Guardrails (v2) | Metric dictionary in the prompt, SQL validator, number check, clarify and decline behavior. Rescored. | Planned |
| 4. Ship | Streamlit app, live demo, write-up | Planned |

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

## Test set

[`tests/test_set.csv`](tests/test_set.csv) holds 50 questions written before any AI code:

| Type | Count | Correct behavior |
| --- | --- | --- |
| Clear | 30 | Answer correctly. Each has reference SQL and an expected answer computed from the data. |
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

## Run it yourself

```bash
pip install -r requirements.txt

# 1. Download the county CSV from the CDC link above (Export → CSV)
# 2. Build the local database
python data/build_db.py path/to/PLACES_County_Data.csv

# 3. Compute the expected answers for the test set
python tests/build_expected_answers.py
```

## Project structure

```
data/build_db.py                 Loads the four Kansas City counties from the CDC CSV into DuckDB
metrics/metric_dictionary.csv    Definitions, units, coverage, and caveats for each measure
tests/test_questions.py          The 50 test questions and reference SQL
tests/build_expected_answers.py  Computes expected answers into tests/test_set.csv
docs/decision_log.md             Product decisions and the reasoning behind them
```

## Notes

The raw CSV and the generated database aren't committed. Rebuild them with the steps above.
