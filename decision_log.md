# Decision log

Every product decision, with the reasoning and the trade-off. Newest first. This log becomes the raw material for the case study.

| Date | Decision | Why | Trade-off |
| --- | --- | --- | --- |
| 2026-12-11 | Add benchmarking questions: for each county, how many of the 20 measures are worse and better than the national rate, and which ones. | Benchmarking against a standard reference point is how program leaders actually judge performance. | "Worse" is judged on point estimates. Some gaps are under half a point and may be within the margin of error, so answers should flag them. |
| 2026-12-11 | Narrow the project to the four counties that make up Kansas City, Missouri: Jackson, Clay, Platte, and Cass. | A focused, local scope I know well, with a realistic user: someone working on health in Kansas City. | Only four counties, so questions are about comparisons among them and against the national rate. City, neighborhood, and ZIP code questions must be declined. |
| 2026-12-11 | Record whether higher is better for each measure. | "Worse than national" is wrong for annual checkup unless the direction is defined. | One more column to maintain in the dictionary. |
| 2026-12-11 | Use age-adjusted rates for comparisons and rankings, and crude rates for the share of adults in one place. | This is standard public health practice. Anchoring to it settles disagreements about which number is "right." | The app has to explain two kinds of rates. Every answer names which one it used. |
| 2026-12-11 | Decline questions the data doesn't cover, rather than returning blank or zero. | A zero or a guess would be a confident wrong answer. | More declines, which may feel less helpful, but every number shown is real. |
| 2026-12-11 | Start with 20 of the 40 measures, each defined in a metric dictionary using CDC's wording. | A smaller set is easier to get right and to evaluate. No measure gets into the app without a written definition. | Some questions can't be answered in v1. |
| 2026-12-11 | Write the 50-question test set and targets before building any AI code. | Setting the bar first keeps the evaluation honest. | Up-front work before there's anything to demo. |
| 2026-12-11 | Use CDC PLACES county data (2025 release). | Public, no patient data, credible source, and it covers mental and behavioral health. | County estimates are modeled from survey data, not direct counts. |
