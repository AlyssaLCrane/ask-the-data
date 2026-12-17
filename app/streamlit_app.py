"""Ask the Data: the live demo (Streamlit).

Run locally:
    streamlit run app/streamlit_app.py

On Streamlit Community Cloud, set ANTHROPIC_API_KEY under the app's Settings > Secrets.
The database is built on first start from data/places_kc_extract.csv (public CDC data).
"""

import datetime as dt
import importlib.util
import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

DB_PATH = ROOT / "data" / "places.duckdb"
EXTRACT_PATH = ROOT / "data" / "places_kc_extract.csv"

MAX_QUESTION_CHARS = 300
MAX_PER_SESSION = 15   # questions one visitor can ask per session
MAX_PER_DAY = 300      # questions across all visitors per day (about $4 at current cost)

EXAMPLES = [
    "Which county has the highest rate of food insecurity?",
    "Where is Jackson County worse than the national rate?",
    "What's the obesity rate in the Northland?",
    "How does Platte County compare to the U.S. on mental distress?",
    "Which county is the unhealthiest?",
    "Why is depression higher in Jackson County?",
]

st.set_page_config(page_title="Ask the Data: Kansas City health", page_icon="📊", layout="centered")


# ---------------------------------------------------------------- setup

def load_api_key():
    try:
        if "ANTHROPIC_API_KEY" in st.secrets:
            os.environ["ANTHROPIC_API_KEY"] = st.secrets["ANTHROPIC_API_KEY"]
    except Exception:  # no secrets file when running locally; ask_v2 reads .env instead
        pass


def build_database():
    """Build the database from the committed CDC extract if it's missing or unreadable."""
    import duckdb
    try:
        if DB_PATH.exists():
            duckdb.connect(str(DB_PATH), read_only=True).close()
            return
    except Exception:
        DB_PATH.unlink(missing_ok=True)
    spec = importlib.util.spec_from_file_location("build_db", ROOT / "data" / "build_db.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.build(str(EXTRACT_PATH))


@st.cache_resource
def get_app():
    load_api_key()
    build_database()
    from ask_v2 import AskTheDataV2
    return AskTheDataV2()


@st.cache_resource
def daily_counter():
    return {"date": dt.date.today(), "count": 0}


def under_daily_limit():
    counter = daily_counter()
    if counter["date"] != dt.date.today():
        counter.update(date=dt.date.today(), count=0)
    return counter["count"] < MAX_PER_DAY


def count_question():
    daily_counter()["count"] += 1
    st.session_state.asked += 1


# ---------------------------------------------------------------- page

st.title("Ask the Data")
st.markdown(
    "Ask a question in plain English about adult health in the four counties that make up "
    "**Kansas City, Missouri**: Jackson, Clay, Platte, and Cass. Every answer shows the query "
    "behind it, and the assistant tells you when the data can't answer."
)

st.session_state.setdefault("asked", 0)
st.session_state.setdefault("question", "")
st.session_state.setdefault("history", [])

st.caption("Try one:")
clicked = None
cols = st.columns(2)
for i, example in enumerate(EXAMPLES):
    if cols[i % 2].button(example, key=f"ex{i}", use_container_width=True):
        clicked = example
        st.session_state.question = example

with st.form("ask", clear_on_submit=False):
    question = st.text_input("Your question", key="question", max_chars=MAX_QUESTION_CHARS,
                             placeholder="e.g., Which county has the lowest uninsured rate?")
    submitted = st.form_submit_button("Ask", type="primary")

to_ask = clicked or (question.strip() if submitted else "")
if to_ask:
    if st.session_state.asked >= MAX_PER_SESSION:
        st.warning(f"This demo allows {MAX_PER_SESSION} questions per visit. Thanks for trying it!")
    elif not under_daily_limit():
        st.warning("The demo has reached its daily question limit. Please try again tomorrow.")
    else:
        with st.spinner("Looking it up..."):
            try:
                result = get_app().ask(to_ask)
            except Exception:
                result = None
        if result is None:
            st.error("Something went wrong reaching the model. Please try again in a moment.")
        else:
            count_question()
            st.session_state.history.insert(0, result)

for n, result in enumerate(st.session_state.history[:5]):
    with st.container(border=True):
        st.markdown(f"**{result['question']}**")
        label = {"answer": None, "clarify": "Needs a bit more detail",
                 "decline": "Outside what this data can answer"}.get(result["action"])
        if label:
            st.caption(label)
        st.write(result["answer"])

        if result["action"] == "answer" and result["rows"]:
            with st.expander("Show the data and the query"):
                st.dataframe(pd.DataFrame(result["rows"], columns=result["columns"]),
                             hide_index=True, use_container_width=True)
                st.code(result["sql"], language="sql")
                check = result.get("number_check") or "not run"
                st.caption(f"Number check: {check} · {result['latency_s']}s · "
                           f"about ${result['cost_usd']:.3f} for this answer")
    if n == 0 and len(st.session_state.history) > 1:
        st.caption("Earlier questions")

st.divider()
st.caption(
    "Data: [CDC PLACES, County Data, 2025 release](https://data.cdc.gov/500-Cities-Places/"
    "PLACES-Local-Data-for-Better-Health-County-Data-20/swc5-untb/about_data), modeled estimates "
    "for adults, mostly 2023. County-level only, not for individuals, and not medical advice. "
    "Built by [Alyssa Crane](https://alyssalcrane.github.io) · "
    "[How it was built and tested](https://github.com/AlyssaLCrane/ask-the-data)"
)
