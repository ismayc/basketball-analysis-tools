#!/bin/bash
# Every gate in the family, across all sibling repos: each repo's own
# checks, then the cross-repo layers (SQL reconciliation, scouting
# staleness, glossary staleness, cross-study identity tests).
# Requires sibling checkouts (clone_family.sh). Exits non-zero on the
# first failure.
set -euo pipefail
cd "$(dirname "$0")"
# The shared venv lives in the parent folder that holds the siblings.
export PY=${PY:-$(cd .. && pwd)/.venv/bin/python}
if [ ! -x "$PY" ]; then
  echo "no Python at $PY; create the shared venv (see README) or set PY" >&2
  exit 1
fi

for r in jersey-height-study playbyplay-study tracking-study \
         lineup-valuation-study shot-quality-study draft-study \
         contract-year-study playoff-series-study elam-ending-study \
         basketball-sql-layer nba-season-data; do
  echo "=================== $r"
  (cd "../$r" && ./run_checks.sh)
  echo
done

echo "=================== nba-scouting-onepagers"
$PY ../nba-scouting-onepagers/build_onepager.py --check | tail -1
# Unit tests: no gate ran them, so a missing fixture hid two stale tests.
$PY -m pytest -q ../nba-scouting-onepagers/tests/python | tail -1
echo

echo "=================== basketball-analysis-tools"
echo "=== family brand: every published page has the family favicon + og ==="
# Full output, not tail -1: the exempt repos' SKIP lines must show.
$PY check_family_brand.py
echo
echo "=== figure fit: pages and figures fit phone and desktop widths ==="
# Full output: a FAIL line names the page, width, and figure.
$PY check_figure_fit.py
echo
echo "=== glossary: terms blocks and hover annotations current ==="
$PY glossary.py --check | tail -1
echo
echo "=== numbers: every prose number bound to one committed output cell ==="
$PY verify_numbers.py --check | tail -1
echo
echo "=== hub cards: every number on a built hub card has a committed source ==="
# Full output: the numbers with no committed source must show.
$PY check_hub_cards.py
echo
echo "=== cross-study identity tests (pytest) ==="
$PY -m pytest tests/python -q
echo
echo "=== cross-study identity tests (testthat) ==="
Rscript tests/R/run_tests.R
echo
echo "=== player id crosswalk: table matches the snapshot and database ==="
# The table's local checks depend on a database copy, so the check uses
# STATS_DB or the newest ../.snapshots/stats-*.duckdb, and says SKIP
# (never PASSED) when neither exists.
STAT_PY=$HOME/repos/nba-statistician/.venv/bin/python
CW_DB=${STATS_DB:-$(ls -t ../.snapshots/stats-*.duckdb 2>/dev/null | head -1)}
if [ -n "$CW_DB" ] && [ -x "$STAT_PY" ]; then
  STATS_DB=$CW_DB $STAT_PY -I crosswalk/player_ids.py --check
else
  echo "CROSSWALK SKIP: no STATS_DB, no ../.snapshots/stats-*.duckdb, or no $STAT_PY"
fi

echo
echo "ALL FAMILY CHECKS PASS"
