"""Crosswalk logic (crosswalk/player_ids.py): name and birth checks,
conflict flags, overrides, and the committed table's shape."""
from __future__ import annotations

import csv
import re

import pytest

from conftest import REPO, load_script

pi = load_script(REPO / "crosswalk" / "player_ids.py", "player_ids")


def raw(league, qid, pid, bbref="", name="", birth=""):
    return {"league": league, "qid": qid, "player_id": pid, "bbref_id": bbref,
            "name": name, "birth": birth}


def test_norm_name_drops_accents_suffixes_and_punctuation():
    assert pi.norm_name("Marko Milič") == "marko milic"
    assert pi.norm_name("Tyrone Marshall Jr.") == "tyrone marshall"
    assert pi.norm_name("Mike O'Neill") == "mike oneill"
    assert pi.norm_name("Gary Payton II") == "gary payton"


def test_pick_label_prefers_en_then_mul():
    v = lambda s: {"value": s}
    assert pi.pick_label({"label": v("Byron Scott"), "mullabel": v("B. Scott")}) == "Byron Scott"
    assert pi.pick_label({"mullabel": v("Dennis Rodman")}) == "Dennis Rodman"
    assert pi.pick_label({"label": v(""), "mullabel": v("Gary Payton")}) == "Gary Payton"
    assert pi.pick_label({}) == ""
    assert "mullabel" in pi.QUERY and 'lang(?mullabel) = "mul"' in pi.QUERY


def test_fetch_uses_mul_label_without_network(monkeypatch):
    import io
    import json

    def binding(qid, pid, **labels):
        b = {"item": {"value": f"http://www.wikidata.org/entity/{qid}"}, "pid": {"value": pid}}
        b.update({k: {"value": v} for k, v in labels.items()})
        return b

    answer = json.dumps({"results": {"bindings": [
        binding("Q201608", "23", mullabel="Dennis Rodman"),
        binding("Q538009", "2", label="Byron Scott", mullabel="Byron Scott"),
    ]}}).encode()
    monkeypatch.setattr(pi.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(answer))
    monkeypatch.setattr(pi.time, "sleep", lambda s: None)
    names = {(r["league"], r["qid"]): r["name"] for r in pi.fetch()}
    assert names[("nba", "Q201608")] == "Dennis Rodman"
    assert names[("wnba", "Q538009")] == "Byron Scott"


def test_name_check_matches_initials_with_or_without_spaces():
    assert pi.name_check("P. J. Brown", "P.J. Brown") == "match"
    assert pi.name_check("Penny Hardaway", "Anfernee Hardaway") == "differs"
    assert pi.name_check("", "X") == "missing"
    # any of several labels may match
    assert pi.name_check("A B|Byron Scott", "Byron Scott") == "match"


def test_birth_check_and_gap():
    assert pi.birth_check("1971-09-18", {"1971-09-08"}) == "mismatch"
    assert pi.birth_check("1971-09-18|1971-09-08", {"1971-09-08"}) == "match"
    assert pi.birth_check("", {"1971-09-08"}) == "missing"
    assert pi.birth_gap("1971-09-18", {"1971-09-08"}) == "10"
    assert pi.birth_gap("1929-09-07|1934-05-21", {"1934-05-11"}) == "10"
    assert pi.birth_gap("", {"1971-09-08"}) == ""


def test_collapse_flags_each_conflict_kind_and_skips_non_numeric_ids():
    c = pi.collapse([
        raw("nba", "Q1", "10", "a/aa01"), raw("nba", "Q2", "10", "a/aa01"),   # id on two items
        raw("nba", "Q3", "20"), raw("nba", "Q3", "21"),                      # item with two ids
        raw("wnba", "Q4", "30", "b/bb01w"), raw("wnba", "Q4", "30", "b/bb02w"),  # two bbref ids
        raw("nba", "Q5", "abc"),                                             # not an id
        raw("nba", "Q6", "40", "c/cc01"),                                    # clean
    ])
    assert c[("nba", "10")]["conflict"] == "id_on_several_items"
    assert c[("nba", "10")]["qid"] == "Q1|Q2"
    assert c[("nba", "20")]["conflict"] == "item_has_several_ids"
    assert c[("nba", "21")]["conflict"] == "item_has_several_ids"
    assert c[("wnba", "30")]["conflict"] == "several_bbref_ids"
    assert c[("wnba", "30")]["bbref"] == "b/bb01w|b/bb02w"
    assert ("nba", "abc") not in c
    assert c[("nba", "40")]["conflict"] == ""


def test_same_id_in_two_leagues_is_not_a_conflict():
    c = pi.collapse([raw("nba", "Q1", "10"), raw("wnba", "Q1", "11")])
    assert c[("nba", "10")]["conflict"] == "" and c[("wnba", "11")]["conflict"] == ""


def test_build_rows_sorts_numerically_and_uses_local_data():
    local = {("nba", "9"): {"name": "Al B", "births": {"1990-01-01"}}}
    rows = pi.build_rows([raw("nba", "Q2", "10", name="C D"),
                          raw("nba", "Q1", "9", "b/al01", "Al B", "1990-01-01")], local)
    assert [r["player_id"] for r in rows] == ["9", "10"]
    assert rows[0]["in_local"] == "yes" and rows[0]["birth_check"] == "match"
    assert rows[0]["birth_gap_days"] == "0" and rows[0]["name_check"] == "match"
    assert rows[1]["in_local"] == "no" and rows[1]["birth_check"] == "missing"


def test_overrides_drop_only_the_named_item():
    ov = {("wnba", "5"): {"wikidata_qid": "Q9", "action": "drop"}}
    rows = pi.build_rows([raw("wnba", "Q9", "5"), raw("wnba", "Q8", "6")], {}, ov)
    assert [r["player_id"] for r in rows] == ["6"]
    with pytest.raises(ValueError):
        pi.build_rows([raw("wnba", "Q7", "5")], {}, ov)


def test_read_overrides_rejects_unknown_action(tmp_path):
    p = tmp_path / "o.csv"
    p.write_text("league,player_id,wikidata_qid,action,reason\nnba,1,Q1,rename,x\n")
    with pytest.raises(ValueError):
        pi.read_overrides(p)


def test_summarize_counts():
    rows = [
        {"league": "nba", "bbref_id": "a", "in_local": "yes", "birth_check": "match",
         "birth_gap_days": "0", "name_check": "match", "conflict": ""},
        {"league": "nba", "bbref_id": "", "in_local": "yes", "birth_check": "mismatch",
         "birth_gap_days": "730", "name_check": "differs", "conflict": "x"},
        {"league": "nba", "bbref_id": "b", "in_local": "no", "birth_check": "missing",
         "birth_gap_days": "", "name_check": "missing", "conflict": ""},
    ]
    s = {r["league"]: r for r in pi.summarize(rows, {"nba": 7}, {("nba", "1"): {}, ("wnba", "2"): {}, ("wnba", "3"): {}})}["nba"]
    assert (s["wikidata_ids"], s["with_bbref"], s["local_players"], s["local_matched"]) == (3, 2, 7, 2)
    assert (s["local_matched_with_bbref"], s["not_in_local"]) == (1, 1)
    assert (s["birth_match"], s["birth_mismatch"], s["birth_gap_over_365"]) == (1, 1, 1)
    assert (s["name_match"], s["name_differs"], s["conflicts"], s["dropped_by_override"]) == (1, 1, 1, 1)
    assert {r["league"]: r for r in pi.summarize(rows, {})}["wnba"]["wikidata_ids"] == 0


def test_committed_table_shape():
    with (REPO / "crosswalk" / "player_ids.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == pi.TABLE_COLS
    keys = [(r["league"], r["player_id"]) for r in rows]
    assert len(keys) == len(set(keys))
    bb = re.compile(r"^[a-z]/[a-z.'-]+\d{2}w?$")
    for r in rows:
        assert r["league"] in ("nba", "wnba") and r["player_id"].isdigit()
        for b in filter(None, r["bbref_id"].split("|")):
            assert bb.match(b), b
    # 220 names were blank before the "mul" label fallback (December 26, 2026).
    blank = [k for k, r in zip(keys, rows) if not r["wikidata_name"]]
    assert not blank, f"{len(blank)} rows with no en or mul label: {blank[:5]}"
    with (REPO / "crosswalk" / "overrides.csv").open(newline="") as f:
        for o in csv.DictReader(f):
            assert (o["league"], o["player_id"]) not in set(keys)
