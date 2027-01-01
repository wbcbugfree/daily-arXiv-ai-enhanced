# Paper heat and topics

The independent **Update Paper Heat** workflow runs at 02:23 and 14:23 UTC.
After deploying the code, use **Run workflow** on the default branch to
populate the first index immediately, or wait for the next scheduled run.
It reads the last 14 calendar days of JSONL files from the `data` branch,
uses the built-in GitHub token and publishes only these files on that branch.

| File | Purpose |
| --- | --- |
| `heat/latest.json` | Topic labels for Papers and available scores and links |
| `heat/trending.json` | Papers with public signals or project links, including their summaries |
| `heat/registry.json` | Cached links, metrics and history for the next run |
| `heat/by-date/YYYY-MM-DD.json` | Heat, history and topics grouped by paper publication date |

Each active date is refreshed until it leaves the rolling window. Papers
loads older date files on demand and shows the last observation date.
Preserve the by-date directory between runs. The updater does not recreate
historical measurements from before tracking began.

Keep the registry between runs. Rising compares the current observation
with the most recent earlier UTC date. Same-day updates replace that day's
observation. The UI marks initial growth estimates with ≈. Rate limits can
leave some measurements missing or cached.

To run locally with Python 3.12, point the command at a directory containing
daily JSONL files and choose a separate output directory.

```sh
python -m heat_tracker.update_heat --data-dir path/to/data --heat-dir path/to/heat
```

The command uses the standard library and contacts public project pages,
GitHub and Hugging Face. Anonymous GitHub requests are capped by
`--max-unauth-gh-rest`. Use `--today YYYY-MM-DD` to select an older input
window. External metrics are still fetched at the time of the run.

The topic catalogue in `topics.json` is shared with Settings and the AI
summary schema. The same summary request assigns one or two topic IDs.
The indexer uses text rules when labels are missing or invalid.
Followed topics are stored in the browser and affect Smart sorting and the
Following filter. Papers and Trending remember their sort modes separately.
See [Agent queries](../SKILL/SKILL.md) for multi-day heat and growth queries.

Adapted from [dw-dengwei/daily-arXiv-ai-enhanced](https://github.com/dw-dengwei/daily-arXiv-ai-enhanced/tree/ee2c9c2f3d393701944c57e1c18b0a3c57e79fac)
with independent publishing, public project link checks, and topic indexing
for papers without repositories.
