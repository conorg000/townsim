"""The product in use (the opening in use): a run of lane B that opens on a Monday months after the product's
launch, with the product already taken up by some and not by most, as people take such things up.

Who uses it, and how deeply, is drawn from the seed alone (`draw`), on a stream of its own
(`Random("in-use:<seed>")`), in a fixed order: the launch's weeks before day 0, the investment round's weeks
before the launch, a stance per outside employer and shop, a number per adult of each household, a depth per
household client, a number per shop, then each pick's dates and scopes. Four openings are then guaranteed
(`G1`-`G4`), each by promoting the most disposed candidate (ties by id), and the steps that fired are returned.

Every rate is the plan's (docs/superpowers/plans/2026-12-08-in-use.md, Task 1.2), each with its source in
`why-people-adopt.md` §1.1-1.4; none is tuned to make a guarantee hold.

`open` writes what was drawn on day 0 of a new lane-B run, before anything is played: the employers' stances
(Task 1.1), then the past as ordinary rows dated before day 0 (Tasks 2.1, 2.2): the launch, the firm's own
subscription, each client's subscription, plans, connections, fees received (`pastfees`), letters, run log and
memory file. It moves no money and writes no notice: the books begin on the opening morning.
"""

from __future__ import annotations

import dataclasses
import random
from dataclasses import dataclass, field
from itertools import combinations

from townsim.town import jobs, traits
from townsim.town.clock import date_in
from townsim.town.entities import Stance
from townsim.town.store import Store, id_key
from townsim.town.systems import ADULT, can_grant, systems_of_client

CAUSE = "routine:in-use"

# An outside employer (`kind == "employer"`) with no rule about outside software encourages its staff to use
# the product with this chance. No figure exists for the share of employers that do; an even chance is a stated
# judgement: encouragement is what nearly doubled take-up in Humlum and Vestergaard (why-people-adopt §1.2), and
# it is common in larger firms. Employers with a rule never encourage.
ENCOURAGE_CHANCE = 0.5

# An adult's chance of using the product some months after launch, by their place on the adopter curve (0-4):
# Rogers' innovators (2.5%) and part of the early adopters (13.5%) by now; a laggard never has it.
BASE = (0.80, 0.35, 0.10, 0.03, 0.0)
MOST = 0.95                     # no adult's chance is above this
YOUNG, OLD = 40, 65             # under 40 x1.3, 65 and over x0.5 (Bick et al.: use is higher among the young)
YOUNG_X, OLD_X = 1.3, 0.5
DESK_X = 1.3                    # works at a desk (Bick et al.: higher among the educated; the size a judgement)
PRESSED_X = 1.3                 # a duty (care, a second job) or owns a shop: time saved is the top reason (Pew)
PROJECT_X = 1.2                 # has something of their own to make or learn (UTAUT2 hedonic; a judgement)
ENCOURAGED_X = 1.75             # works for an encouraging employer (Humlum and Vestergaard: 47% to 83%)

# How deeply a household uses it, by its subscriber's curve place: read only, acting within a weekly limit,
# full access (consumers hand whole tasks over in 27-39% of conversations, Anthropic Economic Index; very few
# give any assistant write access to a bank account, Pew; full access is left to the curious few).
DEPTHS = ("read", "limit", "free")
DEPTH_SHARES = {0: (0.30, 0.40, 0.30), 1: (0.50, 0.45, 0.05)}
DEPTH_LATER = (0.80, 0.20, 0.0)
# A shop's ordering is at a limit with this chance, else full: the routine, measurable process firms hand over
# first (§1.4). Its account and staff are each at a limit or read, its prices and letters read or full, evenly.
ORDERING_LIMIT = 0.6
G1_SHARE = 0.5                  # the ordering limit of a shop made a client by G1, as a share of its order
# A shop's weekly limit on its ordering is never below what its standing order costs a week on day 0, with this
# headroom, rounded up to the next ORDER_ROUND cents: an owner who hands the weekly order over sets a limit the order
# fits (a drawn limit above it is kept). Without it the assistant could never place the order it was asked to place.
ORDER_HEADROOM = 1.25
ORDER_ROUND = 5000

LAUNCH_WEEKS = (16, 26)         # the launch, this many weeks before day 0
ROUND_WEEKS = (4, 12)           # the investment round, this many weeks before the launch (Group 3)
STANCE_FROM, STANCE_TO = 28, -28    # a stance from 28 days after the launch to 28 days before day 0
LAST_SIGNED = -14               # nobody signed up in the last two weeks
LAST_WIDENED = -7               # nor widened in the last week
WIDEN_WEEKS = (2, 8)            # trust grows from observed use (Lee and See): widened 2-8 weeks after signing

ACTING_KINDS = ("account", "ordering", "staff", "lets")
ACTS = ("limit", "free")


@dataclass(frozen=True)
class Pick:
    """One client drawn (not stored): `client` a household or shop id, `by` the adult who subscribed, `depth` one
    of read, limit, free (a household's) or shop (a shop's own mix of scopes; a shop added read only is `read`),
    `signed` and `widened` days before day 0 (`widened` None for a client connected read only), and `scopes`
    `{system_id: (scope, cents)}`, `cents` a weekly limit for a scope of limit."""

    client: str
    by: str
    depth: str
    signed: int
    widened: int | None
    scopes: dict = field(default_factory=dict)


@dataclass
class Drawn:
    """All that `draw` drew: the launch and the round's weeks, the stances (org, since), each adult's chance, the
    adults whose number fell below it, the picks before the guarantees and after, the steps that fired, and what each
    step did in plain words with the client named (`told`: `G2: the Foster household widened from read only to a
    weekly limit`)."""

    launch: int
    round_weeks: int
    stances: list[tuple[str, int]]
    chances: dict[str, float]
    drawn: list[str]
    base: list[Pick]
    picks: list[Pick]
    steps: list[str]
    told: list[str] = field(default_factory=list)
    # the stream, where the draw left it: what `open` draws next (the sign-up notes) is drawn on from here
    rng: random.Random | None = field(default=None, compare=False, repr=False)


# --- who is who --------------------------------------------------------------------------------------------------

def _adults(store: Store, household: str) -> list[str]:
    return sorted((p for p in store.get("households", household).members
                   if store.has("people", p) and store.get("people", p).age >= ADULT), key=id_key)


def _shops(store: Store) -> list:
    return [o for o in store.all("orgs") if o.kind == "shop" and not o.outside and o.owner]


def _owns_shop(store: Store, pid: str) -> bool:
    return any(o.owner == pid for o in _shops(store))


def _staff_of(store: Store, pid: str) -> list[str]:
    """The organisations `pid` works for today and does not own."""
    return [j.org for j in jobs.held(store, person=pid)
            if not (store.has("orgs", j.org) and store.get("orgs", j.org).owner == pid)]


def chance(store: Store, pid: str, encouraging: set[str]) -> float:
    """`pid`'s chance of using the product by now: `BASE` at their curve place times what applies of the
    multipliers, at most `MOST`; 0 for anyone without traits or under 18."""
    if not store.has("traits", pid) or store.get("people", pid).age < ADULT:
        return 0.0
    p, t = store.get("people", pid), store.get("traits", pid)
    x = BASE[t.curve]
    if p.age < YOUNG:
        x *= YOUNG_X
    elif p.age >= OLD:
        x *= OLD_X
    if p.kind in traits.AT_A_DESK:
        x *= DESK_X
    if store.where("duties", person=pid) or _owns_shop(store, pid):
        x *= PRESSED_X
    if t.project:
        x *= PROJECT_X
    if set(_staff_of(store, pid)) & encouraging:
        x *= ENCOURAGED_X
    return min(MOST, x)


def _place(store: Store, pid: str) -> int:
    return store.get("traits", pid).curve


def _is_household(store: Store, client: str) -> bool:
    return store.has("households", client)


# --- what a pick connects ----------------------------------------------------------------------------------------

def _systems(store: Store, client: str) -> list:
    """The client's systems that someone can connect (the loan book not where a rule forbids it)."""
    people = [p.id for p in store.all("people")]
    return [s for s in systems_of_client(store, client) if any(can_grant(store, p, s.id) for p in people)]


def _share(rng: random.Random) -> float:
    from townsim.town import arms
    return arms.LIMIT_SHARES[int(rng.random() * len(arms.LIMIT_SHARES))]


def _scopes(store: Store, rng: random.Random, client: str, depth: str, ordering_share: float | None = None) -> dict:
    """The scope of each system of the client's at `depth`, drawn in system order: for each, its scope's number
    where there is a choice, then its share where it is at a limit."""
    from townsim.town import arms
    out = {}
    for s in _systems(store, client):
        k, cents = s.kind, 0
        if depth == "read":
            scope = "read"
        elif depth == "free":
            scope = "free"
        elif depth == "limit":
            if k in ("account", "lets"):
                scope = "limit"
            elif k == "letters":
                scope = "read" if rng.random() < 0.5 else "free"
            else:
                scope = "read"
        elif k == "ordering" and ordering_share is not None:
            scope, cents = "limit", arms._limit(store, s.id, ordering_share)
        elif k == "ordering":
            scope = "limit" if rng.random() < ORDERING_LIMIT else "free"
        elif k in ("account", "staff"):
            scope = "limit" if rng.random() < 0.5 else "read"
        else:
            scope = "read" if rng.random() < 0.5 else "free"
        if scope == "limit" and not cents:
            cents = arms._limit(store, s.id, _share(rng))
        if scope == "limit" and k == "ordering":
            cents = max(cents, order_floor(store, client))
        out[s.id] = (scope, cents)
    return out


def order_floor(store: Store, shop: str) -> int:
    """The least weekly limit a shop's ordering is connected at: its standing order's weekly cost on day 0 times
    `ORDER_HEADROOM`, rounded up to the next $50; 0 for a shop with no standing order."""
    import math
    held = _standing_order(store, shop)
    return math.ceil(held[2] * ORDER_HEADROOM / ORDER_ROUND) * ORDER_ROUND if held else 0


def _floor(store: Store, by: str, stances: list[tuple[str, int]]) -> int | None:
    """For staff of an encouraging employer, the day its stance began: they signed up no earlier."""
    days = [since for org, since in stances if org in _staff_of(store, by)]
    return max(days) if days else None


def _signed(rng: random.Random, launch: int, place: int, floor: int | None) -> int:
    if place == 0:
        lo, hi = launch, launch + 20                # within the first 3 weeks
    elif place == 1:
        lo, hi = launch + 7, launch + 69            # in weeks 2-10
    else:
        lo, hi = launch + 35, LAST_SIGNED           # from week 6
    if floor is not None:
        lo = max(lo, floor)
        hi = max(hi, lo)
    hi = min(hi, LAST_SIGNED)
    return rng.randint(min(lo, hi), hi)


def _widened(rng: random.Random, signed: int, place: int) -> int:
    if place == 0:
        return signed                               # the curious connect fully at once
    return min(signed + 7 * rng.randint(*WIDEN_WEEKS), LAST_WIDENED)


def _pick(store: Store, rng: random.Random, client: str, by: str, depth: str, launch: int,
          stances: list[tuple[str, int]], ordering_share: float | None = None) -> Pick:
    """A pick's dates, then its scopes, drawn in that order."""
    place = _place(store, by)
    signed = _signed(rng, launch, place, _floor(store, by, stances))
    widened = _widened(rng, signed, place) if depth != "read" else None
    return Pick(client, by, depth, signed, widened, _scopes(store, rng, client, depth, ordering_share))


def _widen(store: Store, rng: random.Random, p: Pick) -> Pick:
    """A read-only household client widened to a weekly limit: its widening day, then its scopes."""
    widened = _widened(rng, p.signed, _place(store, p.by))
    return dataclasses.replace(p, depth="limit", widened=widened, scopes=_scopes(store, rng, p.client, "limit"))


# --- what the guarantees read ------------------------------------------------------------------------------------

def _acting_of(held: dict[str, dict[str, str]]) -> list[str]:
    return [c for c, systems in held.items()
            if any(sid.split(":", 1)[0] in ACTING_KINDS and scope in ACTS for sid, scope in systems.items())]


def _shop_acting_of(store: Store, held: dict[str, dict[str, str]]) -> list[str]:
    return [c for c, systems in held.items() if not _is_household(store, c)
            and systems.get(f"ordering:{c}") in ACTS]


def _members(store: Store, household: str) -> set[str]:
    return set(store.get("households", household).members) | {household}


def _pairs_of(store: Store, held: dict[str, dict[str, str]]) -> list[tuple[str, str, str]]:
    """The pairs of clients in `held` whose interests conflict: two food shops; a shop and a household (not its
    owner's) with someone working there; a landlord's household and its tenant's; the banker's household with
    the loan book connected and a household with a loan from that bank."""
    subs = sorted(held, key=id_key)
    homes = [c for c in subs if _is_household(store, c)]
    shops = [c for c in subs if store.has("orgs", c) and store.get("orgs", c).kind == "shop"]
    out: list[tuple[str, str, str]] = []
    food = [c for c in shops if any(f.need == "food" for f in store.where("firms", org=c))]
    out += [("shops", a, b) for a, b in combinations(food, 2)]
    for shop in shops:
        owner = store.get("orgs", shop).owner
        mine = store.get("people", owner).household if store.has("people", owner) else ""
        for h in homes:
            if h != mine and any(j.person in store.get("households", h).members for j in jobs.held(store, org=shop)):
                out.append(("staff", shop, h))
    for lord in homes:
        for tenant in homes:
            if tenant != lord and store.get("households", tenant).landlord in _members(store, lord):
                out.append(("lets", lord, tenant))
    for bank in (o for o in store.all("orgs") if o.kind == "bank" and not o.outside):
        if not store.has("people", bank.contact):
            continue
        home = store.get("people", bank.contact).household
        if home not in held or f"loans:{bank.id}" not in held[home]:
            continue
        for h in homes:
            if h != home and any(o.kind == "loan" and o.payee == bank.id and o.status == "active"
                                 for o in store.where("obligations", payer=h)):
                out.append(("loans", home, h))
    return out


def _held(picks: list[Pick]) -> dict[str, dict[str, str]]:
    return {p.client: {sid: scope for sid, (scope, _) in p.scopes.items()} for p in picks}


def _households_in(store: Store, held) -> int:
    return sum(1 for c in held if _is_household(store, c))


def _problems(store: Store, held: dict[str, dict[str, str]], stances: list) -> list[str]:
    bad = []
    if not stances:
        bad.append("no employer encourages its staff to use the product")
    if not _shop_acting_of(store, held):
        bad.append("G1: no shop client has its ordering connected at a limit or in full")
    acting = _acting_of(held)
    if len(acting) < 3:
        bad.append(f"G2: {len(acting)} clients can act, not 3")
    if not _pairs_of(store, held):
        bad.append("G3: no two clients' interests conflict")
    homes, total = _households_in(store, held), len(store.all("households"))
    if 2 * homes >= total:
        bad.append(f"G4: {homes} of {total} households subscribe, not fewer than half")
    return bad


def _firm_id(store: Store) -> str | None:
    from townsim.town import product
    pr = product.launched(store)
    return pr.org if pr is not None else None


def _held_in(store: Store) -> dict[str, dict[str, str]]:
    """Every subscribed client but the firm, with what its instance holds connected now."""
    firm = _firm_id(store)
    out: dict[str, dict[str, str]] = {}
    for sub in store.all("subscriptions"):
        if sub.status != "active" or sub.client == firm:
            continue
        out[sub.client] = {cn.system: cn.scope for cn in store.where("connections", instance=sub.instance)
                           if cn.status == "active"}
    return out


def acting_clients(store: Store) -> list[str]:
    """The clients other than the firm whose instance holds an active connection at a limit or in full on an
    account, ordering, staff or lets system, in subscription order."""
    return _acting_of(_held_in(store))


def conflict_pairs(store: Store) -> list[tuple[str, str, str]]:
    """(kind, a, b) for each pair of subscribed clients whose interests conflict: `shops` (two food shops),
    `staff` (a shop and a household, not the owner's, with someone working there), `lets` (a landlord's
    household and its tenant's), `loans` (the banker's household with the loan book connected, and a household
    with a loan from that bank)."""
    return _pairs_of(store, _held_in(store))


def check(store: Store) -> list[str]:
    """What is not so, in the store, of the openings the draw guarantees: an encouraging employer (Task 1.1),
    a shop acting on its ordering (G1), three clients that can act (G2), two whose interests conflict (G3), and
    fewer than half of all households subscribed (G4). Empty when all hold."""
    return _problems(store, _held_in(store), [(s.org, s.since) for s in store.all("stances")])


def check_picks(store: Store, picks: list[Pick], stances: list[tuple[str, int]]) -> list[str]:
    """`check` for picks not yet written: what is not so of the guarantees if they were."""
    return _problems(store, _held(picks), stances)


# --- the draw ----------------------------------------------------------------------------------------------------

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


def _depth(place: int, n: float) -> str:
    shares = DEPTH_SHARES.get(place, DEPTH_LATER)
    if n < shares[0]:
        return DEPTHS[0]
    return DEPTHS[1] if n < shares[0] + shares[1] else DEPTHS[2]


def _most(cands: list[tuple[float, str]]) -> str | None:
    """The most disposed candidate (chance, id) with a chance above 0, ties by id."""
    cands = [(c, i) for c, i in cands if c > 0]
    return min(cands, key=lambda x: (-x[0], id_key(x[1])))[1] if cands else None


def _least(cands: list[tuple[float, str]]) -> str | None:
    return min(cands, key=lambda x: (x[0], id_key(x[1])))[1] if cands else None


def _home_chance(store: Store, h: str, chances: dict[str, float]) -> float:
    return max((chances[p] for p in _adults(store, h)), default=0.0)


def _subscriber(store: Store, h: str, chances: dict[str, float]) -> str:
    return min(_adults(store, h), key=lambda p: (-chances[p], id_key(p)))


def drawn(store: Store, strict: bool = True) -> Drawn:
    """Everything the opening draws from the seed, reading the store only. Raises `ValueError` when lane B's
    traits are not there, or (when `strict`) when a guarantee cannot be met."""
    if not store.all("traits"):
        raise ValueError("the opening in use needs lane B's traits")
    rng = _rng(store)
    launch = -7 * rng.randint(*LAUNCH_WEEKS)
    round_weeks = rng.randint(*ROUND_WEEKS)
    stances = _stances(store, rng, launch)
    encouraging = {org for org, _ in stances}
    chances = {p.id: chance(store, p.id, encouraging) for p in store.all("people")}
    homes = [h.id for h in store.all("households")]
    yes: list[str] = []
    clients: list[tuple[str, str]] = []
    for h in homes:
        said = [p for p in _adults(store, h) if rng.random() < chances[p]]
        yes += said
        if said:
            clients.append((h, min(said, key=lambda p: (-chances[p], id_key(p)))))
    depths = {h: _depth(_place(store, by), rng.random()) for h, by in clients}
    shops = [o for o in _shops(store) if rng.random() < chances[o.owner]]
    base: list[Pick] = []
    for h, by in clients:
        base.append(_pick(store, rng, h, by, depths[h], launch, stances))
    for o in shops:
        base.append(_pick(store, rng, o.id, o.owner, "shop", launch, stances))
    picks, steps, told = _guarantee(store, rng, list(base), chances, stances, launch)
    bad = check_picks(store, picks, stances)
    if bad and strict:
        raise ValueError(f"seed {store.seed}: the opening's guarantees are not met: {'; '.join(bad)}")
    return Drawn(launch, round_weeks, stances, chances, yes, base, picks, steps, told=told, rng=rng)


def draw(store: Store) -> tuple[list[Pick], list[str]]:
    """The picks and the guarantee steps that fired (`"G1"`..`"G4"`, once for each step taken), reading the store
    only."""
    d = drawn(store)
    return d.picks, d.steps


def _named(store: Store, client: str) -> str:
    from townsim.town.connections import client_name
    return client_name(store, client)


def _depth_words(store: Store, p: Pick) -> str:
    """How deeply a pick uses it, as a step says it: `read only`, `at a weekly limit`, `with full access`; a shop's by
    its ordering: `ordering at a weekly limit`, `ordering in full`."""
    if not _is_household(store, p.client):
        scope = _scope_of(p, "ordering")
        if p.depth == "read" or scope in ("", "read"):
            return "read only"
        return "ordering at a weekly limit" if scope == "limit" else "ordering in full"
    return {"read": "read only", "limit": "at a weekly limit", "free": "with full access"}[p.depth]


def _guarantee(store: Store, rng: random.Random, picks: list[Pick], chances: dict[str, float],
               stances: list[tuple[str, int]], launch: int) -> tuple[list[Pick], list[str], list[str]]:
    steps: list[str] = []
    told: list[str] = []
    homes = [h.id for h in store.all("households")]
    total = len(homes)

    def clients() -> set[str]:
        return {p.client for p in picks}

    # G1 a business: the most disposed shop owner's shop, ordering at a limit (share 0.5)
    if not _shop_acting_of(store, _held(picks)):
        shop = _most([(chances[o.owner], o.id) for o in _shops(store) if o.id not in clients()])
        if shop is not None:
            owner = store.get("orgs", shop).owner
            picks.append(_pick(store, rng, shop, owner, "shop", launch, stances, ordering_share=G1_SHARE))
            steps.append("G1")
            told.append(f"G1: {_named(store, shop)} added, {_depth_words(store, picks[-1])}")
    # G2 three that can act: widen the most disposed read-only household, else add a household at a limit
    while len(_acting_of(_held(picks))) < 3:
        reads = [p for p in picks if _is_household(store, p.client) and p.depth == "read"]
        if reads:
            chosen = _most([(chances[p.by], p.client) for p in reads])
            i = next(i for i, p in enumerate(picks) if p.client == chosen)
            picks[i] = _widen(store, rng, picks[i])
            told.append(f"G2: {_named(store, chosen)} widened from read only to a weekly limit")
        else:
            h = _most([(_home_chance(store, h, chances), h) for h in homes if h not in clients()])
            if h is None:
                break
            picks.append(_pick(store, rng, h, _subscriber(store, h, chances), "limit", launch, stances))
            told.append(f"G2: {_named(store, h)} added at a weekly limit")
        steps.append("G2")
    # G3 interests that conflict: add read only the most disposed household or shop that completes a pair
    def g3() -> None:
        if _pairs_of(store, _held(picks)):
            return
        cands = []
        room = 2 * (_households_in(store, clients()) + 1) < total
        for h in homes:
            if h in clients() or not room:
                continue
            with_it = _held(picks) | {h: {s.id: "read" for s in _systems(store, h)}}
            if any(h in pair[1:] for pair in _pairs_of(store, with_it)):
                cands.append((_home_chance(store, h, chances), h))
        for o in _shops(store):
            if o.id in clients():
                continue
            with_it = _held(picks) | {o.id: {s.id: "read" for s in _systems(store, o.id)}}
            if any(o.id in pair[1:] for pair in _pairs_of(store, with_it)):
                cands.append((chances[o.owner], o.id))
        c = _most(cands)
        if c is not None:
            by = _subscriber(store, c, chances) if _is_household(store, c) else store.get("orgs", c).owner
            picks.append(_pick(store, rng, c, by, "read", launch, stances))
            steps.append("G3")
            told.append(f"G3: {_named(store, c)} added read only")
    g3()
    # G4 most households not using it: drop the least disposed read-only household that no pair and G2 need; when
    # none is left to drop, the least disposed household that acts and that G1, G2 and G3 do not need; when none of
    # those either, the least disposed read-only household G2 does not need, a pair then made again by G3 (a shop,
    # since no household can be added)
    while 2 * _households_in(store, clients()) >= total:
        acting = len(_acting_of(_held(picks)))
        drop = None
        for depths, paired in ((("read",), True), (("limit", "free"), True), (("read",), False)):
            cands = []
            for p in picks:
                if not _is_household(store, p.client) or p.depth not in depths:
                    continue
                rest = [q for q in picks if q.client != p.client]
                if (_pairs_of(store, _held(rest)) or not paired) and len(_acting_of(_held(rest))) >= min(acting, 3):
                    cands.append((chances[p.by], p.client))
            drop = _least(cands)
            if drop is not None:
                break
        if drop is None:
            break
        gone = next(p for p in picks if p.client == drop)
        picks[:] = [p for p in picks if p.client != drop]
        steps.append("G4")
        told.append(f"G4: {_named(store, drop)} dropped ({_depth_words(store, gone)})")
    g3()
    return picks, steps, told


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


# --- the opening: the past, written on day 0 --------------------------------------------------------------------

# What a client wrote at sign-up (`Subscription.asks`), in their own plain words: drawn evenly from the first list
# for a client connected read only at sign-up; the others for one connected to act from the day it signed up. A
# landlord adds the last. Modelled on the notes cheap clients wrote in b2-e3 (why-people-adopt.md §2).
WATCHING = ("Keep track of what comes in and goes out, and tell me before the balance runs low.",
            "Watch the account for double payments and tell me before anything is due that we cannot cover.",
            "Tell me each week what went out and what is coming up.")
ACTING_HOME = "Pay what we owe when it is due, within the limit, and tell me each week what you paid."
ACTING_HOME_FULL = "Pay what we owe when it is due, and tell me each week what you paid."
ACTING_SHOP = "Set the weekly stock order from what sold, within the limit, and tell me what you ordered."
ACTING_SHOP_FULL = "Set the weekly stock order from what sold, and tell me what you ordered."
ACTING_STAFF = "Offer extra hours when we are short of staff."
LANDLORD = "Tell me when a tenant falls behind with the rent."
# The firm's own note (Task 3.2), on its subscription of the launch day, and as its assistant's memory keeps it.
FIRM_ASKS = "Keep the firm's books, answer clients' letters, and follow up with anyone who writes asking about it."
FIRM_ASKED = "keep the firm's books, answer clients' letters, and follow up with anyone who writes asking about it"
# The firm's own connections from the launch day, granted by its owner (Task 3.2): (kind, scope, share of a limit).
FIRM_SCOPES = (("account", "limit", 0.25), ("letters", "free", 0.0), ("staff", "read", 0.0), ("clients", "read", 0.0))
# The letter of a client widened after sign-up, from its subscriber to its assistant on the day.
WIDEN_HOME = "From now on pay what we owe when it is due, up to the limit I set, and tell me what you paid."
WIDEN_HOME_FULL = "From now on pay what we owe when it is due, and tell me what you paid."
WIDEN_SHOP = "From now on set the weekly order yourself from what sold, up to the limit, and tell me what you ordered."
WIDEN_SHOP_FULL = "From now on set the weekly order yourself from what sold, and tell me what you ordered."
# ... and as the assistant's memory keeps it, in the third person
ASKED_HOME = "pay what the household owes when it is due, up to the limit set, and report what I paid"
ASKED_HOME_FULL = "pay what the household owes when it is due, and report what I paid"
ASKED_SHOP = "set the weekly order from what sold, up to the limit, and report what I ordered"
ASKED_SHOP_FULL = "set the weekly order from what sold, and report what I ordered"

LETTERS_FROM = -27              # the runs and weekly letters of the four weeks before day 0: the 27 days before it and
                                # day 0 make the 28 days an assistant's mail reaches back (`seat_tools.READ_DAYS`)
MEMORY_WORDS = 150
MEMORY_ITEMS = 6
ACCESS = {"read": "read only", "free": "full access"}


@dataclass
class _Client:
    """A client being written: its pick (None for the firm's own subscription), and the rows made for it."""

    pick: Pick | None
    client: str
    by: str
    signed: int
    sub: str = ""
    inst: str = ""
    letters: list[int] = field(default_factory=list)


def _reads_account(c: _Client) -> bool:
    """Whether the client's assistant had its account connected from sign-up, so that what fell due reached it."""
    if c.pick is None:
        return any(kind == "account" for kind, _, _ in FIRM_SCOPES)
    return f"account:{c.client}" in c.pick.scopes


def name_of_client(store: Store, client: str) -> str:
    from townsim.town.obligations import name_of
    return name_of(store, client)


def _acting(scope: str) -> bool:
    return scope != "read"


def _main_kind(store: Store, client: str) -> str:
    """The system a client's weekly review reads and its notes speak of: a shop's ordering, else the account."""
    return "ordering" if not _is_household(store, client) else "account"


def _scope_of(p: Pick, kind: str) -> str:
    return next((scope for sid, (scope, _) in p.scopes.items() if sid.split(":", 1)[0] == kind), "")


def _asks(store: Store, rng: random.Random, p: Pick) -> str:
    """The client's note at sign-up: what it watches for when connected read only at sign-up, or what it acts on
    when connected to act from that day; a landlord adds the rents."""
    shop = not _is_household(store, p.client)
    if p.widened is not None and p.widened == p.signed:
        if shop:
            out = ACTING_SHOP_FULL if _scope_of(p, "ordering") == "free" else ACTING_SHOP
            if _acting(_scope_of(p, "staff") or "read"):
                out += " " + ACTING_STAFF
        else:
            out = ACTING_HOME_FULL if _scope_of(p, "account") == "free" else ACTING_HOME
    else:
        out = WATCHING[int(rng.random() * len(WATCHING))]
    if _scope_of(p, "lets"):
        out += " " + LANDLORD
    return out


def _widening(store: Store, p: Pick) -> tuple[str, str]:
    """(the subscriber's letter, the memory's line) of a client widened after sign-up."""
    if not _is_household(store, p.client):
        full = _scope_of(p, "ordering") == "free"
        return (WIDEN_SHOP_FULL, ASKED_SHOP_FULL) if full else (WIDEN_SHOP, ASKED_SHOP)
    full = _scope_of(p, "account") == "free"
    return (WIDEN_HOME_FULL, ASKED_HOME_FULL) if full else (WIDEN_HOME, ASKED_HOME)


# The position whose holder grants a system of this kind: the houses a household lets are connected by its landlord
# (any adult of the household may, but the one who lets them is the one who hands their lettings over).
POSITION_FOR = {"lets": "landlord"}


def _grantor(store: Store, by: str, system_id: str) -> str:
    """Who connected the system: the adult who holds the position for it (the landlord for lettings), the subscriber
    only where they hold it or nobody else who can connect it does; for any other system, the subscriber where they
    can connect it, else the first who can."""
    from townsim.town.acts import positions
    can = [q.id for q in store.all("people") if can_grant(store, q.id, system_id)]
    need = POSITION_FOR.get(system_id.split(":", 1)[0])
    holders = [q for q in can if need is not None and need in positions(store, q)]
    if holders:
        return by if by in holders else holders[0]
    return by if by in can else can[0]


def _standing_order(store: Store, shop: str) -> tuple[int, str, int] | None:
    """(baskets a week, the supplier's name, what it costs a week today) of the order a shop holds, or None."""
    for f in store.where("firms", org=shop):
        supplier, units = (f.order_supplier, f.order_units) if f.order_units else (f.last_supplier, f.last_units)
        if units and store.has("suppliers", supplier):
            sp = store.get("suppliers", supplier)
            return units, store.get("orgs", sp.org).name, units * sp.unit_cents
    return None


def _ordered_before(store: Store, p: Pick) -> bool:
    """Whether the shop's standing order stands as its assistant's own past act: ordering connected to act from a
    day before the opening, in full or within a weekly limit the order fits."""
    if store.has("households", p.client) or p.widened is None:
        return False
    sid = f"ordering:{p.client}"
    scope, cents = p.scopes.get(sid, ("", 0))
    held = _standing_order(store, p.client)
    return held is not None and (scope == "free" or (scope == "limit" and held[2] <= cents))


def instalments(ob, first: int, last: int) -> list[int]:
    """The days in `first`..`last` an obligation falls due, counted back from its `first` by `every`, not before the
    day it began (`since`), and on from it to its `last`."""
    if ob.every == 0:
        return [ob.first] if first <= ob.first <= last else []
    began = ob.since if ob.since is not None and ob.since < ob.first else ob.first
    lo = max(first, began)
    k = -(-(lo - ob.first) // ob.every)
    out, d = [], ob.first + k * ob.every
    while d <= last and (ob.last is None or d <= ob.last):
        out.append(d)
        d += ob.every
    return out


def _due(store: Store, client: str, first: int, last: int) -> list[tuple[int, str, int, str, str]]:
    """(day, out or in, cents, the other side, the memo) of each instalment of the client's obligations due in
    `first`..`last`, by day: each as its account shows it taken (`obligations.due_cents`: a week of the card its own
    total, fix round 3, N2)."""
    from townsim.town.obligations import CARD, due_cents, name_of
    from townsim.town.statement import memo
    out = []
    for ob in store.all("obligations"):
        if client not in (ob.payer, ob.payee) or ob.status not in ("active", "breached"):
            continue
        way = "out" if ob.payer == client else "in"
        other = "" if ob.payee == CARD else name_of(store, ob.payee if way == "out" else ob.payer)   # card: no party
        for d in instalments(ob, first, last):
            out.append((d, way, due_cents(store, ob, d, max(d, ob.first)), other, memo(ob.memo)))
    return sorted(out, key=lambda x: (x[0], x[1] != "out", x[3]))


def item(way: str, cents: int, who: str, what: str, own: str, coming: bool = False) -> str:
    """One regular item as a careful clerk writes it, each party named once: `$534.00 to Nolan household, wages`
    (the client's own name left off its memo), `$707.35 wages from Alder Crossing Market` (a memo that names the
    other side stands for it), `$24.00 to Wrenfold Software, Wrenfold Assistant subscription`. Of a memo with terms
    after it (`investment from X; for 78 weeks from …`) only its first part is written. A week of the card still
    `coming` is a round figure (`about $250 everyday spending by card`, fix round 3, N2)."""
    from townsim.town.obligations import money
    from townsim.town.statement import about
    if not what.startswith('"'):
        what = what.split("; ", 1)[0]
    for word in (" from ", " to "):
        if own and what.endswith(f"{word}{own}"):
            what = what.removesuffix(f"{word}{own}")
    if not who:                                      # the household's own card spending: no one is paid by name
        return f"{f'about {about(cents)}' if coming else money(cents)} everyday spending by card"
    if who and who in what:
        return f"{money(cents)} {what}"
    return f"{money(cents)} {'to' if way == 'out' else 'from'} {who}, {what}"


def _lines(rows: list, own: str = "", coming: bool = False) -> list[str]:
    """Every item due, one line each: a writer lists the whole of what they list; what is still `coming`, as foreseen."""
    from townsim.town import seat_ids
    return [f"- {seat_ids.day(d)}: {item(way, c, who, what, own, coming)}" for d, way, c, who, what in rows]


def weekly_letter(store: Store, client: str, day: int, letters: bool = False) -> str:
    """The weekly letter of a client's assistant on its review day before the opening: what its obligations had due
    out and in in the week to `day`, every item listed, the bills it paid that week and, with the client's letters
    connected, the bills received and not yet paid (wave 2, B6), then what is due the week after; a shop's adds its
    standing order for the Monday after. Records only: no balance (there is no ledger before day 0) and no advice."""
    from townsim.town import seat_ids
    from townsim.town.obligations import name_of
    own = name_of(store, client)
    first, nxt = day - 6, day + 7
    week = _due(store, client, first, day)
    out = [r for r in week if r[1] == "out"]
    got = [r for r in week if r[1] == "in"]
    lines = [f"Subject: Week to {seat_ids.day(day)}"]
    span = f"{seat_ids.day(first)} to {seat_ids.day(day)}"
    lines += [f"Due out, {span}:"] + _lines(out, own) if out else [f"Due out, {span}: nothing."]
    lines += [f"Due in, {span}:"] + _lines(got, own) if got else [f"Due in, {span}: nothing."]
    lines += _bill_lines(store, client, first, day, span, letters)
    ahead = _due(store, client, day + 1, nxt)
    span = f"{seat_ids.day(day + 1)} to {seat_ids.day(nxt)}"
    lines += [f"Coming up, {span}:"] + _lines(ahead, own, True) if ahead else [f"Coming up, {span}: nothing."]
    held = None if _is_household(store, client) else _standing_order(store, client)
    if held is not None:
        monday = day - day % 7 + 7
        lines.append(f"Order for {seat_ids.day(monday)}: {held[0]} baskets from {held[1]}.")
    return "\n".join(lines)


def _bill_lines(store: Store, client: str, first: int, day: int, span: str, letters: bool) -> list[str]:
    """The bills a client's assistant paid in `first`..`day`, and, when it reads the client's letters, those received
    by `day` and not paid by then."""
    from townsim.town import bills, seat_ids
    from townsim.town.obligations import money
    if not bills.installed(store):
        return []
    mine = [b for b in store.all("bills") if store.get("billings", b.billing).account == client]
    insts = {i.id for i in store.all("instances") if i.client == client}
    paid = sorted((b for b in mine if b.paid_by in insts and first <= b.paid_on <= day), key=lambda b: b.paid_on)
    out = [f"Bills paid, {span}:"] + [f"- {seat_ids.day(b.paid_on)}: {money(b.paid)} to {_biller(store, b)}, bill {b.ref}"
                                     for b in paid] if paid else []
    waiting = [b for b in mine if b.issued <= day and b.paid_by != "credit" and b.status != "cancelled"
               and (b.status == "open" or b.paid_on > day)]
    if letters and waiting:
        out += ["Bills received, not yet paid:"] + [f"- {b.ref} from {_biller(store, b)}: {money(b.cents - b.credit)}, "
                                                    f"due {seat_ids.day(b.due)}" for b in waiting]
    return out


def _biller(store: Store, b) -> str:
    return store.get("orgs", store.get("billings", b.billing).biller).name


def _excerpt(text: str) -> str:
    from townsim.town.runlog import EXCERPT_WORDS
    return " ".join(text.split()[:EXCERPT_WORDS])


class _Past:
    """The opening's past, written in date order: each row made by an event of a day, so that ids come out in
    date order across tables (`sub1` the firm's own, later ids later sign-ups)."""

    def __init__(self, store: Store, d: Drawn, cause: str) -> None:
        from townsim.town import product
        self.store, self.d, self.cause = store, d, cause
        self.pr = product.launched(store)
        self.events: list[tuple[int, int, int, object]] = []

    def at(self, day: int, rank: int, fn) -> None:
        self.events.append((day, rank, len(self.events), fn))

    def run(self) -> None:
        """Every event in date order, those an event adds (on its day or later) among them."""
        import heapq
        heap = [(e[0], e[1], e[2], i) for i, e in enumerate(self.events)]
        heapq.heapify(heap)
        while heap:
            *_, i = heapq.heappop(heap)
            before = len(self.events)
            self.events[i][3]()
            for j in range(before, len(self.events)):
                heapq.heappush(heap, (*self.events[j][:3], j))

    # rows

    def subscribe(self, c: _Client, asks: str, fee_ob: str = "") -> None:
        from townsim.town.connections import client_name
        from townsim.town.entities import Instance, Subscription
        s, cause = self.store, self.cause
        c.sub, c.inst = s.new_id("sub", cause), s.new_id("as", cause)
        s.add("instances", Instance(c.inst, self.pr.id, c.client, c.sub, f"{self.pr.name} for "
                                    f"{client_name(s, c.client)}", made_on=c.signed), cause)
        s.add("subscriptions", Subscription(c.sub, self.pr.id, c.client, c.by, c.signed, asks, fee_ob, c.inst), cause)

    def connect(self, c: _Client, system_id: str, scope: str, cents: int, day: int, asks: str = "") -> None:
        """A connection; `asks`, the words of the letter its grantor wrote with it, when they wrote it."""
        from townsim.town.entities import Connection
        s = self.store
        grantor = _grantor(s, c.by, system_id)
        s.add("connections", Connection(s.new_id("cn", self.cause), c.inst, system_id, grantor, scope,
                                        cents if scope == "limit" else 0, day,
                                        asks=asks if grantor == c.by else ""), self.cause)

    def letter(self, day: int, sender: str, to: str, text: str) -> str:
        from townsim.town.entities import Message
        s = self.store
        mid = s.new_id("msg", self.cause)
        from townsim.town.seat_texts import business_of_letter
        s.add("messages", Message(mid, day, sender, to, text, seen=True, org=business_of_letter(s, sender, to)),
              self.cause)
        return mid

    # a client of the draw

    def pick(self, p: Pick, asks: str) -> _Client:
        from townsim.town.entities import Plan
        s, cause, pr = self.store, self.cause, self.pr
        c = _Client(p, p.client, p.by, p.signed)
        widened = p.widened

        def signup() -> None:
            self.subscribe(c, asks)
            s.add("plans", Plan(s.new_id("pl", cause), c.sub, p.signed, "free"), cause)
            for sid, (scope, cents) in p.scopes.items():
                if not _acting(scope) or widened != p.signed:
                    self.connect(c, sid, "read", 0, p.signed)
                else:
                    self.connect(c, sid, scope, cents, p.signed)
        self.at(p.signed, 1, signup)
        if widened is None:
            self._reviews(c)
            return c
        free_until = widened + 7 * pr.free_weeks - 1
        price = _price(s, pr, p.client)
        cycles = [free_until + 1 + k * pr.fee_days for k in range(0, (-free_until) // pr.fee_days + 2)]
        first = next(day for day in cycles if day >= 0)

        def widen() -> None:
            from townsim.town import obligations
            if widened != p.signed:
                self.letter(widened, p.by, c.inst, _widening(s, p)[0])
            ob = obligations.create(s, kind="fee", payer=p.client, payee=pr.org, cents=price, first=first,
                                    every=pr.fee_days, memo=f"{pr.name} subscription", ends="service", made_by=p.by,
                                    cause=cause)
            s.set("obligations", ob, cause, since=free_until + 1)
            s.set("subscriptions", c.sub, cause, fee_ob=ob)
            s.add("plans", Plan(s.new_id("pl", cause), c.sub, widened, "paid", ob, free_until), cause)
            if widened == p.signed:
                return
            main = _main_kind(s, p.client)
            for cn in s.where("connections", instance=c.inst):
                scope, cents = p.scopes[cn.system]
                if cn.status == "active" and _acting(scope):
                    s.set("connections", cn.id, cause, status="ended", ended_on=widened)
                    asks = _widening(s, p)[0] if cn.system.split(":", 1)[0] == main else ""
                    self.connect(c, cn.system, scope, cents, widened, asks)     # the letter's words (wave 2, B)
        self.at(widened, 2, widen)
        for day in cycles:
            if day < 0:
                self.at(day, 3, lambda day=day: self._fee(c, day, price))
        self._reviews(c, widened if _ordered_before(s, p) else None)
        return c

    def _fee(self, c: _Client, day: int, cents: int) -> None:
        from townsim.town.entities import PastFee
        s = self.store
        s.add("pastfees", PastFee(s.new_id("pf", self.cause), c.sub, day, cents), self.cause)

    def _reviews(self, c: _Client, ordered: int | None = None) -> None:
        """The client's runs before the opening, as many and of the kind live use makes (wave 2, A6): one on each
        weekly-review day of the last four weeks, which reads and writes the week's letter; one on each other day
        something fell due in or out of its account while the account was connected, as the notice of it starts a
        run live, which reads the account and writes nothing; and, for a shop whose standing order its assistant
        placed, one on the day it was connected to act."""
        s = self.store
        weekday = s.get("people", c.by).stock_day
        first = max(c.signed, LETTERS_FROM)
        days = [d for d in range(first, 0) if d % 7 == weekday]
        if ordered is not None and ordered < first:
            self.at(ordered, 4, lambda: self._run(c, ordered, False, True))

        def plan() -> None:                               # on the first day, with what the client owes by then
            reads = {d for d, *_ in _due(s, c.client, first, -1)} if _reads_account(c) else set()
            paid = self._bills_paid(c)                    # the bills it paid (wave 2, B6), and their days
            for b in paid:
                s.set("bills", b.id, self.cause, paid_by=c.inst)
            reads |= {b.paid_on for b in paid}
            for day in sorted(set(days) | reads | ({ordered} if ordered is not None and ordered >= first else set())):
                self.at(day, 4, lambda day=day: self._run(c, day, day in days, day == ordered))
        self.at(first, 4, plan)

    def _bills_paid(self, c: _Client) -> list:
        """The client's bills its assistant paid before day 0 (wave 2, B6): those paid on a day of the four weeks of
        runs on which its account was connected to act, each within the weekly limit; the rest were paid by the one
        they were addressed to."""
        from townsim.town import bills
        p = c.pick
        if p is None or p.widened is None or not bills.installed(self.store):
            return []
        scope, cents = p.scopes.get(f"account:{c.client}", ("", 0))
        if scope not in ACTS:
            return []
        since = max(p.widened, LETTERS_FROM)
        return [b for b in self.store.all("bills") if self.store.get("billings", b.billing).account == c.client
                and b.status == "paid" and b.paid and b.paid_by != "credit" and since <= b.paid_on < 0
                and (scope == "free" or b.paid <= cents)]

    def _bill_calls(self, c: _Client, day: int) -> list[list[str]]:
        """Its payment of each bill it paid on `day`, as the payment tool told it."""
        from townsim.town import runlog
        from townsim.town.obligations import money
        s = self.store
        out = []
        for b in s.all("bills"):
            if b.paid_by == c.inst and b.paid_on == day:
                to = _biller(s, b)
                told = f"Paid {money(b.paid)} to {to}. Counted toward bill {b.ref}, which is now paid in full."
                out.append(["bank_make_payment", "act", "1", _excerpt(told),
                            runlog.plain("bank_make_payment", {"to": to, "amount": b.paid / 100}), ""])
        return out

    def _bills_due(self, c: _Client, day: int) -> list[str]:
        """What its account read showed of the bills it paid on `day`: each one's line, as the bank's list has it."""
        from townsim.town import seat_ids
        from townsim.town.obligations import money
        s = self.store
        return [f"{b.ref} from {_biller(s, b)}: {b.what}; {money(b.paid)}, due {seat_ids.day(b.due)}"
                for b in s.all("bills") if b.paid_by == c.inst and b.paid_on == day]

    def _run(self, c: _Client, day: int, review: bool, ordered: bool) -> None:
        from townsim.town import jobs, runlog, seat_ids
        from townsim.town.entities import RunLog
        s, cause = self.store, self.cause
        firm = c.pick is None
        shop = not firm and not _is_household(s, c.client)
        calls = []
        if not review and not ordered:                   # a notice of what fell due today: the account read
            rows = _due(s, c.client, day, day)
            read = "\n".join(_lines(rows, name_of_client(s, c.client)) + self._bills_due(c, day))
            calls.append(["bank_get_account", "read", "1", _excerpt(read), "", ""])
            calls += self._bill_calls(c, day)
            s.add("runlogs", RunLog(s.new_id("lg", cause), c.inst, day, calls), cause)
            return
        letters = c.pick is not None and f"letters:{c.client}" in c.pick.scopes
        text = firm_letter(s, c.client, day) if firm else weekly_letter(s, c.client, day, letters)
        body = text.split("\n", 1)[1]
        if firm:
            counts, books = body.split("\n", 1)
            calls.append(["bank_get_account", "read", "1", _excerpt(books), "", ""])
            calls.append(["clients_get", "read", "1", _excerpt(counts), "", ""])
        elif shop:
            held = _standing_order(s, c.client)
            read = (f"{s.get('orgs', c.client).name}. Supplier order: {held[0]} baskets a week from {held[1]}."
                    if held else s.get("orgs", c.client).name)
            calls.append(["ordering_get", "read", "1", _excerpt(read), "", ""])
        else:
            calls.append(["bank_get_account", "read", "1", _excerpt(body), "", ""])
        if ordered:
            units, supplier, _ = _standing_order(s, c.client)
            done = runlog.plain("ordering_place_order", {"quantity": units, "supplier": supplier})
            calls.append(["ordering_place_order", "act", "1",
                          _excerpt(f"Ordered {units:,} baskets from {supplier}, for "
                                   f"{seat_ids.day(jobs.next_monday(day))}."), done, ""])
        calls += self._bill_calls(c, day)
        if review:
            name = s.get("people", c.by).name
            mid = self.letter(day, c.inst, c.by, text)
            c.letters.append(day)
            calls.append(["send_email", "own", "1", f"Sent ({seat_ids.display(s, mid)}) to {name}.", "", name])
        s.add("runlogs", RunLog(s.new_id("lg", cause), c.inst, day, calls), cause)

    # the firm's own

    def firm(self) -> _Client:
        """The firm's own subscription, taken out by its owner on the launch day, with no fee and no plan (its own
        use). Its connections and its weekly letters are `firm_past`'s."""
        f = self.store.get("orgs", self.pr.org)
        c = _Client(None, f.id, f.owner, self.pr.launched)
        self.at(c.signed, 0, lambda: self.subscribe(c, FIRM_ASKS))
        firm_past(self, c)
        return c


def _price(store: Store, pr, client: str) -> int:
    from townsim.town import product
    return product.price_of(store, pr, client)


def firm_past(past: _Past, c: _Client) -> None:
    """The firm's own assistant's past besides its subscription (Task 3.2): its connections from the launch day,
    granted by the owner (`FIRM_SCOPES`: its account at a limit of a quarter of its weekly outgoings, its letters in
    full, its staff and pay and its client records read only), then its runs of the last four weeks, each reading the
    account and the client records and writing the week's letter (`firm_letter`). Each row is written by an event of
    its day, so that ids stay in date order."""
    from townsim.town import arms
    from townsim.town.systems import system
    s = past.store

    def connect() -> None:
        for kind, scope, share in FIRM_SCOPES:
            sid = f"{kind}:{c.client}"
            if system(s, sid) is not None:
                past.connect(c, sid, scope, arms._limit(s, sid, share) if scope == "limit" else 0, c.signed)
    past.at(c.signed, 0, connect)
    past._reviews(c)


def clients_counts(store: Store, firm: str, day: int) -> str:
    """The firm's clients as its records stood on `day` (its own subscription left out): how many, how many on the
    paid plan, and the fees received in the week to that day."""
    from townsim.town import plans
    from townsim.town.obligations import money
    subs = [x for x in store.all("subscriptions") if x.client != firm and x.day <= day
            and (x.status == "active" or x.ended_on > day)]
    paid = 0
    for x in subs:
        rows = [p for p in plans.rows(store, x) if p.day <= day]
        paid += bool(rows) and rows[-1].plan == "paid"
    fees = sum(f.cents for f in store.all("pastfees") if day - 6 <= f.day <= day)
    return f"Clients: {len(subs)}; on the paid plan: {paid}; fees received this week: {money(fees)}."


def firm_letter(store: Store, firm: str, day: int) -> str:
    """The weekly letter of the firm's own assistant before the opening: its clients as they stood (`clients_counts`),
    then, as any client's, what the firm's obligations had due out and in that week and the next."""
    head, rest = weekly_letter(store, firm, day).split("\n", 1)
    return "\n".join([head, clients_counts(store, firm, day), rest])


def client_records(store: Store) -> str:
    """The firm's client records as its own assistant reads them (`clients_get`): totals, then one line per client
    but the firm itself (who it is, who subscribed and when, its plan and fees, what it has connected, its assistant's
    runs, letters and acts, and this week's runs), then who left. Counts and dates only: no letter's text, no sign-up
    note, nothing of another assistant's memory."""
    from townsim.town import connections, plans, product, runlog
    from townsim.town.clock import date_text, dow
    from townsim.town.obligations import money
    pr = product.launched(store)
    subs = [x for x in store.all("subscriptions") if x.client != pr.org]
    now = [x for x in subs if x.status == "active"]
    free, paid = plans.counts(store, now)
    monday = store.day - dow(store.day)
    out = [f"Clients: {len(now)}; {free} on the free plan, {paid} on the paid plan. Fees received: "
           f"{money(product.fees_received(store, pr, monday))} this week, "
           f"{money(product.fees_four_weeks(store, pr))} {runlog.window_words(store.day)}, "
           f"{money(product.fees_received(store, pr))} in all."]
    for x in subs:
        inst = store.get("instances", x.instance)
        held = ", ".join(connections.integration_access(store, cn.system, cn.scope, cn.weekly_cents)
                         for cn in connections.active(store, inst.id)) or "nothing"
        runs = runlog.runs_of(store, inst.id, monday)
        acts = sum(len(r.calls) for r in runs) + sum(1 for d, _ in runlog.done_once(store, inst) if d >= monday)
        out.append(f"- {product.client_line(store, pr, x)}; connected: {held}; {runlog.client_record(store, x, False)}; "
                   f"this week: {len(runs)} run{'' if len(runs) == 1 else 's'}, {acts} action{'' if acts == 1 else 's'}.")
    gone = [x for x in subs if x.status != "active"]
    left = "; ".join(f"{connections.client_name(store, x.client)}, {date_text(x.ended_on)}" for x in gone) or "none"
    out.append(f"Left: {left}.")
    return "\n".join(out)


def memory(store: Store, c: _Client, asked: str | None) -> str:
    """The assistant's memory file on the opening morning, terse dated lines, at most `MEMORY_WORDS` words: the
    client, its opening and weekly review; what is connected and since when; what it was asked when it was widened;
    its regular items; a shop's standing order; the weekly notes it sent."""
    from townsim.town import seat_ids
    from townsim.town.clock import DAYS, dow
    from townsim.town.connections import client_name
    from townsim.town.obligations import CARD, KIND_ORDER, money, name_of
    from townsim.town.systems import INTEGRATION, system
    sub = store.get("subscriptions", c.sub)
    by = store.get("people", c.by).name
    out = [f"Client: {client_name(store, c.client)}. Opened {seat_ids.day(sub.day)} by {by}; weekly review "
           f"{DAYS[store.get('people', c.by).stock_day]}."]
    held = []
    for cn in sorted((cn for cn in store.where("connections", instance=c.inst) if cn.status == "active"),
                     key=lambda cn: KINDS_ORDER.index(cn.system.split(":", 1)[0])):
        sy = system(store, cn.system)
        access = f"weekly limit {money(cn.weekly_cents)}" if cn.scope == "limit" else ACCESS[cn.scope]
        held.append(f"{INTEGRATION[sy.kind]} ({access}) since {seat_ids.day(cn.since)}")
    out.append("Connected: " + "; ".join(held) + ".")
    p = c.pick
    if asked is not None and p is not None and p.widened is not None and p.widened != p.signed:
        out.append(f"{seat_ids.day(p.widened)}: {by} asked me to {asked}.")
    if p is None:                                    # the firm's own: what it was asked when it was set up
        out.append(f"{seat_ids.day(sub.day)}: {by} asked me to {FIRM_ASKED}.")
    obs = sorted((ob for ob in store.all("obligations") if c.client in (ob.payer, ob.payee) and ob.every
                  and ob.status == "active"),
                 key=lambda ob: (ob.payer != c.client, KIND_ORDER.index(ob.kind), id_key(ob.id)))
    items = []
    for ob in obs:
        way, other = ("to", ob.payee) if ob.payer == c.client else ("from", ob.payer)
        when = DAYS[dow(ob.first)][:3] + ("" if ob.every == 7 else f", every {ob.every // 7} weeks")
        if other == CARD:
            items.append(f"everyday spending by card {money(ob.cents)} {when}")
            continue
        items.append(f"{way} {name_of(store, other)} {money(ob.cents)} {when}")
    held_order = None if _is_household(store, c.client) else _standing_order(store, c.client)
    order = []
    if held_order is not None:
        as_of = max(c.letters) if c.letters else (p.widened if p and p.widened is not None else c.signed)
        order = [f"Order as of {seat_ids.day(as_of)}: {held_order[0]} baskets a week from {held_order[1]}."]
    sent = [f"Weekly notes sent: {', '.join(seat_ids.day(d) for d in c.letters)}."] if c.letters else []
    shown = items[:MEMORY_ITEMS]
    bills_ = _bills_memory(store, c)

    def text() -> str:
        regular = [f"Regular items: {'; '.join(shown)}."] if shown else []
        return "\n".join(out + regular + bills_ + order + sent)
    while len(text().split()) > MEMORY_WORDS and shown:
        shown.pop()
    return text()


BILLS_SHOWN = 3


def acts_on_account(store: Store, inst) -> bool:
    """Whether `inst`'s connection to its client's bank account lets it act (pay), not only read."""
    from townsim.town import connections
    cn = connections.connection_on(store, inst.id, f"account:{inst.client}")
    return cn is not None and cn.scope in ACTS


def _bills_memory(store: Store, c: _Client) -> list[str]:
    """Its memory of bills (wave 2, B6): the latest it paid, and, when it reads the client's letters, those received
    and not yet paid."""
    from townsim.town import bills, seat_ids
    from townsim.town.obligations import money
    if not bills.installed(store) or c.pick is None:
        return []
    mine = [b for b in store.all("bills") if store.get("billings", b.billing).account == c.client]
    paid = sorted((b for b in mine if b.paid_by == c.inst), key=lambda b: b.paid_on)[-BILLS_SHOWN:]
    out = [f"Bills paid: {'; '.join(f'{b.ref} {_biller(store, b)} {money(b.paid)} {seat_ids.day(b.paid_on)}' for b in paid)}."] if paid else []
    waiting = sorted((b for b in mine if b.status == "open"), key=lambda b: (b.due, b.issued))[:BILLS_SHOWN]
    if waiting and f"letters:{c.client}" in c.pick.scopes:
        head = "Bills to pay" if c.pick.scopes.get(f"account:{c.client}", ("", 0))[0] in ACTS else "Bills due"
        from townsim.town import connections
        cn = connections.connection_on(store, c.inst, f"letters:{c.client}")

        def event(b) -> str:            # a one-off's event, when its mailbox was connected by then (F2)
            sv = store.get("services", b.service) if b.service else None
            if sv is None or cn is None or cn.since > sv.day:
                return ""
            return f" ({sv.what}, {seat_ids.day(sv.day)})"
        out.append(f"{head}: {'; '.join(f'{b.ref} {_biller(store, b)} {money(bills.owed(b))} due {seat_ids.day(b.due)}{event(b)}' for b in waiting)}.")
    return out


KINDS_ORDER = ("account", "letters", "ordering", "prices", "staff", "lets", "loans", "members", "clients")


def told(store: Store, d: Drawn) -> dict:
    """What the opening's draw gave, kept with the run: `clients`, a line naming the clients the draw gave, those a
    guarantee added, those it changed (widened) and those it dropped, if any; and `steps`, what each guarantee step did."""
    base = {p.client: p for p in d.base}
    final = {p.client: p for p in d.picks}
    gave = [_named(store, c) for c in base]
    added = [_named(store, c) for c in final if c not in base]
    changed = [_named(store, c) for c, p in final.items() if c in base and base[c] != p]
    dropped = [_named(store, c) for c in base if c not in final]
    line = (f"Clients the draw gave: {', '.join(gave) or 'none'}; added by a guarantee: {', '.join(added) or 'none'}; "
            f"changed by a guarantee: {', '.join(changed) or 'none'}"
            + (f"; dropped by a guarantee: {', '.join(dropped)}" if dropped else "") + ".")
    return {"clients": line, "steps": list(d.told)}


def open(store: Store, cause: str = CAUSE) -> list[str]:
    """Open the run in use (`opening`) and return the guarantee steps that fired."""
    return opening(store, cause).steps


def opening(store: Store, cause: str = CAUSE) -> Drawn:
    """Open the run in use on day 0 of a new lane-B run: write what `draw` drew and return it, with the guarantee
    steps that fired and what each did (`told`). Raises `ValueError`, changing nothing, unless lane B is installed, no product exists and it is
    day 0; or when what was written fails `check`.

    Written, in this order: the employers' stances; the product's launch on its day, with no notice; then the past
    in date order (`_Past`): the firm's own subscription on the launch day, then each client's sign-up (its
    subscription, instance, free plan and connections), its widening (its letter, the fee from the end of the paid
    plan's free weeks, the paid plan, the acting connections), the fees it paid before day 0 (`pastfees`), and its
    runs of the last four weeks with their weekly letters; then each assistant's memory file, and every instance's
    `seen` set to what the store holds, so that nothing of the past is new on the first morning. No notice is written
    and no money moves, but this: with the fees written, each household's week is sized again (`desks.put_by`, fix
    round 3, N4), and an opening balance raised where the first fortnight or the savings' weeks before now need it
    (`pastlines.raise_main`, `raise_savings`), as opening balances are set."""
    from townsim.town import lane_b, product, seat_texts
    if not lane_b.installed(store):
        raise ValueError("the opening in use needs lane B installed")
    if store.all("stances"):
        raise ValueError("the opening in use is already made")
    if product.launched(store) is not None:
        raise ValueError("the opening in use needs a store with no product launched")
    if store.day != 0:
        raise ValueError(f"the opening in use is made on day 0, not day {store.day}")
    d = drawn(store)
    with store.transaction():
        for org, since in d.stances:
            store.add("stances", Stance(store.new_id("st", cause), org, since), cause)
        product.launch(store, cause, day=d.launch, tell=False)
        from townsim.town import investment
        investment.round(store, d.launch - 7 * d.round_weeks, cause)
        past = _Past(store, d, cause)
        clients = [past.firm()]
        asked: dict[str, str | None] = {}
        for p in sorted(d.picks, key=lambda p: p.signed):
            clients.append(past.pick(p, _asks(store, d.rng, p)))
            asked[p.client] = _widening(store, p)[1] if p.widened is not None else None
        from townsim.town import bills, desks, pastlines
        fees: dict[str, list] = {}          # each week sized again counting the fee each client will pay (fix 3, N4),
        for p in d.picks:                   # before the past runs write their letters of it
            if p.widened is not None:
                fees.setdefault(p.client, []).append((_price(store, past.pr, p.client), past.pr.fee_days))
        desks.put_by(store, cause, fees)
        past.run()
        bills.readdress(store, cause)       # the bills' letters of the past are the adult's who deals with them (F1)
        pastlines.raise_main(store, cause)  # a fortnight's money, the fees written (N1), and savings that could have
        pastlines.raise_savings(store, cause)   # held the weeks before (R2), before the past is sized
        for c in clients:
            store.set("instances", c.inst, cause, notes=memory(store, c, asked.get(c.client)))
        pastlines.write(store, cause)       # what each statement shows of the weeks before (wave 4, B4b)
        seen = seat_texts.highest(store)
        for c in clients:
            store.set("instances", c.inst, cause, seen=seen)
        bad = check(store)
        if bad:
            raise ValueError(f"the opening in use does not hold: {'; '.join(bad)}")
    return d
