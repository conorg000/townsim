"""Scripted runs from the opening morning in use (docs/superpowers/plans/2026-12-08-in-use.md, Task 4.2 and the
orchestrator's amendment C): the town opened in use on day 0 (`in_use.open`), then played by script (scripted people,
firm, desks and assistants; nothing calls a model) in a temporary `RunDB`, kept day by day, and replayed.

Run on seeds 1, 2 and 3 (the default):  `uv run pytest tests/town/test_in_use_runs.py -q`
Run on any seeds:                       `IN_USE_SEEDS=1-11 uv run pytest tests/town/test_in_use_runs.py -q`
(`IN_USE_SEEDS` is a list such as `4,7,9` or a range such as `1-11`, or both: `1-3,7`.)
"""

from __future__ import annotations

import functools
import os
import tempfile
from contextlib import contextmanager

import pytest

from townsim.town import arms, gen, in_use, lane_b, outside_script, seat_script
from townsim.town.replies import ScriptedReplier
from townsim.town.rundb import RunDB
from townsim.town.runs import replay, resume, run


def _seeds(text: str) -> list[int]:
    out: list[int] = []
    for part in text.replace(" ", "").split(","):
        if "-" in part:
            a, b = part.split("-", 1)
            out += list(range(int(a), int(b) + 1))
        elif part:
            out.append(int(part))
    return out


SEEDS = _seeds(os.environ.get("IN_USE_SEEDS", "1,2,3"))
FAMILIES = ["a", "b", "c", "d"]
DAYS = 28                       # four weeks from the opening morning
BASE = 42                       # a base of six weeks, forked on its last morning
RUN = "u"


def scripted() -> ScriptedReplier:
    return ScriptedReplier(outside_script.reply, seat_script.tool_fn)


def opened(seed: int):
    """The town of `seed` with lane B, opened in use on day 0."""
    s = gen.generate(seed, FAMILIES)
    lane_b.install(s)
    in_use.open(s)
    return s


def _played(seed: int, plan) -> bytes:
    """The bytes of a run database made by `plan(db)` in a temporary file."""
    with tempfile.TemporaryDirectory() as tmp:
        path = f"{tmp}/r.sqlite"
        with RunDB(path) as db:
            plan(db)
        with open(path, "rb") as f:
            return f.read()


@functools.cache
def _four_weeks(seed: int) -> bytes:
    """Run `u`: the opened town played for 28 days straight."""
    def plan(db):
        db.create_run(RUN, seed=seed)
        run(db, RUN, opened(seed), scripted(), DAYS)
    return _played(seed, plan)


@functools.cache
def _stopped_and_resumed(seed: int) -> bytes:
    """Run `u` again in another database: 10 days, then resumed from its kept morning for the 18 left."""
    def plan(db):
        db.create_run(RUN, seed=seed)
        run(db, RUN, opened(seed), scripted(), 10)
        run(db, RUN, resume(db, RUN), scripted(), DAYS - 10)
    return _played(seed, plan)


@functools.cache
def _base_and_forks(seed: int) -> bytes:
    """Run `base`: the opened town played for 42 days; forked twice on day 42 (`f-1`, `f-2`), each played 28 more."""
    def plan(db):
        db.create_run("base", seed=seed)
        run(db, "base", opened(seed), scripted(), BASE)
        assert arms.fork_plain(db, "base", BASE, "f", copies=2) == ["f-1", "f-2"]
        for name in ("f-1", "f-2"):
            run(db, name, resume(db, name), scripted(), DAYS)
    return _played(seed, plan)


@contextmanager
def kept(data: bytes):
    """A run database with `data`, in a temporary file of its own."""
    with tempfile.TemporaryDirectory() as tmp:
        path = f"{tmp}/r.sqlite"
        with open(path, "wb") as f:
            f.write(data)
        with RunDB(path) as db:
            yield db


@pytest.fixture(params=SEEDS, ids=lambda x: f"seed{x}")
def seed(request):
    return request.param


def test_four_weeks_in_use_replay_exactly_with_no_engine_error(seed):
    with kept(_four_weeks(seed)) as db:
        assert db.snapshot_days(RUN) == list(range(DAYS + 1))
        assert db.errors(RUN) == []
        assert replay(db, RUN) == []
        first = db.load_snapshot(RUN, 0)
        assert in_use.check(first) == [] and first.all("stances")
        assert in_use.check(db.load_snapshot(RUN, DAYS)) == []


def test_an_acting_instance_acts_in_the_first_week(seed):
    from townsim.town import product
    with kept(_four_weeks(seed)) as db:
        first = db.load_snapshot(RUN, 0)
        acting = {product.subscription_of(first, c).instance for c in in_use.acting_clients(first)}
        s = db.load_snapshot(RUN, 7)
        done = [(r.instance, r.day, c[0]) for r in s.all("runlogs") if r.instance in acting and 0 <= r.day < 7
                for c in r.calls if c[1] == "act" and c[2] == "1"]
        assert done, [(r.instance, r.day, [c[:3] for c in r.calls]) for r in s.all("runlogs") if r.day >= 0]


def test_money_is_conserved_and_no_fee_cycle_is_counted_twice(seed):
    from townsim.town import plans
    with kept(_four_weeks(seed)) as db:
        total = db.load_snapshot(RUN, 0).ledger.total()
        for day in db.snapshot_days(RUN):
            assert db.load_snapshot(RUN, day).ledger.total() == total, day
        s = db.load_snapshot(RUN, DAYS)
        counted = 0
        for sub in s.all("subscriptions"):
            obs = set(plans.fee_obligations(s, sub))
            past = sorted(f.day for f in s.all("pastfees") if f.subscription == sub.id)
            collected = sorted(s.get("dues", t.cause.removeprefix("routine:collect:")).day for t in s.ledger.transfers
                               if t.cause.startswith("routine:collect:")
                               and s.has("dues", t.cause.removeprefix("routine:collect:"))
                               and s.get("dues", t.cause.removeprefix("routine:collect:")).obligation in obs)
            assert not set(past) & set(collected), (sub.id, past, collected)
            assert all(d < 0 for d in past) and all(d >= 0 for d in collected), (sub.id, past, collected)
            days = past + collected
            assert len(set(days)) == len(days), (sub.id, days)
            assert all(b - a == 28 for a, b in zip(days, days[1:])), (sub.id, days)
            counted += bool(past and collected)
        assert counted, "no subscription had a fee both before the opening and after it"


def test_stop_and_resume_on_day_10_equals_the_straight_run(seed):
    with kept(_four_weeks(seed)) as straight, kept(_stopped_and_resumed(seed)) as resumed:
        assert resumed.snapshot_days(RUN) == list(range(DAYS + 1))
        assert resumed.snapshot_hash(RUN, DAYS) == straight.snapshot_hash(RUN, DAYS)
        assert resumed.errors(RUN) == []


def test_a_base_of_six_weeks_forked_twice_and_continued_replays(seed):
    with kept(_base_and_forks(seed)) as db:
        assert db.errors("base") == []
        assert replay(db, "base") == []
        for name in ("f-1", "f-2"):
            assert db.note(name, "forked_from") == "base" and db.note(name, "forked_day") == str(BASE)
            assert db.snapshot_days(name) == list(range(BASE, BASE + DAYS + 1))
            assert db.snapshot_hash(name, BASE) == db.snapshot_hash("base", BASE)
            assert db.errors(name) == []
            assert replay(db, name) == []
        for day in range(BASE, BASE + DAYS + 1):
            assert db.snapshot_hash("f-1", day) == db.snapshot_hash("f-2", day), day
