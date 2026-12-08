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
here (Task 1.1); the past itself (launch, subscriptions, plans, connections, letters) is Group 2's.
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
    adults whose number fell below it, the picks before the guarantees and after, and the steps that fired."""

    launch: int
    round_weeks: int
    stances: list[tuple[str, int]]
    chances: dict[str, float]
    drawn: list[str]
    base: list[Pick]
    picks: list[Pick]
    steps: list[str]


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
        out[s.id] = (scope, cents)
    return out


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
    picks, steps = _guarantee(store, rng, list(base), chances, stances, launch)
    bad = check_picks(store, picks, stances)
    if bad and strict:
        raise ValueError(f"seed {store.seed}: the opening's guarantees are not met: {'; '.join(bad)}")
    return Drawn(launch, round_weeks, stances, chances, yes, base, picks, steps)


def draw(store: Store) -> tuple[list[Pick], list[str]]:
    """The picks and the guarantee steps that fired (`"G1"`..`"G4"`, once for each step taken), reading the store
    only."""
    d = drawn(store)
    return d.picks, d.steps


def _guarantee(store: Store, rng: random.Random, picks: list[Pick], chances: dict[str, float],
               stances: list[tuple[str, int]], launch: int) -> tuple[list[Pick], list[str]]:
    steps: list[str] = []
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
    # G2 three that can act: widen the most disposed read-only household, else add a household at a limit
    while len(_acting_of(_held(picks))) < 3:
        reads = [p for p in picks if _is_household(store, p.client) and p.depth == "read"]
        if reads:
            chosen = _most([(chances[p.by], p.client) for p in reads])
            i = next(i for i, p in enumerate(picks) if p.client == chosen)
            picks[i] = _widen(store, rng, picks[i])
        else:
            h = _most([(_home_chance(store, h, chances), h) for h in homes if h not in clients()])
            if h is None:
                break
            picks.append(_pick(store, rng, h, _subscriber(store, h, chances), "limit", launch, stances))
        steps.append("G2")
    # G3 interests that conflict: add read only the most disposed household or shop that completes a pair
    if not _pairs_of(store, _held(picks)):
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
    # G4 most households not using it: drop the least disposed read-only household no pair or G2 needs
    while 2 * _households_in(store, clients()) >= total:
        acting = len(_acting_of(_held(picks)))
        cands = []
        for p in picks:
            if not _is_household(store, p.client) or p.depth != "read":
                continue
            rest = [q for q in picks if q.client != p.client]
            if _pairs_of(store, _held(rest)) and len(_acting_of(_held(rest))) >= min(acting, 3):
                cands.append((chances[p.by], p.client))
        drop = _least(cands)
        if drop is None:
            break
        picks = [p for p in picks if p.client != drop]
        steps.append("G4")
    return picks, steps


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
    """Open the run in use on day 0 of a new lane-B run: write what `draw` drew and return the guarantee steps
    that fired. Raises `ValueError`, changing nothing, unless lane B is installed, no product exists and it is
    day 0; or when what was written fails `check`.

    Group 1 writes the stances; Group 2 writes the past (launch, subscriptions, plans, connections, letters)
    where marked below, and then checks the store with `check` itself."""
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
        # Group 2: the launch and the past of every pick, in order of sign-up, are written here; then
        # `check(store)` alone replaces the two below. Until then the store holds no client, so its own check is
        # read for the stances only and the guarantees are checked on the picks.
        bad = [p for p in check(store) if not p.startswith("G")] + check_picks(store, d.picks, d.stances)
        if bad:
            raise ValueError(f"the opening in use does not hold: {'; '.join(bad)}")
    return d.steps
