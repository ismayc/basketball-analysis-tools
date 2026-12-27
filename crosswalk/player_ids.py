"""NBA.com and WNBA.com player ids mapped to Basketball-Reference ids and
Wikidata items, from Wikidata (CC0), checked against the local stats
database.

Why: studies that join NBA.com data to Basketball-Reference pages matched
players by name, which breaks on accents, suffixes, and shared names
(memory lottery-data-quirks). Wikidata carries both ids on one item.

Steps:
  --fetch   query query.wikidata.org once and rewrite
            crosswalk/wikidata_snapshot.json (sorted, so a refetch diffs
            cleanly). Without --fetch the committed snapshot is used, so
            the build is offline and repeatable.
  (build)   write crosswalk/player_ids.csv and crosswalk/summary.csv.
  --check   rebuild in memory and fail unless both CSVs match the files.

The local comparison (birth date and name against the stats database)
needs ~/repos/nba-statistician's duckdb 2.0.1, so this script runs under
that interpreter:
  ~/repos/nba-statistician/.venv/bin/python -I crosswalk/player_ids.py
Set STATS_DB to a database copy (for example a .snapshots/ file). If no
database is found the script stops; it never writes a table without the
checks.

Properties (checked December 26, 2026): P3647 NBA.com player ID, P3588
WNBA.com player ID, P2685 Basketball Reference NBA player ID, P4561
Basketball Reference WNBA player ID, P569 date of birth. Only truthy
(best-rank) statements are read.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
SNAPSHOT = HERE / "wikidata_snapshot.json"
TABLE = HERE / "player_ids.csv"
SUMMARY = HERE / "summary.csv"
OVERRIDES = HERE / "overrides.csv"
ENDPOINT = "https://query.wikidata.org/sparql"
DEFAULT_DB = Path.home() / "repos" / "nba-statistician" / "data" / "stats.duckdb"

LEAGUES = {"nba": ("P3647", "P2685"), "wnba": ("P3588", "P4561")}
# Many items keep their name only under the "mul" (all languages) label
# and have no "en" label (220 blank names before December 26, 2026), so
# both are fetched and pick_label() prefers "en".
QUERY = """SELECT ?item ?label ?mullabel ?pid ?bbref ?birth WHERE {{
  ?item wdt:{pid_prop} ?pid .
  OPTIONAL {{ ?item wdt:{bbref_prop} ?bbref . }}
  OPTIONAL {{ ?item wdt:P569 ?birth . }}
  OPTIONAL {{ ?item rdfs:label ?label . FILTER(lang(?label) = "en") }}
  OPTIONAL {{ ?item rdfs:label ?mullabel . FILTER(lang(?mullabel) = "mul") }}
}}"""
TABLE_COLS = ["league", "player_id", "wikidata_qid", "bbref_id", "wikidata_name",
              "wikidata_birth_date", "in_local", "birth_check", "birth_gap_days",
              "name_check", "conflict"]
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


def pick_label(binding: dict) -> str:
    """The English label if the item has one, else its "mul" label, else ""."""
    for key in ("label", "mullabel"):
        v = binding.get(key, {}).get("value", "")
        if v:
            return v
    return ""


def fetch() -> list[dict]:
    """One query per league; returns sorted flat rows."""
    rows = []
    for league, (pid_prop, bbref_prop) in LEAGUES.items():
        q = QUERY.format(pid_prop=pid_prop, bbref_prop=bbref_prop)
        req = urllib.request.Request(
            ENDPOINT + "?" + urllib.parse.urlencode({"query": q, "format": "json"}),
            headers={"User-Agent": "basketball-analysis-tools-crosswalk/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.load(r)["results"]["bindings"]
        for b in data:
            rows.append({
                "league": league,
                "qid": b["item"]["value"].rsplit("/", 1)[1],
                "player_id": b["pid"]["value"],
                "bbref_id": b.get("bbref", {}).get("value", ""),
                "name": pick_label(b),
                "birth": b.get("birth", {}).get("value", "")[:10],
            })
        time.sleep(2)
    return [json.loads(s) for s in sorted({json.dumps(r, sort_keys=True) for r in rows})]


def norm_name(s: str) -> str:
    """Lowercase ASCII letters and spaces, suffixes dropped."""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = "".join(c.lower() if c.isalnum() else " " for c in s.replace("'", "").replace(".", ""))
    return " ".join(w for w in s.split() if w not in SUFFIXES)


def collapse(raw: list[dict]) -> dict[tuple[str, str], dict]:
    """One record per (league, player_id). Several items, BBRef ids, or
    birth dates for one id are kept joined with '|' and flagged."""
    by = defaultdict(lambda: {"qid": set(), "bbref": set(), "name": set(), "birth": set()})
    for r in raw:
        pid = r["player_id"].strip()
        if not pid.isdigit():
            continue
        d = by[(r["league"], pid)]
        d["qid"].add(r["qid"])
        if r["bbref_id"]:
            d["bbref"].add(r["bbref_id"])
        if r["name"]:
            d["name"].add(r["name"])
        if r["birth"]:
            d["birth"].add(r["birth"])
    # an item carrying two ids in one league
    per_qid = defaultdict(set)
    for (lg, pid), d in by.items():
        for q in d["qid"]:
            per_qid[(lg, q)].add(pid)
    out = {}
    for key, d in by.items():
        flags = []
        if len(d["qid"]) > 1:
            flags.append("id_on_several_items")
        if any(len(per_qid[(key[0], q)]) > 1 for q in d["qid"]):
            flags.append("item_has_several_ids")
        if len(d["bbref"]) > 1:
            flags.append("several_bbref_ids")
        out[key] = {k: "|".join(sorted(v)) for k, v in d.items()} | {"conflict": ";".join(flags)}
    return out


def birth_check(wd: str, local: set[str]) -> str:
    if not wd or not local:
        return "missing"
    return "match" if set(wd.split("|")) & local else "mismatch"


def birth_gap(wd: str, local: set[str]) -> str:
    """Smallest gap in days between any Wikidata and any local birth date;
    empty when either side has none."""
    from datetime import date
    if not wd or not local:
        return ""
    return str(min(abs((date.fromisoformat(a) - date.fromisoformat(b)).days)
                   for a in wd.split("|") for b in local))


def name_check(wd: str, local: str) -> str:
    """'match' when the normalized names agree, also with spaces removed
    ('P. J. Brown' and 'P.J. Brown'); otherwise 'differs' (often a
    nickname, such as Penny and Anfernee Hardaway)."""
    if not wd or not local:
        return "missing"
    lw = norm_name(local)
    for n in wd.split("|"):
        nw = norm_name(n)
        if nw == lw or nw.replace(" ", "") == lw.replace(" ", ""):
            return "match"
    return "differs"


def read_overrides(path: Path = OVERRIDES) -> dict[tuple[str, str], dict]:
    """Known bad Wikidata links, checked by hand: (league, player_id) ->
    row. The only action is 'drop'."""
    if not path.exists():
        return {}
    with path.open(newline="") as f:
        rows = list(csv.DictReader(f))
    bad = [r for r in rows if r["action"] != "drop"]
    if bad:
        raise ValueError(f"unknown override action: {bad[0]['action']}")
    return {(r["league"], r["player_id"]): r for r in rows}


def build_rows(raw: list[dict], local: dict[tuple[str, str], dict],
               overrides: dict | None = None) -> list[dict]:
    overrides = overrides or {}
    rows = []
    for (lg, pid), d in sorted(collapse(raw).items(), key=lambda kv: (kv[0][0], int(kv[0][1]))):
        ov = overrides.get((lg, pid))
        if ov:
            if ov["wikidata_qid"] not in d["qid"].split("|"):
                raise ValueError(f"override {lg} {pid} names {ov['wikidata_qid']}, snapshot has {d['qid']}")
            continue
        loc = local.get((lg, pid))
        rows.append({
            "league": lg, "player_id": pid, "wikidata_qid": d["qid"], "bbref_id": d["bbref"],
            "wikidata_name": d["name"], "wikidata_birth_date": d["birth"],
            "in_local": "yes" if loc else "no",
            "birth_check": birth_check(d["birth"], loc["births"] if loc else set()),
            "birth_gap_days": birth_gap(d["birth"], loc["births"] if loc else set()),
            "name_check": name_check(d["name"], loc["name"] if loc else ""),
            "conflict": d["conflict"],
        })
    return rows


def summarize(rows: list[dict], local_counts: dict[str, int],
              overrides: dict | None = None) -> list[dict]:
    overrides = overrides or {}
    out = []
    for lg in LEAGUES:
        r = [x for x in rows if x["league"] == lg]
        loc = [x for x in r if x["in_local"] == "yes"]
        c = Counter(x["birth_check"] for x in loc)
        n = Counter(x["name_check"] for x in loc)
        out.append({
            "league": lg,
            "wikidata_ids": len(r),
            "with_bbref": sum(1 for x in r if x["bbref_id"]),
            "local_players": local_counts.get(lg, 0),
            "local_matched": len(loc),
            "local_matched_with_bbref": sum(1 for x in loc if x["bbref_id"]),
            "not_in_local": len(r) - len(loc),
            "birth_match": c["match"], "birth_mismatch": c["mismatch"], "birth_missing": c["missing"],
            "birth_gap_over_365": sum(1 for x in loc if x["birth_gap_days"] and int(x["birth_gap_days"]) > 365),
            "name_match": n["match"], "name_differs": n["differs"],
            "conflicts": sum(1 for x in r if x["conflict"]),
            "dropped_by_override": sum(1 for k in overrides if k[0] == lg),
        })
    return out


def read_local(db_path: Path) -> tuple[dict, dict]:
    import duckdb  # the statistician interpreter's duckdb 2.0.1
    con = duckdb.connect(str(db_path), read_only=True)
    names = con.execute("select league, player_id, player_name from players").fetchall()
    births = con.execute(
        "select league, player_id, birth_date from rosters where birth_date is not null").fetchall()
    con.close()
    local = {}
    for lg, pid, nm in names:
        local[(lg, str(pid))] = {"name": nm or "", "births": set()}
    for lg, pid, bd in births:
        local.setdefault((lg, str(pid)), {"name": "", "births": set()})["births"].add(bd.isoformat())
    counts = Counter(lg for lg, _ in local)
    return local, dict(counts)


def to_csv(rows: list[dict], cols: list[str]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    if a.fetch:
        raw = fetch()
        SNAPSHOT.write_text(json.dumps(raw, indent=0, sort_keys=True) + "\n")
        print(f"fetched {len(raw)} rows into {SNAPSHOT.name}", flush=True)
    raw = json.loads(SNAPSHOT.read_text())
    db = Path(os.environ.get("STATS_DB", DEFAULT_DB))
    if not db.exists():
        print(f"no stats database at {db}; set STATS_DB", file=sys.stderr)
        return 2
    local, counts = read_local(db)
    rows = build_rows(raw, local, read_overrides())
    summ = summarize(rows, counts, read_overrides())
    table, summary = to_csv(rows, TABLE_COLS), to_csv(summ, list(summ[0]))
    if a.check:
        bad = [p.name for p, t in ((TABLE, table), (SUMMARY, summary)) if not p.exists() or p.read_text() != t]
        print("CROSSWALK CHECK " + ("FAILED: " + ", ".join(bad) if bad else "PASSED") + f" ({len(rows)} ids, database {db.name})")
        return 1 if bad else 0
    TABLE.write_text(table)
    SUMMARY.write_text(summary)
    print(summary, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
