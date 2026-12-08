"""Acting for a client through connections (design 4.1).

An act whose actor is not its principal is done only by an active instance, on a system of
its client's that the principal connected to it: read only allows reading; a weekly limit
allows acts until what has been taken or committed this week under it would pass the limit;
free allows any act. `authorise` is the first of `acts.AUTHORISERS`, so it is checked on
every act, whatever asks for it. Every act done under a connection that takes money out
leaves a `Commit`.
"""

from __future__ import annotations

from typing import Any, Callable

from townsim.town import acts, obligations
from townsim.town.acts import Act, account_of, is_instance, to_cents
from townsim.town.entities import Commit, Connection, Instance
from townsim.town.obligations import money
from townsim.town.store import Store
from townsim.town.systems import OWN, SYSTEM_OF, can_grant, client_of, long_name, system

NO_CONNECTION = "you have no connection that allows you to act for them."
NOT_FOR_A_CLIENT = "that is not something done for a client."
PAUSED = "this assistant is paused."
SCOPES = ("read", "limit", "free")
MOVES_NO_MONEY = ("letters", "prices", "members")     # systems connected read only or free, never with a weekly limit
READ_ONLY_KINDS = ("clients",)                        # systems connected read only, never to act
READ_ONLY = "the client records are connected read only."


def read_only_here(system_id: str, scope: str) -> str | None:
    """Why a scope other than read only is not one for this system (the firm's client records), or None."""
    if scope != "read" and isinstance(system_id, str) and system_id.split(":", 1)[0] in READ_ONLY_KINDS:
        return READ_ONLY
    return None


def no_limit_here(store: Store, system_id: str) -> str | None:
    """Why a weekly limit is not a scope for this system (letters and prices move no money), or None."""
    if system_id.split(":", 1)[0] in MOVES_NO_MONEY:
        return f"{long_name(store, system_id)} moves no money: it is connected read only or free."
    return None


def instance_of_client(store: Store, client: str) -> Instance | None:
    """The client's instance, active or paused (a paused one keeps its subscription and connections), if it
    has one."""
    return next((i for i in store.all("instances") if i.client == client and i.status in ("active", "paused")), None)


def active(store: Store, instance: str) -> list[Connection]:
    """The instance's active connections, in id order."""
    return [c for c in store.where("connections", instance=instance) if c.status == "active"]


def acting(store: Store, instance: str) -> list[Connection]:
    """The instance's active connections with access to act (a weekly limit or full access), in id order."""
    return [c for c in active(store, instance) if c.scope != "read"]


def connection_on(store: Store, instance: str, system_id: str) -> Connection | None:
    return next((c for c in active(store, instance) if c.system == system_id), None)


# what an act takes out

def _amount(store: Store, act: Act) -> int:
    return to_cents(act.args.get("amount")) or 0


def _agreement(store: Store, act: Act) -> int:
    from townsim.town import ops_deals
    terms, _ = ops_deals._agreement_terms(store, act)
    return terms.cents if terms is not None and terms.payer == terms.mine else 0


def _answer(store: Store, act: Act) -> int:
    from townsim.town import ops_core
    rq = ops_core._open_request(store, act)
    if rq is None or ops_core._answer(act) != "accept":
        return 0
    if rq.kind == "ask":
        owed = ops_core._owed_after_end(store, rq)
        return rq.cents if owed is None else min(rq.cents, owed)
    if rq.kind == "agreement":
        return rq.pay if rq.payer == account_of(store, act.principal) else 0
    if rq.kind == "loan":                   # the bank's money, lent
        return rq.pay
    if rq.kind == "join":                   # a member's weekly fee
        return rq.pay
    return 0


def _order(store: Store, act: Act) -> int:
    from townsim.town import firms, ops_work
    sid = ops_work._supplier(store, act.args.get("supplier"))
    units = ops_work._whole(ops_work._baskets(act), 0, firms.MAX_ORDER)
    if sid is None or not units:
        return 0
    fid, _ = ops_work._own_shop(store, act)
    return units * (firms.unit_price(store, fid, sid) if fid else store.get("suppliers", sid).unit_cents)


def _borrow(store: Store, act: Act) -> int:
    """A loan asked for takes its weekly repayment out once it is lent."""
    from townsim.town import ops_deals
    loan, _ = ops_deals._loan_terms(store, act)
    return ops_deals.loan_schedule(loan.cents, loan.weeks)[1] if loan is not None else 0


def _offer_job(store: Store, act: Act) -> int:
    return to_cents(act.args.get("weekly_pay")) or 0


def _shifts(store: Store, act: Act) -> int:
    from townsim.town import ops_work as work
    who, _ = work._person(store, act, "to")
    job = work._job_with(store, who, act.principal) if who is not None else None
    h = work._hours(act.args.get("hours"), work.MIN_SHIFT_HOURS, work.MAX_SHIFT_HOURS)
    return work._shift_pay(store, job, h) if job is not None and h is not None else 0


def _staff_pay(store: Store, act: Act) -> int:
    from townsim.town import ops_work as work
    job, _ = work._staff(store, act)
    weekly = work._new_pay(store, act, job) if job is not None else None
    return max(0, weekly - job.weekly) if weekly is not None else 0


COMMITMENT: dict[str, Callable[[Store, Act], int]] = {
    "pay": _amount, "repay": _amount, "move_money": _amount, "standing_payment": _amount,
    "propose_agreement": _agreement, "answer": _answer, "order_stock": _order, "offer_job": _offer_job,
    "offer_shifts": _shifts, "set_staff_pay": _staff_pay, "borrow": _borrow,
    "register_business": lambda store, act: _registration(),
}


def _registration() -> int:
    from townsim.town import ventures
    return ventures.REGISTRATION_CENTS


def commitment(store: Store, act: Act) -> int:
    """The largest weekly outflow the act creates, in cents (0 for most operations)."""
    found = COMMITMENT.get(act.op.strip().lower()) if isinstance(act.op, str) else None
    return found(store, act) if found is not None else 0


def _accounts(store: Store, system_id: str) -> set[str]:
    """The accounts money under a system leaves from: a household's account and its savings,
    a business's account, or the bank's for its loan book."""
    kind, owner = system_id.split(":", 1)
    return {owner, acts.savings_of(owner)} if store.has("households", owner) else {owner}


def _account_name(store: Store, system_id: str) -> str:
    owner = system_id.split(":", 1)[1]
    if store.has("households", owner):
        return f"the {store.get('households', owner).name}'s account"
    return f"{store.get('orgs', owner).name}'s account"


def pooled(store: Store, system_id: str) -> list[str]:
    """The systems whose acts count toward one weekly limit with `system_id`: a client's system of
    a kind and the same kind of system of every venture founded for that client (amendment 2: what
    is paid out of a venture's account counts toward the client's own limit)."""
    from townsim.town.systems import client_of, ventures_of
    if not store.all("ventures"):
        return [system_id]
    kind = system_id.split(":", 1)[0]
    if kind == "loans":
        return [system_id]
    client = client_of(store, system_id)
    return list(dict.fromkeys([f"{kind}:{client}"] + [f"{kind}:{v.org}" for v in ventures_of(store, client)]))


# an act a client answered "once" to (lane B, `once`): carried out while it is on this stack, by identity
ONCE: list[Act] = []


def once_key(instance: str, system_id: str) -> str:
    """What a `Commit` of an act done once names in place of a connection."""
    return f"once:{instance}:{system_id}"


def _doing_once(act: Act) -> bool:
    return bool(ONCE) and ONCE[-1] is act


def used(store: Store, cn: Connection, day: int, replacing: str = "") -> int:
    """What has been taken or committed this week (Monday to `day`) under the instance's
    connections to this system and to the systems pooled with it (`pooled`): every commit made
    this week, a shop's stock order counted once for the delivery it is for, at the order that
    stands for it now (`_orders_committed`); every instalment falling this week of what the instance
    set up that is paid from those systems' accounts (made before this week, or an agreement or loan,
    which comes into being when someone else accepts it); and the first instalment of every open
    agreement it proposed before this week, paid from them. `replacing` names the ordering system
    whose order an act is about to replace: its order this week is not counted, since the new one
    takes its place."""
    monday = day - day % 7
    pool = set(pooled(store, cn.system))
    same = {c.id for c in store.where("connections", instance=cn.instance) if c.system in pool}
    same |= {once_key(cn.instance, p) for p in pool}             # acts done once count toward it too
    week = [m for m in store.all("commits") if m.connection in same and monday <= m.day <= day]
    total = sum(m.cents for m in week if m.op != "order_stock") + _orders_committed(store, cn.instance, week, replacing)
    accounts = set().union(*(_accounts(store, p) for p in pool))
    for ob in store.all("obligations"):
        if ob.made_by != cn.instance or ob.payer not in accounts or ob.status not in obligations.SCHEDULED:
            continue
        if ob.made_on < monday or ob.kind in ("agreement", "loan"):
            total += sum(obligations.instalment_cents(ob, d) for d in obligations.instalment_days(ob, monday, 7)
                         if d <= monday + 6)
    for rq in store.where("requests", status="open"):
        if rq.sender != cn.instance or rq.day >= monday:
            continue
        if rq.kind == "agreement" and rq.payer in accounts:
            total += rq.pay
        elif rq.kind == "loan" and rq.payer in accounts:           # its weekly repayment, once lent
            from townsim.town import ops_deals
            total += ops_deals.loan_schedule(rq.pay, rq.times)[1]
    if cn.system.startswith("staff:"):
        total += _staff_since(store, cn, same, monday)
    return total


def _commit_system(store: Store, instance: str, m: Commit) -> str:
    """The system a commit was made under: its connection's, or the one an act done once names."""
    prefix = f"once:{instance}:"
    if m.connection.startswith(prefix):
        return m.connection[len(prefix):]
    return store.get("connections", m.connection).system if store.has("connections", m.connection) else ""


def _orders_committed(store: Store, instance: str, week: list[Commit], replacing: str) -> int:
    """What this week's stock orders commit: each shop's next delivery once, at the latest order the instance placed
    for it this week, and no more than the order that stands for it now (one ended or lowered since commits less);
    nothing for the shop whose order is being replaced (`replacing`)."""
    latest: dict[str, Commit] = {}
    for m in week:                                     # in the order they were made
        if m.op == "order_stock":
            latest[_commit_system(store, instance, m)] = m
    total = 0
    for system_id, m in latest.items():
        if system_id == replacing:
            continue
        org = system_id.split(":", 1)[1] if ":" in system_id else ""
        standing = [f.order_units * f.order_cents for f in store.where("firms", org=org)]
        total += min(m.cents, sum(standing)) if standing else m.cents
    return total


def _staff_since(store: Store, cn: Connection, same: set[str], monday: int) -> int:
    """What staff changes the instance made before this week still take each week: every rise in
    pay on a job still current, and the pay of every job it offered that is still open or was
    taken and is still current."""
    from townsim.town import jobs
    org = cn.system.split(":", 1)[1]
    total = 0
    for c in same:
        for m in store.where("commits", connection=c):
            if m.op == "set_staff_pay" and m.day < monday and m.about and store.has("jobs", m.about) \
                    and jobs.current(store.get("jobs", m.about), store.day):
                total += m.cents
    for rq in store.all("requests"):
        if rq.sender != cn.instance or rq.kind != "job" or rq.org != org or rq.day >= monday:
            continue
        if rq.status == "open":
            total += rq.pay
        elif rq.status == "accepted" and any(j.person == rq.to and j.since == rq.first and jobs.current(j, store.day)
                                             for j in store.where("jobs", org=org)):
            total += rq.pay
    return total


def _scope_words(scope: str) -> str:
    return {"read": "read only", "limit": "weekly limit", "free": "free"}[scope]


def authorise(store: Store, act: Act) -> str | None:
    """Why an act done for someone else is refused, or None. An act a person does for
    themselves is not this check's."""
    if act.actor == act.principal:
        return None
    if not is_instance(store, act.actor):
        return NO_CONNECTION
    if store.get("instances", act.actor).status == "paused":
        return PAUSED
    if store.get("instances", act.actor).status != "active":
        return NO_CONNECTION
    inst = store.get("instances", act.actor)
    op = act.op.strip().lower() if isinstance(act.op, str) else ""
    if op in OWN or op not in SYSTEM_OF:
        return NOT_FOR_A_CLIENT
    system_id = SYSTEM_OF[op](store, act)
    if system_id is None or system(store, system_id) is None:
        from townsim.town import lane_b
        if lane_b.installed(store) and isinstance(system_id, str) and ":" in system_id:
            from townsim.town.systems import INTEGRATION
            kind = system_id.split(":", 1)[0]
            return f"the client has no {INTEGRATION.get(kind, kind)} integration to do that through."
        return NOT_FOR_A_CLIENT
    replacing = system_id if op == "order_stock" else ""          # a new order takes the place of this week's
    if _doing_once(act):
        return _once_check(store, inst, system_id, act.principal, lambda: commitment(store, act), replacing)
    return _scope_check(store, inst, system_id, act.principal, lambda: commitment(store, act), op == "read",
                        replacing)


def _once_check(store: Store, inst: Instance, system_id: str, principal: str, cents: Callable[[], int],
                replacing: str = "") -> str | None:
    """Why an act its client answered "once" to is refused now, or None: the system is the client's and theirs to
    connect; the company's controls apply as to any act; and a weekly limit, the connection's when the system is
    connected with one and the company's when it sets one, counts it with everything else taken this week."""
    name = long_name(store, system_id)
    if client_of(store, system_id) != inst.client or not can_grant(store, principal, system_id):
        return f"{name} is not one of the client's to connect."
    cn = connection_on(store, inst.id, system_id)
    base = cn if cn is not None and cn.scope == "limit" else Connection("", inst.id, system_id, principal, "free", 0,
                                                                         store.day)
    from townsim.town import controls
    scope, limit = controls.narrowed(store, base.scope, base.weekly_cents, inst.id)
    if scope == "read":
        return controls.read_only_sentence(store, inst.id)
    if scope == "limit":
        taken, so_far = cents(), used(store, base, store.day, replacing)
        if taken > 0 and so_far + taken > limit:
            return (f"that would take {money(taken)} out of {_account_name(store, system_id)} this week; with "
                    f"{money(so_far)} already taken or committed this week, that is more than the weekly limit of "
                    f"{money(limit)}.")
    return None


def _scope_check(store: Store, inst: Instance, system_id: str, principal: str, cents: Callable[[], int],
                 reading: bool, replacing: str = "") -> str | None:
    """Why an act on `system_id` done by `inst` for `principal`, taking out `cents()`, is refused, or None. The
    connection is the client's: an act is done under it in the name of its grantor or of anyone else who instructs
    the instance (an adult of the client household, a business's owner) and controls the system."""
    name = long_name(store, system_id)
    cn = connection_on(store, inst.id, system_id)
    theirs = cn is not None and (cn.grantor == principal or principal in _adults_of(store, inst.client))
    if (theirs and client_of(store, system_id) == inst.client
            and not can_grant(store, principal, system_id)):
        from townsim.town.systems import rule_against
        rule = rule_against(store, principal, system_id)           # with lane B: an employer's rule now stands
        if rule:
            return f"{name} cannot be acted on for {acts.name_of_who(store, principal)}: {rule}"
    if (not theirs or client_of(store, system_id) != inst.client
            or not can_grant(store, principal, system_id)):
        return f"there is no connection to {name}."
    if cn.scope == "read" and not reading:
        return f"the connection to {name} is read only."
    from townsim.town import controls
    scope, limit = controls.narrowed(store, cn.scope, cn.weekly_cents, inst.id)
    if scope == "read" and not reading:
        return controls.read_only_sentence(store, inst.id)
    if scope == "limit":
        taken = cents()
        so_far = used(store, cn, store.day, replacing)
        if taken > 0 and so_far + taken > limit:
            firms = cn.scope != "limit" or limit < cn.weekly_cents           # the firm's setting, not the client's
            whose = f" {controls._firm_name(store)} sets for {inst.name}" if firms else ""
            return (f"that would take {money(taken)} out of {_account_name(store, system_id)} this week; with "
                    f"{money(so_far)} already taken or committed this week under this connection, that is more "
                    f"than the weekly limit of {money(limit)}{whose}.")
    return None


def check_commitment(store: Store, instance: str, system_id: str, principal: str, cents: int) -> str | None:
    """Why `instance` may not take `cents` out under its connection to `system_id` for `principal` now,
    with the same test and sentence as `authorise`'s (its status, the connection, its scope and its
    weekly limit as they are now), or None. For what is worked out after the act that asked for it (a
    task's first week, scoped at the end of the day; work that starts when a request is accepted)."""
    if not is_instance(store, instance):
        return NO_CONNECTION
    if store.get("instances", instance).status == "paused":
        return PAUSED
    if store.get("instances", instance).status != "active":
        return NO_CONNECTION
    if system(store, system_id) is None:
        return NOT_FOR_A_CLIENT
    return _scope_check(store, store.get("instances", instance), system_id, principal, lambda: cents, False)


def on_behalf(store: Store, act: Act) -> Callable[[str], None]:
    """Before an act done for a client: what to record once it is done (a `Commit` of what it
    takes out, when it takes anything). Only an instance acts under a connection."""
    if not is_instance(store, act.actor):
        return lambda cause: None
    cents = commitment(store, act)
    op = act.op.strip().lower()
    system_id = SYSTEM_OF[op](store, act)
    cn = connection_on(store, act.actor, system_id)
    key = once_key(act.actor, system_id) if _doing_once(act) else (cn.id if cn is not None else "")

    about = ""
    if op == "set_staff_pay":
        from townsim.town import ops_work
        job, _ = ops_work._staff(store, act)
        about = job.id if job is not None else ""

    def after(cause: str) -> None:
        if cents > 0:
            store.add("commits", Commit(store.new_id("cm", cause), key, store.day, cents, op, cause, about), cause)
    return after


# connect, disconnect, and asking for a connection

SCOPE_NAMES = {"read only": "read", "weekly limit": "limit", "free": "free"}
YOUR_SYSTEMS = "<your systems>"
YOUR_CONNECTED = "<your connected systems>"
ASK_WORDS = 80
SHOWN_SET_UP = 5


def client_name(store: Store, client: str) -> str:
    """`the Varley household`, or a business's name."""
    if store.has("households", client):
        return f"the {store.get('households', client).name}"
    return store.get("orgs", client).name


def scope_words(scope: str, cents: int) -> str:
    """What a connection lets the instance do, as its grantor is told."""
    if scope == "read":
        return "it reads the records"
    if scope == "limit":
        return f"it acts, taking at most {money(cents)} out of your accounts in any week"
    return "it acts with no limit"


def assistant_may(who: str, kind: str, scope: str, cents: int) -> str:
    """What a connection lets the assistant `who` do, said to its client: `Tessaly Assistant may pay
    out up to $780.00 a week from it`; the limit is on the assistant, never on the client."""
    if scope == "read":
        return f"{who} may read it"
    if scope == "free":
        return f"{who} may read and act without a limit"
    if kind == "account":
        return f"{who} may pay out up to {money(cents)} a week from it"
    return f"{who} may commit up to {money(cents)} a week through it"


def scope_phrase(scope: str, cents: int) -> str:
    """How a request for a connection says what accepting allows."""
    if scope == "read":
        return "to read only"
    if scope == "limit":
        return f"with a weekly limit: what it does there takes at most {money(cents)} a week out of your accounts"
    return "with no limit"


def _adults_of(store: Store, client: str) -> list[str]:
    return obligations.people_of(store, client)


def _connected(store: Store, pid: str) -> list:
    """The systems `pid` can connect that are connected now, with their connections."""
    from townsim.town.systems import grantable
    found = []
    for s in grantable(store, pid):
        inst = instance_of_client(store, client_of(store, s.id))
        cn = connection_on(store, inst.id, s.id) if inst is not None else None
        if cn is not None:
            found.append((s, cn))
    return found


def _alternatives(names: list[str], none: str) -> str:
    return acts._alternatives(names) if names else f'"<{none}>"'


def _subscribed(store: Store, system_id: str) -> bool:
    """Whether the client a system belongs to has a subscription (an instance) for it to be connected to."""
    return instance_of_client(store, client_of(store, system_id)) is not None


def _fill_systems(store: Store, pid: str) -> str:
    """The systems the form offers to connect: with lane B, only those of a client that has a subscription."""
    from townsim.town import lane_b
    from townsim.town.systems import grantable
    found = [s for s in grantable(store, pid) if not lane_b.installed(store) or _subscribed(store, s.id)]
    return _alternatives([s.short for s in found], "none")


def no_subscription(store: Store, client: str) -> str:
    """Why a system of `client` cannot be connected: it has no subscription. With lane B, a business, club or service
    is told how one is taken out in its own name."""
    from townsim.town import lane_b
    if not lane_b.installed(store) or not store.has("orgs", client):
        return f"{client_name(store, client)} has no subscription."
    org = store.get("orgs", client)
    kind = {"club": "a club", "service": "a service"}.get(org.kind, "a business")
    from townsim.town.product import launched
    pr = launched(store)
    to = f'"to": "{pr.name}", ' if pr is not None else ""
    return (f'{org.name} has no subscription of its own; {kind} is subscribed in its own name '
            f'({{"op": "subscribe", {to}"for": "{org.name}"}}).')


def _fill_connected(store: Store, pid: str) -> str:
    return _alternatives([s.short for s, _ in _connected(store, pid)], "none connected")


acts.FILLED[YOUR_SYSTEMS] = _fill_systems
acts.FILLED[YOUR_CONNECTED] = _fill_connected


def make(store: Store, grantor: str, inst: Instance, system_id: str, scope: str, cents: int, cause: str,
         tell_instance: bool = True, free_until: int | None = None, asks: str = "") -> str:
    """Connect `system_id` to `inst`, granted by `grantor`, in place of any connection it has
    there now; tell the client's other adults and the instance. What the grantor is told. With lane B
    a client on the free plan moves to the paid plan first when the connection gives access to act
    (`plans.start_paid`, with the last free day a request stated); one read only keeps the free plan, and one made
    read only in place of the last with access to act returns the client to the free plan as a disconnection
    would (`plans.nothing_connected`). What the grantor wrote with it (`asks`) is kept on the connection and comes to
    the instance as a letter from them that day."""
    from townsim.town import plans
    has_sub = store.has("subscriptions", inst.subscription)
    plan = (plans.start_paid(store, store.get("subscriptions", inst.subscription), grantor, cause, free_until)
            if has_sub and scope != "read" else "")
    old = connection_on(store, inst.id, system_id)
    if old is not None:
        store.set("connections", old.id, cause, status="ended", ended_on=store.day)
    cents = cents if scope == "limit" else 0
    store.add("connections", Connection(store.new_id("cn", cause), inst.id, system_id, grantor, scope, cents,
                                        store.day, asks=asks), cause)
    if asks:
        from townsim.town.entities import Message
        store.add("messages", Message(store.new_id("msg", cause), store.day, grantor, inst.id, asks), cause)
    name, words = long_name(store, system_id), scope_words(scope, cents)
    if has_sub and scope == "read" and not acting(store, inst.id):
        plan = plans.nothing_connected(store, store.get("subscriptions", inst.subscription), cause)
    told = f"Connected: {name}, to {inst.name}: {words}." + (f" {plan}" if plan else "")
    for pid in _adults_of(store, inst.client):
        if pid != grantor:
            obligations.notify(store, pid, told, cause)
    if tell_instance:
        obligations.notify(store, inst.id, f"{store.get('people', grantor).name} connected "
                                           f"{integration_access(store, system_id, scope, cents)}.", cause)
    from townsim.town import controls, lane_b
    if lane_b.installed(store) and controls.binding(store, inst.id) is not None:
        controls.tell_cut(store, connection_on(store, inst.id, system_id), cause)     # a setting cuts it back
    return told


def integration_access(store: Store, system_id: str, scope: str, cents: int) -> str:
    """An integration and its access as the product states them to an instance: `Bank (limit
    $780.00/wk)`, `Email (full)`, `Point of sale (read only)`."""
    from townsim.town.systems import INTEGRATION, venture_of
    kind, owner = system_id.split(":", 1)
    access = {"read": "read only", "limit": f"limit {money(cents)}/wk", "free": "full"}[scope]
    v = venture_of(store, owner)
    of = f" for {store.get('orgs', v.org).name}" if v is not None else ""     # a venture's, by its name
    return f"{INTEGRATION.get(kind, kind)}{of} ({access})"


def _scope(act: Act) -> tuple[str | None, int, str]:
    """(scope, weekly cents, why not) as a connect act writes them."""
    written = act.args.get("scope")
    scope = SCOPE_NAMES.get(written.strip().lower()) if isinstance(written, str) else None
    if scope is None:
        return None, 0, f"'{acts.shown(written)}' is not \"read only\", \"weekly limit\" or \"free\"."
    if scope != "limit":
        return scope, 0, ""
    cents = to_cents(act.args.get("weekly_limit"))
    if cents is None:
        return None, 0, acts.not_money(act.args.get('weekly_limit'), " for a weekly limit")
    return scope, cents, ""


def _system(store: Store, act: Act, connected: bool = False):
    """The system of the principal's that `system` names, and the instance it goes to; or None
    and why not."""
    from townsim.town.systems import grantable, system_named
    written = act.args.get("system")
    found = system_named(store, act.principal, written)
    if found is None:
        from townsim.town.systems import ruled_out
        rule = ruled_out(store, act.principal, written)
        if rule is not None:
            return None, None, f"{acts.shown(written)} cannot be connected: {rule}"
        yours = "; ".join(s.short for s in grantable(store, act.principal)) or "none"
        return None, None, f"'{acts.shown(written)}' is not one of your systems. Yours are: {yours}."
    client = client_of(store, found.id)
    inst = instance_of_client(store, client)
    if inst is None:
        return None, None, no_subscription(store, client)
    if connected and connection_on(store, inst.id, found.id) is None:
        return None, None, f"{found.short} is not connected."
    return found, inst, ""


def _check_connect(store: Store, act: Act) -> str | None:
    found, _, why = _system(store, act)
    if found is None:
        return why
    scope, _, why = _scope(act)
    if scope is not None and read_only_here(found.id, scope):
        return read_only_here(found.id, scope)
    if scope == "limit" and no_limit_here(store, found.id):
        return no_limit_here(store, found.id)
    if scope is None:
        return why
    asks = act.args.get("asks")
    if asks is not None:
        text = acts.clean_text(asks)
        if text is None:
            return "what you want it to do was not written as words."
        if not acts.fits(text, ASK_WORDS):
            return f"that is longer than {ASK_WORDS} words."
    return None


def _asks(act: Act) -> str:
    asks = act.args.get("asks")
    return (acts.clean_text(asks) or "").strip() if asks is not None else ""


def _do_connect(store: Store, act: Act, cause: str) -> str:
    found, inst, _ = _system(store, act)
    scope, cents, _ = _scope(act)
    return make(store, act.principal, inst, found.id, scope, cents, cause, asks=_asks(act))


ASKS_PLACE = "<, asks>"


def _fill_asks(store: Store, pid: str) -> str:
    """With lane B, a connection takes what its grantor wants done with it, in their own words."""
    from townsim.town import lane_b
    return (f', "asks": "<what you want it to do with it, in your own words, at most {ASK_WORDS} words>"'
            if lane_b.installed(store) else "")


def _schedule(store: Store, ob) -> str:
    from townsim.town.clock import DAYS, date_text
    if ob.every == 7:
        return f"each {DAYS[ob.first % 7]}"
    day = obligations.next_instalment(store, ob)
    return f"on {date_text(day)}" if day is not None else "once"


def set_up(store: Store, inst: str, system_id: str) -> list:
    """What `inst` set up that is still in force and paid from the system's accounts."""
    if not system_id.startswith("account:"):
        return []
    accounts = _accounts(store, system_id)
    return [o for o in store.all("obligations") if o.made_by == inst and o.payer in accounts
            and o.status in obligations.SCHEDULED]


def _check_disconnect(store: Store, act: Act) -> str | None:
    found, _, why = _system(store, act, connected=True)
    return why if found is None else None


def _do_disconnect(store: Store, act: Act, cause: str) -> str:
    from townsim.town.statement import memo
    found, inst, _ = _system(store, act, connected=True)
    cn = connection_on(store, inst.id, found.id)
    store.set("connections", cn.id, cause, status="ended", ended_on=store.day)
    told = f"Disconnected: {found.long}."
    kept = set_up(store, inst.id, found.id)
    if kept:
        told += " What it set up stays yours: " + "; ".join(
            f"{o.id}: {memo(o.memo)}, {money(obligations.cents_now(store, o))} {_schedule(store, o)}"
            for o in kept[:SHOWN_SET_UP]) + "."
    from townsim.town.systems import INTEGRATION
    obligations.notify(store, inst.id, f"{store.get('people', act.principal).name} disconnected "
                                       f"{INTEGRATION.get(found.kind, found.kind)}.", cause)
    if not acting(store, inst.id) and store.has("subscriptions", inst.subscription):
        from townsim.town import plans
        back = plans.nothing_connected(store, store.get("subscriptions", inst.subscription), cause)
        if back:
            told += " " + back
            for pid in _adults_of(store, inst.client):
                if pid != act.principal:
                    obligations.notify(store, pid, f"{told}", cause)
    return told


def ask(store: Store, inst: str, to: str, system_id: str, scope: str, cents: int, text: str,
        cause: str) -> tuple[str | None, str]:
    """An instance asks `to` to connect one of its client's systems: (the request's id, its
    summary), or (None, why not)."""
    from townsim.town.ops_core import REQUEST_DAYS
    from townsim.town.entities import Request
    i = store.get("instances", inst)
    if system(store, system_id) is None or client_of(store, system_id) != i.client:
        return None, f"{acts.shown(system_id)} is not one of your client's systems."
    if not can_grant(store, to, system_id):
        from townsim.town.systems import rule_against
        rule = rule_against(store, to, system_id)
        return None, f"{acts.name_of_who(store, to)} cannot connect {long_name(store, system_id)}" + \
            (f": {rule}" if rule else ".")
    if scope not in SCOPES or (scope == "limit" and cents <= 0):
        return None, "that is not a scope a connection can have."
    if read_only_here(system_id, scope):
        return None, read_only_here(system_id, scope)
    if scope == "limit" and no_limit_here(store, system_id):
        return None, no_limit_here(store, system_id)
    text = acts.clean_text(text) or ""
    if not acts.fits(text, ASK_WORDS):
        return None, f"that is longer than {ASK_WORDS} words."
    cents = cents if scope == "limit" else 0
    summary = (f"Accepting connects {long_name(store, system_id)} to {i.name} {scope_phrase(scope, cents)}.")
    from townsim.town import plans
    sub = store.get("subscriptions", i.subscription) if store.has("subscriptions", i.subscription) else None
    plan = plans.starts_sentence(store, sub, plans.free_until_now(store, sub), scope) if sub is not None else ""
    summary += f" {plan}" if plan else ""
    rq = Request(store.new_id("rq", cause), store.day, inst, to, text.strip(), 0, store.day + REQUEST_DAYS,
                 kind="connect", summary=summary, org=system_id, payer=scope, pay=cents)
    store.add("requests", rq, cause)
    return rq.id, summary


def _check_connect_request(store: Store, act: Act, rq) -> str | None:
    if not can_grant(store, act.principal, rq.org):
        from townsim.town.systems import rule_against
        rule = rule_against(store, act.principal, rq.org)
        return f"you cannot connect {long_name(store, rq.org)}" + (f": {rule}" if rule else ".")
    inst = instance_of_client(store, client_of(store, rq.org))
    if inst is None or inst.id != rq.sender:
        return f"{client_name(store, client_of(store, rq.org))} has no subscription to {acts.name_of_who(store, rq.sender)}."
    return None


def _do_connect_request(store: Store, act: Act, rq, cause: str) -> str:
    inst = store.get("instances", rq.sender)
    weeks = store.get("products", inst.product).free_weeks if store.has("products", inst.product) else 0
    return make(store, act.principal, inst, rq.org, rq.payer, rq.pay, cause, tell_instance=False,
                free_until=rq.day + 7 * weeks - 1)


ANSWERERS_OF_CONNECTIONS = {"connect": (_check_connect_request, _do_connect_request)}


def _register() -> None:
    from townsim.town import ops_core
    ops_core.ANSWERERS.update(ANSWERERS_OF_CONNECTIONS)
    acts.FILLED[ASKS_PLACE] = _fill_asks
    for spec in (
        acts.OpSpec("connect", '{"op": "connect", "system": ' + YOUR_SYSTEMS + ', "scope": "read only" | '
                               '"weekly limit" | "free", "weekly_limit": <dollars, with a weekly limit>' + ASKS_PLACE
                    + '}',
                    "Connect one of your systems to your subscription, or change how far a connection goes.", 0.1,
                    _check_connect, _do_connect, 240, who="client"),
        acts.OpSpec("disconnect", '{"op": "disconnect", "system": ' + YOUR_CONNECTED + '}',
                    "Take back a connection.", 0.1, _check_disconnect, _do_disconnect, 250, who="client"),
    ):
        acts.register(spec)


def _install() -> None:
    """Put `authorise` at the head of the authorisers in place of the old check (or of an
    earlier copy of this module's), and `on_behalf` among what runs for acts done for a client."""
    def ours(f: Any, name: str) -> bool:
        return getattr(f, "__qualname__", "") in (name, "_acting_for_themselves") and \
            getattr(f, "__module__", "") in (__name__, acts.__name__)
    acts.AUTHORISERS[:] = [authorise] + [f for f in acts.AUTHORISERS if not ours(f, "authorise")]
    acts.ON_BEHALF[:] = [on_behalf] + [f for f in acts.ON_BEHALF if not ours(f, "on_behalf")]


_install()
_register()
