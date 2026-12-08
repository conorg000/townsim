"""The product in use (the opening in use): a run of lane B that opens on a Monday months after the product's
launch, with the product already taken up by some and not by most, as people take such things up.

What the opening draws is drawn from the seed alone, on a stream of its own (`Random("in-use:<seed>")`), in a
fixed order: the launch's weeks before day 0, the investment round's weeks before the launch, then a stance per
outside employer and shop.

`open` writes what was drawn on day 0 of a new lane-B run, before anything is played: the employers' stances.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from townsim.town import jobs, traits
from townsim.town.clock import date_in
from townsim.town.entities import Stance
from townsim.town.store import Store

CAUSE = "routine:in-use"

# An outside employer (`kind == "employer"`) with no rule about outside software encourages its staff to use
# the product with this chance. No figure exists for the share of employers that do; an even chance is a stated
# judgement: encouragement is what nearly doubled take-up in Humlum and Vestergaard (why-people-adopt §1.2), and
# it is common in larger firms. Employers with a rule never encourage.
ENCOURAGE_CHANCE = 0.5

LAUNCH_WEEKS = (16, 26)         # the launch, this many weeks before day 0
ROUND_WEEKS = (4, 12)           # the investment round, this many weeks before the launch (Group 3)
STANCE_FROM, STANCE_TO = 28, -28    # a stance from 28 days after the launch to 28 days before day 0


@dataclass
class Drawn:
    """All that the opening drew: the launch and the round's weeks, and the stances (org, since)."""

    launch: int
    round_weeks: int
    stances: list[tuple[str, int]]


def _staff_of(store: Store, pid: str) -> list[str]:
    """The organisations `pid` works for today and does not own."""
    return [j.org for j in jobs.held(store, person=pid)
            if not (store.has("orgs", j.org) and store.get("orgs", j.org).owner == pid)]


def _rng(store: Store) -> random.Random:
    return random.Random(f"in-use:{store.seed}")


def _stances(store: Store, rng: random.Random, launch: int) -> list[tuple[str, int]]:
    """A number per outside employer and shop, in id order: an outside employer with no rule encourages its
    staff below `ENCOURAGE_CHANCE`, from a day drawn then. When none does, the first of the outside employers
    with no rule, then the shops with no rule, does."""
    orgs = [o for o in store.all("orgs")
            if (o.kind == "employer" and o.outside) or (o.kind == "shop" and not o.outside and o.owner)]
    out = []
    for o in orgs:
        n = rng.random()
        if o.kind == "employer" and traits.rule_of(store, o.id) is None and n < ENCOURAGE_CHANCE:
            out.append((o.id, rng.randint(launch + STANCE_FROM, STANCE_TO)))
    if not out:
        free = [o for o in orgs if o.kind == "employer" and traits.rule_of(store, o.id) is None] + \
               [o for o in orgs if o.kind == "shop" and traits.rule_of(store, o.id) is None]
        if free:
            out.append((free[0].id, rng.randint(launch + STANCE_FROM, STANCE_TO)))
    return out


def drawn(store: Store) -> Drawn:
    """Everything the opening draws from the seed, reading the store only. Raises `ValueError` when lane B's
    traits are not there."""
    if not store.all("traits"):
        raise ValueError("the opening in use needs lane B's traits")
    rng = _rng(store)
    launch = -7 * rng.randint(*LAUNCH_WEEKS)
    round_weeks = rng.randint(*ROUND_WEEKS)
    return Drawn(launch, round_weeks, _stances(store, rng, launch))


def check(store: Store) -> list[str]:
    """What is not so, in the store, of the openings the draw guarantees; empty when all hold."""
    return [] if store.all("stances") else ["no employer encourages its staff to use the product"]


# --- what people are shown ---------------------------------------------------------------------------------------

def _product_name(store: Store) -> str:
    from townsim.town import product
    pr = product.launched(store)
    if pr is not None:
        return pr.name
    return product.product_name(product.firm(store).name)


def stance_lines(store: Store, pid: str) -> list[str]:
    """What a person's description says of a stance of their workplace's: to its staff, that it has encouraged
    them to use the product since a day; to the owner of an encouraging shop, their stance. Nothing without
    stances."""
    rows = store.all("stances")
    if not rows:
        return []
    out = []
    name = _product_name(store)
    for st in rows:
        if not store.has("orgs", st.org):
            continue
        org = store.get("orgs", st.org)
        when = date_in(st.since, store.day)
        if org.owner == pid:
            out.append(f"Your stance at {org.name}: staff are encouraged to use {name}, since {when}.")
        elif st.org in _staff_of(store, pid):
            out.append(f"{org.name}, where you work, has encouraged its staff to use {name} since {when}.")
    return out


# --- the opening -------------------------------------------------------------------------------------------------

def open(store: Store, cause: str = CAUSE) -> list[str]:
    """Open the run in use on day 0 of a new lane-B run: write what was drawn. Raises `ValueError`, changing
    nothing, unless lane B is installed, no product exists and it is day 0; or when what was written fails
    `check`."""
    from townsim.town import lane_b, product
    if not lane_b.installed(store):
        raise ValueError("the opening in use needs lane B installed")
    if product.launched(store) is not None:
        raise ValueError("the opening in use needs a store with no product launched")
    if store.day != 0:
        raise ValueError(f"the opening in use is made on day 0, not day {store.day}")
    if store.all("stances"):
        raise ValueError("the opening in use is already made")
    d = drawn(store)
    with store.transaction():
        for org, since in d.stances:
            store.add("stances", Stance(store.new_id("st", cause), org, since), cause)
        bad = check(store)
        if bad:
            raise ValueError(f"the opening in use does not hold: {'; '.join(bad)}")
    return []
