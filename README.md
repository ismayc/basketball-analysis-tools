# basketball-analysis-tools

Shared tooling for the
[basketball-data-science](https://github.com/ismayc/basketball-data-science)
family of studies. Everything here supports or verifies the family as a
whole; anything specific to one analysis lives in that analysis's repo.

## What's here

| File | What |
|---|---|
| `glossary.py` | Single source of truth for the family's terms of art. Maintains a Terms block at the top of every registered README and wraps each point of use in an `<abbr>` hover tooltip. `--sync` rewrites, `--check` gates staleness. |
| `nba_api_compat.py` | Hard-won compatibility shims for the public NBA data stack: the stats.nba.com User-Agent fingerprint fix and the numpy 2.x `np.in1d` shim for nba-on-court. |
| `clone_family.sh` | Check out every family repo as siblings of this one. |
| `run_all_checks.sh` | The family-wide green light: each sibling repo's own checks, then the cross-repo gates (SQL reconciliation, scouting staleness, family brand, glossary staleness, number bindings, cross-study identity tests). |
| `pbp_history.py` | Full-history PlayByPlayV3 events for the play-by-play studies (NBA from 1996-97, WNBA from 1997), from the shufinskiy/nba_data archives. Downloads with sha256 checks, applies the family's score-stamp rules once, and checks every game against LeagueGameLog: final score, and no running score rising more than 3 on one row. Data stays outside every repo, in `../.pbp-archive/`. `build --league nba --years 1996-2025`; `status`. |
| `check_family_brand.py` | Every published page in a sibling repo carries the family favicon and og image. Repos with their own brand on purpose sit in `EXEMPT` with a reason, printed as a `BRAND SKIP` line on every run. |
| `check_figure_fit.py` | Every built study page that embeds figures fits a phone (390px) and a desktop (1280px) screen: no sideways page scroll, no chart wider than its frame, no frame shorter than its chart. Renders each page in headless Google Chrome (about 5 seconds per page per width). |
| `check_hub_cards.py` | Every number on a card of the built hub page has a committed source or a stated reason, in `number_bindings/hub_cards.json`. A wrong value, a number with no entry, and an entry no card uses each fail. Numbers with no committed source are listed on every run. |
| `crosswalk/` | NBA.com and WNBA.com player ids mapped to Basketball-Reference ids and Wikidata items (`player_ids.csv`, one row per league and id), so studies join on ids instead of names. Built from a committed Wikidata snapshot (`wikidata_snapshot.json`; Wikidata's structured data is CC0) and checked against the local stats database: birth date and name agreement per row, conflicts flagged, and hand-checked bad links dropped through `overrides.csv` with a reason. `summary.csv` gives coverage per league. `player_ids.py --fetch` refreshes the snapshot; `--check` gates the table. Runs under the nba-statistician interpreter (duckdb 2.0.1); set `STATS_DB`. |
| `tests/` | Tests that span repos: e.g. draft-study and shot-quality-study claim the identical hand-rolled IRLS in both languages; the identity is held here, on shared random data, in Python and R. |

## Conventions

The family uses **sibling checkouts**: every repo sits next to the others
in one parent directory, and cross-repo references are `../<repo>` paths.
No submodules, no packaging: `clone_family.sh` sets the world up, and any
repo's `run_checks.sh` works standalone.

## Run

```bash
bash clone_family.sh        # siblings appear next to this repo
uv venv ../.venv && uv pip install -r requirements.txt --python ../.venv/bin/python
bash run_all_checks.sh      # every gate in the family
```

The venv is shared by every sibling, so it lives in the parent folder
(`../.venv`), which is where `run_all_checks.sh` looks for it. Set `PY` to
use a different interpreter.
