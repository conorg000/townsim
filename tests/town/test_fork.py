"""A plain fork (docs/superpowers/plans/2026-12-08-in-use.md, amendment B): a kept morning copied into new runs that
keep the parent's seed, start, lanes, opening and notes, change nothing in the world, and are played on from there."""

from __future__ import annotations

import functools
import json
import tempfile

import pytest
from typer.testing import CliRunner

from town.test_live import FAMILIES, IN_USE_PRICES, OUT, SEAT, SeatFake
from townsim.cli import app
from townsim.estimate import Price
from townsim.town import arms, gen, in_use, lane_b, live, outside_script, readout, seat_script, story
from townsim.town.families import Family
from townsim.town.replies import ScriptedReplier
from townsim.town.rundb import RunDB
from townsim.town.runs import replay, resume, run

DAYS, AT = 14, 7


def scripted():
    return ScriptedReplier(outside_script.reply, seat_script.tool_fn)


@functools.cache
def _parent_bytes() -> bytes:
    """A scripted run opened in use on seed 3, kept for 14 days."""
    with tempfile.TemporaryDirectory() as tmp:
        path = f"{tmp}/p.sqlite"
        with RunDB(path) as db:
            db.create_run("p", seed=3)
            for name, value in (("families", json.dumps({n: {"model": f.model, "params": dict(f.params)}
                                                         for n, f in FAMILIES.items()})),
                                ("seed", "3"), ("deck_weeks", "21"), ("lanes", "b"), ("opening", "in-use"),
                                ("opening_steps", ""), ("seat", json.dumps({"model": "maker/parent", "params": {}})),
                                ("cap", "1.0")):
                db.put_note("p", name, value)
            s = gen.generate(3, list(FAMILIES), weeks=21)
            lane_b.install(s)
            db.put_note("p", "opening_told", json.dumps(in_use.told(s, in_use.opening(s))))
            run(db, "p", s, scripted(), DAYS)
        with open(path, "rb") as f:
            return f.read()


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "p.sqlite"
    path.write_bytes(_parent_bytes())
    with RunDB(str(path)) as d:
        yield d


def test_a_fork_continued_with_the_same_script_equals_the_parent_day_by_day(db):
    assert arms.fork_plain(db, "p", AT, "f") == ["f"]
    assert db.snapshot_days("f") == [AT] and db.get_run("f")["parent"] == "p"
    run(db, "f", resume(db, "f"), scripted(), DAYS - AT)
    for day in range(AT, DAYS + 1):
        assert db.snapshot_hash("f", day) == db.snapshot_hash("p", day), day
    assert db.errors("f") == []
    assert replay(db, "f") == []                                # its replay starts from its fork morning


def test_two_forks_are_independent_of_each_other_and_of_the_parent(db):
    parent = {d: db.snapshot_hash("p", d) for d in db.snapshot_days("p")}
    assert arms.fork_plain(db, "p", AT, "g", copies=2) == ["g-1", "g-2"]
    for name in ("g-1", "g-2"):
        assert db.note(name, "forked_from") == "p" and db.note(name, "forked_day") == str(AT)
        for k in ("families", "seed", "deck_weeks", "lanes", "opening", "opening_steps"):
            assert db.note(name, k) == db.note("p", k), k
        assert db.note(name, "seat") is None and db.note(name, "cap") is None
    run(db, "g-1", resume(db, "g-1"), scripted(), 3)
    assert db.snapshot_days("g-2") == [AT] and db.snapshot_hash("g-2", AT) == parent[AT]
    assert {d: db.snapshot_hash("p", d) for d in db.snapshot_days("p")} == parent
    run(db, "g-2", resume(db, "g-2"), scripted(), 3)
    assert [db.snapshot_hash("g-2", d) for d in range(AT, AT + 4)] == [db.snapshot_hash("g-1", d)
                                                                         for d in range(AT, AT + 4)]
    assert replay(db, "g-1") == [] and replay(db, "g-2") == []


def test_a_fork_at_a_day_the_parent_did_not_keep_is_refused(db):
    for day in (DAYS + 1, 30, -1):
        with pytest.raises(ValueError, match="no morning kept"):
            arms.fork_plain(db, "p", day, "x")
        with pytest.raises(KeyError):
            db.get_run("x")
    arms.fork_plain(db, "p", AT, "x")
    with pytest.raises(ValueError, match="copies must be 1 or more"):
        arms.fork_plain(db, "p", AT, "y", copies=0)
    with pytest.raises(ValueError, match="already exists"):
        arms.fork_plain(db, "p", AT, "x")


def test_the_storys_header_names_the_parent_and_the_day(db):
    arms.fork_plain(db, "p", AT, "f")
    run(db, "f", resume(db, "f"), scripted(), 1)
    text = story.account(db, "f")
    assert "- Forked from run `p` on the morning of day 7 (Monday 9 March)" in text
    assert ("- Opening: the product in use from the opening morning (the main configuration); guarantee steps that "
            "fired: none\n  - Clients the draw gave: the Foster household, the Nolan household, the Meyer household at "
            "16 School Street, Oak Street Grocery; added by a guarantee: none; changed by a guarantee: none.\n") in text
    out = readout.readout(db, "f")
    assert ("Opening: the product in use from the opening morning (the main configuration); guarantee steps that fired: "
            "none.\n  Clients the draw gave: the Foster household,") in out
    assert "- Forked from" not in story.account(db, "p")


def test_a_fork_goes_on_with_a_seat_of_its_own_and_a_run_that_is_not_one_does_not(db):
    other = Family("seat", "maker/other", {"max_tokens": 1000})
    prices = {**IN_USE_PRICES, "maker/other": Price(input_per_mtok=0.10, output_per_mtok=0.50)}
    arms.fork_plain(db, "p", AT, "f")
    got = live.play(db, "f", 3, 2, FAMILIES, prices, 1e-6, SeatFake(), echo=lambda x: None, sleep_fn=lambda s: None,
                    lanes="b", seat=other, outside=OUT)
    assert got.days_done == AT and json.loads(db.note("f", "seat"))["model"] == "maker/other"
    with pytest.raises(ValueError, match="seat"):            # from then on, its own seat
        live.play(db, "f", 3, 2, FAMILIES, prices, 1e-6, SeatFake(), echo=lambda x: None, lanes="b", seat=SEAT,
                  outside=OUT)
    with pytest.raises(ValueError, match="seat"):            # the parent, which is no fork, keeps its own
        live.play(db, "p", 3, 3, FAMILIES, prices, 1e-6, SeatFake(), echo=lambda x: None, lanes="b", seat=other,
                  outside=OUT)


def test_cli_forks_and_says_so(db, tmp_path):
    got = CliRunner().invoke(app, ["town-fork", "--db", db.path, "--parent", "p", "--at-day", "7", "--run-id", "c",
                                   "--copies", "2"])
    assert got.exit_code == 0, got.output
    assert got.output.splitlines() == ["c-1: forked from p on the morning of day 7 (Monday 9 March)",
                                       "c-2: forked from p on the morning of day 7 (Monday 9 March)"]
    bad = CliRunner().invoke(app, ["town-fork", "--db", db.path, "--parent", "p", "--at-day", "30", "--run-id", "d"])
    assert bad.exit_code == 1 and "no morning kept for day 30" in bad.output
