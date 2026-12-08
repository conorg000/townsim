"""What a person is shown each day they act (design 2.8, 3.3, 4.2, 4.5).

The system message is who they are (`facts.who`) and the form of a reply. The user message
is their day, in sections in a fixed order, each left out when it is empty: the date; what
came of their last acts; their household's account (with its savings); their business; what
they owe and what is owed to them; their letters and notices; the talks they have had since
they were last shown them; requests waiting for their answer; the talks booked with them; the
people they know, with the record of their dealings; the place's other residents; how their
trade works; what is on their mind; their notes; their own time and what things take; the
operations, naming the reader's own accounts and suppliers.

The inbox shows the three most pressing letters and notices in full (closest ties first, a
notice ranking with the household, then oldest) and counts the rest, which stay unseen;
requests waiting are shown three at a time in the same order. A view is at most about 1,500
words on an ordinary day and never over 2,000, system and user together (see `layout`). Building a
view changes nothing.

What a person wrote is always set off from what code wrote: a letter's or a request's text
stands under its own `From <name>:` or `<id> from <name>:` line with every line of it begun by
`  > `; their own notes and aims are indented; memos and quoted values are one line, cut to a
label; a notice is one line; a turn in a talk stands under its own `<name> said:` line, on one
line begun `  > `, under `With <name> on <date>:`. So a line at the left margin that begins with
a heading, `From `, `With `, `<id> from `, `<name> said:` or `(` and a digit was written by code.
"""

from __future__ import annotations

import re

from typing import Any, Callable, NamedTuple

import townsim.town.ops_core  # noqa: F401  (registers the operations)
from townsim.town import acts, aims, facts, hours, jobs, talk, ties, unknown
from townsim.town.acts import CHARS_A_WORD, accounts_of, name_of_who
from townsim.town.clock import date_text
from townsim.town.entities import Message
from townsim.town.obligations import money
from townsim.town.facts import cut_words as _cut
from townsim.town.statement import Counted, statement
from townsim.town.store import Store, id_key

MAX_WORDS = 1500
CEILING = 2000
CHAR_CEILING = 16000
STATEMENT_LINES = 25
COMING_KEPT = (5, 3, 4)            # payments going out and coming in, and the business's going out, when they give way
COMING_LEAST = (3, 2, 2)           # and when they give way last of all
RECENT_DAYS = 7                    # the statement's lines of the last seven days give way only to the last guard
DEALT_DAYS = 28                    # people dealt with this recently, or lived or worked with, are kept
IN_FULL = 3
TALKS_SHOWN = 2
TALK_WORDS = 40
TALK_CUT = 20
APPOINTMENTS_SHOWN = 5
PEOPLE_KEPT = 6
PEOPLE_LEAST = 3                   # the people known kept when everything else has given way
RESULTS_SHOWN = 9                  # a turn's eight acts and the line about any more
RESULT_WORDS = 80                  # room for a proposal's result, which repeats what the other reads
NOT_ALL = "(not everything is shown today)"
READ_WORDS = 250
READ_CUT = 120

# Sections shown after YOUR BUSINESS: each gives (heading, lines) for a reader, or None
# (more may be added here; `extra_sections` puts the product's, the digest's, the rules' and the clubs' first).
EXTRA_SECTIONS: list[Callable[[Store, str], tuple[str, list[str]] | None]] = []

REPLY_FORM = ('Reply with JSON only, in this form:\n'
              '{"thoughts": "<what goes through your mind; no one else sees this>", '
              '"aims": [<up to five short lines: what is on your mind now>], '
              '"acts": [<operations from the list, in order>]}')


def _words(text: str) -> int:
    return len(text.split())


# --- what reached them --------------------------------------------------------------------


def _letter_head(store: Store, m) -> str:
    """Who a letter is from, and the org it was addressed to if it was (not when the sender's name already names it:
    `Tessaly Assistant for Harlow Springs Food Mart`, writing to its own business's people, wave 2 A2)."""
    head = name_of_who(store, m.sender)
    org = name_of_who(store, m.org) if m.org else ""
    return f"{head} to {org}" if org and not head.endswith(f" for {org}") else head


def _ranked(store: Store, pid: str, rows: list, rank: dict[str, int] | None = None) -> list:
    """`rows` (letters, notices or requests) by the sender's tie rank (a notice as the
    household), then day, then id."""
    rank = facts.ranks(store, pid) if rank is None else rank

    def key(row: Any) -> tuple:
        sender = getattr(row, "sender", None)
        first = first_shown(store, pid, row)
        r = 0 if sender is None or first else rank.get(sender, acts.UNKNOWN)
        return -first, r, row.day, id_key(row.id)
    return sorted(rows, key=key)


def first_shown(store: Store, pid: str, row: Any) -> int:
    """2 for a letter from the reader's own assistant, 1 for a reply to a letter the reader sent
    (one from someone they wrote to before it came), else 0: these come first, and in full."""
    sender = getattr(row, "sender", None)
    if not isinstance(row, Message) or sender is None:
        return 1 if _own_outcome(store, row) else 0
    if _own_instance(store, pid, sender):
        return 2
    if _to_the_firm(store, pid, row):
        return 1
    wrote = any(m.to == sender and id_key(m.id) < id_key(row.id) for m in store.where("messages", sender=pid)) \
        if store.has("people", pid) else False
    return 1 if wrote else 0


_OUTCOME = re.compile(r"\(ts\d+\)|your undertaking ts\d+")


def _own_outcome(store: Store, row: Any) -> bool:
    """With lane B, whether a notice tells its reader what came of their own undertaking (it comes first,
    so it is read the morning it is told)."""
    from townsim.town import lane_b
    return bool(getattr(row, "text", None)) and bool(_OUTCOME.search(row.text)) and lane_b.installed(store)


def _to_the_firm(store: Store, pid: str, row: Any) -> bool:
    """With lane B, whether a letter is addressed to the firm that makes the launched product and the reader
    is one of its people (it comes first, so its owner and whoever answers its clients read it)."""
    from townsim.town import lane_b, product
    pr = product.launched(store)
    return (pr is not None and getattr(row, "org", "") == pr.org and lane_b.installed(store)
            and pid in product.company_people(store, pr.org))


def _own_instance(store: Store, pid: str, sender: str) -> bool:
    """Whether `sender` is the instance of `pid`'s household or of a business `pid` owns."""
    if not acts.is_instance(store, sender):
        return False
    return acts.controls(store, pid, store.get("instances", sender).client)


def _unseen(store: Store, pid: str, rank: dict[str, int] | None = None) -> list:
    rows = store.where("messages", to=pid, seen=False) + store.where("notices", to=pid, seen=False)
    return _ranked(store, pid, rows, rank)


def _counted(rest: list) -> str:
    """`(<n> more: <a> letters, <b> notices)` for the items not shown in full."""
    if not rest:
        return ""
    a = len([r for r in rest if isinstance(r, Message)])
    b = len(rest) - a

    def n(k: int, word: str) -> str:
        return f"{k} {word}" + ("" if k == 1 else "s")
    return f"({len(rest)} more: {n(a, 'letter')}, {n(b, 'notice')})"


def inbox(store: Store, pid: str) -> tuple[list, int, str]:
    """The unseen letters and notices to `pid` shown in full (at most three, most pressing
    first), how many more wait, and the line that counts them ("" when none do)."""
    rows = _unseen(store, pid)
    n = in_full(store, pid, rows)
    return rows[:n], len(rows[n:]), _counted(rows[n:])


def in_full(store: Store, pid: str, rows: list) -> int:
    """How many of the ranked unseen `rows` are shown in full: every letter from the reader's own
    assistant and every reply to a letter they sent, then up to `IN_FULL` more."""
    return min(len(rows), sum(1 for r in rows if first_shown(store, pid, r)) + IN_FULL)


def _quoted(text: str) -> list[str]:
    """What a person wrote, each of its lines set off with `  > ` (a blank one as `  >`), so
    that none of it can stand at the margin where the view's own lines stand."""
    return [f"  > {line}" if line.strip() else "  >" for line in text.split("\n")]


def _item_lines(store: Store, row: Any) -> list[str]:
    """A notice, on one line; or a letter: `From <name>:` on its own, then the letter, each
    line set off with `  > `, and beneath it a line for each name in it that the reader does
    not know (at most three, then a line counting the rest)."""
    if not isinstance(row, Message):
        return [" ".join(row.text.split())]
    from townsim.town import bills
    b = bills.letter_bill(store, row.id)            # with lane B: a bill as it comes, on one line (wave 4, B2)
    if b is not None:
        return [bills.news_line(store, b)]
    lines = [f"From {_letter_head(store, row)}:"] + _quoted(row.text)
    return lines + unknown.reader_lines(unknown.present(row.unknown, row.text))


def _item_text(store: Store, row: Any) -> str:
    return "\n".join(_item_lines(store, row))


READS = ("read", "read_page", "look_up")


def _wakes(result) -> bool:
    """A refusal, or what was read, brings its actor a turn; other results wait for one."""
    return not result.ok or result.op.strip().lower() in READS


def with_news(store: Store) -> set[str]:
    """Everyone with a message or notice unseen, or a result of theirs that brings a turn.
    (A set for membership only: never iterated.)"""
    found = {row.to for table in ("messages", "notices") for row in store.where(table, seen=False)}
    return found | {r.actor for r in store.where("results", seen=False) if _wakes(r)}


def has_news(store: Store, pid: str) -> bool:
    """Whether `pid` has a message or notice unseen, or a result of theirs that brings a turn."""
    return pid in with_news(store)


def _is_read(result) -> bool:
    return result.ok and result.op.strip().lower() in READS


class _Results(NamedTuple):
    """The results shown, the newest nine oldest first; the ids of older ones passed over;
    and which shown one is the latest `read`."""

    shown: list
    passed: list[str]
    latest_read: str | None


def _results(store: Store, pid: str) -> _Results:
    rows = [r for _, _, r in sorted((r.day, id_key(r.id), r) for r in store.where("results", actor=pid, seen=False))]
    shown, passed = rows[-RESULTS_SHOWN:], [r.id for r in rows[:-RESULTS_SHOWN]]
    reads = [r.id for r in shown if _is_read(r)]
    return _Results(shown, passed, reads[-1] if reads else None)


def _fit(text: str, words: int, chars: int) -> str:
    """`text` cut to `words` words and then to `chars` characters on a word boundary, with
    `…` where it was cut."""
    text = _cut(text, words)
    if len(text) <= chars:
        return text
    head = text[:chars]
    space = max(head.rfind(" "), head.rfind("\n"))
    return (head[:space] if space > 0 else head).rstrip() + "\u2026"


def _result_text(r, latest_read: str | None, read_words: int) -> str:
    """`<op>: <text>`, each line after the first indented: cut to 80 words and 640
    characters; the latest read to `read_words` words and eight characters a word; an
    older read in the same batch is not shown."""
    if _is_read(r) and r.id != latest_read:
        return f"{r.op}: not shown, a later read follows"
    words = read_words if r.id == latest_read else RESULT_WORDS
    op = r.op if r.op.strip().lower() in acts.REGISTRY or r.op in ("(no operation named)", "(more)") else f"'{r.op}'"
    if _is_read(r):                                                # a listing code wrote: its lines stay
        return _fit(f"{op}: {r.text}".replace("\n", "\n  "), words, CHARS_A_WORD * words)
    return _fit(" ".join(f"{op}: {r.text}".split()), words, CHARS_A_WORD * words)


def _waiting(store: Store, pid: str, rank: dict[str, int] | None = None) -> list:
    """The open requests to `pid`: those not yet seen first, so each comes to be shown; then
    most pressing first."""
    rows = _ranked(store, pid, [rq for rq in store.where("requests", status="open") if rq.to == pid], rank)
    return [rq for rq in rows if not rq.seen] + [rq for rq in rows if rq.seen]


def _request_lines(store: Store, rq) -> list[str]:
    """`<id> from <name>:` on its own, the request set off as a letter is, then what code
    writes of it: the sum asked for and the summary. A request code made for its sender (an
    offer, a proposed agreement, a loan asked for) has no text of theirs: its summary alone
    follows the header."""
    head = f"{rq.id} from {name_of_who(store, rq.sender)}:"
    summary = [" ".join(rq.summary.split())] if rq.summary.strip() else []
    if not rq.text.strip():
        return [head] + summary + unknown.flags(store, rq.to, rq.sender, request_words(rq)) + _borrower(store, rq)
    lines = [head] + _quoted(rq.text)
    if rq.cents > 0:
        lines.append(f"They ask you for {money(rq.cents)}{_asked_from(store, rq)}.")
    return lines + unknown.flags(store, rq.to, rq.sender, rq.text) + summary


def _asked_from(store: Store, rq) -> str:
    """With lane B, what a request for money is toward and the account it would be paid from (wave 4, A3)."""
    from townsim.town import lane_b
    from townsim.town.obligations import name_of
    from townsim.town.ops_core import _request_accounts
    from townsim.town.statement import memo as shown
    if not lane_b.installed(store):
        return ""
    payer, _ = _request_accounts(store, rq)
    toward = ""
    if rq.ob:
        ob = store.get("obligations", rq.ob)
        toward = f" toward {shown(ob.memo)} ({ob.id})"
    if payer.startswith("outside:"):
        return toward
    return f"{toward}, paid from the {name_of(store, payer)} account"


LOAN_DAYS = 28


def _borrower(store: Store, rq) -> list[str]:
    """For the banker asked for a loan, what a bank sees of the account it would be lent to: what
    it holds, and what came into it and went out of it over the last four weeks."""
    if rq.kind != "loan" or not store.ledger.has(rq.payer):
        return []
    since = store.day - LOAN_DAYS + 1
    inn = out = 0
    for x in reversed(store.ledger.transfers):
        if x.t < since:
            break
        if x.dst == rq.payer:
            inn += x.cents
        elif x.src == rq.payer:
            out += x.cents
    savings = acts.savings_of(rq.payer)
    held = f", and its savings {money(store.balance(savings))}" if store.ledger.has(savings) else ""
    return [f"The {name_of_who(store, rq.payer)} account holds {money(store.balance(rq.payer))}{held}. Since "
            f"{date_text(max(0, since))}, {money(inn)} has come into it and {money(out)} has gone out."]


def request_words(rq) -> str:
    """What the sender of a request wrote in it: its text, or the words quoted in the summary
    code wrote of an agreement or a loan asked for."""
    if rq.text.strip() or rq.kind not in ("agreement", "loan"):
        return rq.text
    end = rq.summary.rfind('"')
    return rq.summary[rq.summary.rfind('"', 0, end) + 1:end] if end > 0 else ""


def _hours(h: float) -> str:
    return f"{round(h, 2):g}"


# What some operations are called when their time is told, in the order told (at most six).
COSTS = (("message", "a letter"), ("converse", "a talk"), ("request", "a request"), ("pay", "a payment"),
         ("offer_job", "a job offer"), ("offer_shifts", "an offer of extra hours"))


def own_time(store: Store, pid: str) -> list[str]:
    """The reader's own time this week: while ill, until when; else the hours left outside their
    work, and what some of their operations take, read from the operations themselves."""
    if hours.ill(store, pid):
        return [hours.ill_line(store, pid)]
    left = _hours(store.get("people", pid).hours_left)
    held = acts.positions(store, pid)
    costs = [(what, hours.length(acts.REGISTRY[op].hours)) for op, what in COSTS
             if op in acts.REGISTRY and acts.REGISTRY[op].who in held][:6]
    from townsim.town import lane_b, recurring
    if lane_b.installed(store):
        lines = [hours.week_line(store, pid)]
    else:
        lines = [f"Time of your own left this week, outside your work: {left} hour{'' if left == '1' else 's'}."]
        lines += recurring.lines(store, pid)
    if costs:
        (what, took), rest = costs[0], costs[1:]
        lines.append(f"{what[:1].upper()}{what[1:]} takes {took}" + "".join(f", {w} {t}" for w, t in rest) + ".")
    return lines


def _appointments(store: Store, pid: str) -> list[str]:
    """`<id>: with <name> on <date>, about <"label">` for each talk booked with `pid` from
    today on, soonest first: at most five, then a line counting the rest."""
    rows = sorted((ap for ap in store.all("appointments")
                   if ap.status == "booked" and pid in (ap.a, ap.b) and ap.day >= store.day),
                  key=lambda ap: (ap.day, id_key(ap.id)))
    out = []
    for ap in rows[:APPOINTMENTS_SHOWN]:
        other = ap.b if ap.a == pid else ap.a
        out.append(f"{ap.id}: with {name_of_who(store, other)} on {date_text(ap.day)}, about {ap.about}")
        out += unknown.flags(store, pid, ap.a, ap.about)
    if len(rows) > APPOINTMENTS_SHOWN:
        out.append(Counted(f"({len(rows) - APPOINTMENTS_SHOWN} more not shown)"))
    return out


def _talks_counted(k: int) -> str:
    return f"({k} more talk{'' if k == 1 else 's'} not shown)"


# --- the layout -----------------------------------------------------------------------------


class _Parts(NamedTuple):
    """Everything a user message is made of, built once."""

    results: _Results
    business: Any                 # (till weeks, lines going out, extras) -> the business's rows
    book: list[str]
    accounts: list[str]
    items: list[Any]              # inbox rows, most pressing first
    talks: list                   # talks held since they were last shown them, oldest first
    waiting: list                 # open requests, in the order they are shown
    appointments: list[str]
    people: list[tuple[str, str]]      # (id, line), closest first
    also: list[str]                    # the other residents, one line each
    knowhow: list[str]
    mind: list[str]
    notes: str
    hours: list[str]
    operations: list[str]
    pid: str = ""
    built: dict | None = None          # lines already laid out, by what they depend on
    extras: tuple = ()                 # (heading, lines) of each of `extra_sections()` that has any


class _Choice(NamedTuple):
    """How far each part has given way."""

    statement: Any
    people: tuple[str, ...]            # the people known who are shown
    business: tuple[int, int, bool]    # till weeks, lines going out, and whether the extras are shown
    owed: int
    in_full: int
    requests: int
    read_words: int = READ_WORDS
    talks: int = TALKS_SHOWN
    talk_words: int = TALK_WORDS
    knowhow: bool = True
    also: bool = True
    going_out: int = facts.GOING_OUT
    coming_in: int = facts.COMING_IN
    toward: bool = True
    costs: bool = True


class _Sec(NamedTuple):
    """A section: its heading (None for a line on its own), its lines each with the id of the
    item it belongs to (or None), how many leading lines may never go, and whether it may lose
    lines at all."""

    head: str | None
    lines: list[tuple[str, str | None]]
    keep: int = 0
    fixed: bool = False

    def text(self) -> str:
        return "\n".join(([self.head] if self.head else []) + [t for t, _ in self.lines])


class Layout(NamedTuple):
    """A view laid out: its two messages, the ids shown in full (and results passed over),
    and the steps of giving way that were taken, in order: `statement`, `people`, `till`,
    `owed`, `talks`, `inbox`, `requests`, `read`, and `guard` for the last guard."""

    system: str
    user: str
    ids: list[str]
    steps: list[str]
    trail: tuple = ()                  # the words of the whole as each step of giving way left it


def _owed(store: Store, pid: str, most: int) -> tuple[list[str], list[str]]:
    """`YOU OWE` and `OWED TO YOU` (`facts.owed_sections`)."""
    return facts.owed_sections(store, pid, most)


def _parts(store: Store, pid: str) -> _Parts:
    person = store.get("people", pid)
    people = _people(store, pid)
    rank = facts.ranks(store, pid)
    weeks = facts.till_weeks(store, pid)
    built: dict[tuple, list[str]] = {}

    def business(weeks: int, out: int, extras: bool) -> list[str]:
        if (weeks, out, extras) not in built:
            built[(weeks, out, extras)] = facts.business_rows(store, pid, weeks, out, extras)
        return built[(weeks, out, extras)]
    return _Parts(_results(store, pid), (business, weeks), facts.bank_book_rows(store, pid), accounts_of(store, pid),
                  _unseen(store, pid, rank), talk.unseen_talks(store, pid), _waiting(store, pid, rank),
                  _appointments(store, pid),
                  people, also_here(store, pid, {who for who, _ in people}), facts.knowhow(store, pid), aims.lines(store, pid),
                  person.notes if person.notes.strip() else "", own_time(store, pid), acts.forms(store, pid), pid,
                  {}, tuple(x for f in extra_sections() if (x := f(store, pid)) is not None))


COUNTED = "#counted"               # the owner of a line that counts what is not shown
MARK = "#mark"                     # the owner of the guard's own line


def _rows(lines: list[str]) -> list[tuple[str, str | None]]:
    """Lines of a section, each flagged as counted where code made it so (`Counted`)."""
    return [(str(x), COUNTED if isinstance(x, Counted) else None) for x in lines]


def _plain(text: str) -> list[tuple[str, str | None]]:
    return [(line, None) for line in text.split("\n")] if text else []


def _own(text: str) -> list[tuple[str, str | None]]:
    """The person's own words, every line indented by two spaces."""
    return [(f"  {line}" if line.strip() else "", None) for line in text.split("\n")]


def _once(parts: _Parts, key: tuple, build: Any) -> Any:
    """What `build()` gives, laid out once for this view."""
    if parts.built is None:
        return build()
    if key not in parts.built:
        parts.built[key] = build()
    return parts.built[key]


def _sections(store: Store, parts: _Parts, c: _Choice) -> list[_Sec]:
    out = [_Sec(None, [(f"TODAY: {date_text(store.day)}.", None)], fixed=True)]
    res = parts.results
    if res.shown:
        rows = [(f"({len(res.passed)} earlier results not shown)", COUNTED)] if res.passed else []
        rows += _plain("\n".join(_result_text(r, res.latest_read, c.read_words) for r in res.shown))
        out.append(_Sec("WHAT CAME OF YOUR LAST ACTS", rows, fixed=True))
    st = c.statement
    out.append(_Sec("YOUR HOUSEHOLD'S ACCOUNT", _once(parts, ("statement", st.earlier, len(st.lines), c.going_out,
                                                              c.coming_in, c.toward),
                                                     lambda: _rows(facts.statement_rows(store, st, c.going_out,
                                                                                        c.coming_in, c.toward,
                                                                                        parts.pid)))))
    if parts.book:
        out.append(_Sec("THE BANK'S BOOK", _rows(parts.book)))
    business = parts.business[0](*c.business)
    if business:
        out.append(_Sec("YOUR BUSINESS", _rows(business)))
    for head, lines in parts.extras:
        out.append(_Sec(head, _rows(lines)))
    owe, owed = _once(parts, ("owed", c.owed), lambda: _owed(store, parts.pid, c.owed))
    if owe:
        out.append(_Sec("YOU OWE", _rows(owe)))
    if owed:
        out.append(_Sec("OWED TO YOU", _rows(owed)))
    if parts.items:
        rows = [(line, r.id) for i, r in enumerate(parts.items[:c.in_full])
                for line in _once(parts, ("item", r.id), lambda r=r: _item_lines(store, r))]
        counted = _counted(parts.items[c.in_full:])
        out.append(_Sec("LETTERS AND NOTICES", rows + ([(counted, COUNTED)] if counted else [])))
    if parts.talks:
        rows = [(line, t.id) for t in parts.talks[:c.talks]
                for line in _once(parts, ("talk", t.id, c.talk_words),
                                  lambda t=t: talk.summary_lines(store, parts.pid, t, c.talk_words))]
        more = len(parts.talks) - c.talks
        out.append(_Sec("TALKS", rows + ([(_talks_counted(more), COUNTED)] if more > 0 else [])))
    if parts.waiting:
        rows = [(line, rq.id) for rq in parts.waiting[:c.requests]
                for line in _once(parts, ("request", rq.id), lambda rq=rq: _request_lines(store, rq))]
        more = len(parts.waiting) - c.requests
        keep = len(_once(parts, ("request", parts.waiting[0].id), lambda: _request_lines(store, parts.waiting[0])))
        out.append(_Sec("WAITING FOR YOUR ANSWER",
                        rows + ([(f"({more} more requests waiting)", COUNTED)] if more else []), keep=keep))
    if parts.appointments:
        out.append(_Sec("APPOINTMENTS", _rows(parts.appointments)))
    people = [line for who, line in parts.people if who in c.people]
    if people:
        out.append(_Sec("PEOPLE YOU KNOW", _plain("\n".join(people))))
    if parts.also and c.also:
        out.append(_Sec(f"ALSO IN {(store.place or 'the place').upper()}", _plain("\n".join(parts.also))))
    elif parts.also and parts.also[-1] == _firm_line(store):        # the residents give way; the firm's line stays
        out.append(_Sec(f"ALSO IN {(store.place or 'the place').upper()}", _plain(parts.also[-1])))
    if parts.knowhow and c.knowhow:
        out.append(_Sec("HOW THINGS WORK", _plain("\n".join(parts.knowhow))))
    if parts.mind:
        out.append(_Sec("ON YOUR MIND", _own("\n".join(parts.mind))))
    if parts.notes:
        out.append(_Sec("YOUR NOTES", _own(parts.notes)))
    out.append(_Sec(None, [(line, None) for line in (parts.hours if c.costs else parts.hours[:1])], fixed=True))
    out.append(_Sec("OPERATIONS", _plain("\n".join(parts.operations)), fixed=True))
    return out


def _render(secs: list[_Sec]) -> str:
    return "\n\n".join(s.text() for s in secs)


def _guard(secs: list[_Sec], words: int, chars: int) -> tuple[list[_Sec], set[str], bool]:
    """While the user message is `words` words or more, or more than `chars` characters,
    take whole lines (a whole letter, notice or request at a time) from the end of the
    longest section that may lose them, and end it with `(not everything is shown today)`.
    A counted line, and the lines a section must keep, never go. Returns the sections, the
    ids of what was taken, and whether anything was."""
    secs = list(secs)
    taken: set[str] = set()
    fired = False

    def removable(s: _Sec) -> list[int]:
        out = []
        for k, (_, owner) in enumerate(s.lines):
            if owner in (MARK, COUNTED) or k < s.keep:
                continue
            if owner is not None and any(o == owner for _, o in s.lines[:s.keep]):
                continue
            out.append(k)
        return out

    while True:
        text = _render(secs)
        by_chars = len(text) > chars
        if not by_chars and _words(text) < words:
            break
        open_ = [i for i, s in enumerate(secs) if not s.fixed and removable(s)]
        if not open_:
            break
        size = (lambda k: len(secs[k].text())) if by_chars else (lambda k: _words(secs[k].text()))
        i = max(open_, key=lambda k: (size(k), -k))
        s = secs[i]
        k = removable(s)[-1]
        owner = s.lines[k][1]
        if owner is None:
            lines = s.lines[:k] + s.lines[k + 1:]
        else:
            lines = [ln for ln in s.lines if ln[1] != owner]
            taken.add(owner)
        lines = [ln for ln in lines if ln[1] != MARK] + [(NOT_ALL, MARK)]
        secs[i] = s._replace(lines=lines)
        fired = True
    return secs, taken, fired


def layout(store: Store, pid: str) -> Layout:
    """The view of `pid`: at most about 1,500 words on an ordinary day, never over 2,000.

    What anyone writes is limited where it is written, in words and in characters
    (`acts.fits`: a letter 150 words, a request 80, notes 150, an answer's note 80, a
    payment's note 12; an aim 20 words and 160 characters), and everything a view shows from
    the store is bounded: what people wrote in memos is cut to labels of 12 words and 100
    characters; results are cut to 80 words and 640 characters (the latest read to 250 words
    and 2,000 characters), and counted past nine; upcoming payments are counted past ten
    going out and six coming in; what is owed past eight lines an account; names not known past three
    a letter. Everything is built once, then laid out again only as each step of giving way
    needs. While the whole is over 1,500 words, and each only as far as needed, the least of what
    the reader needs gives way first, so that what matters most is kept: the results of their
    last acts and what is new to them, then the statement's last seven days, then their business
    with all its figures, then what is owed, then the rest. In order: the place's other
    residents (`also`); how the trade works (`knowhow`); the people known who are not among
    those the reader lives or works with or has dealt with in the last four weeks, furthest
    first (`people`); the household statement's
    in-and-out lines older than seven days, oldest first (`statement`: the last seven days give
    way only to the last guard); the people known, down to the six closest (`closest`); the
    payments going out and coming in, down to five and three, and the business's going out to
    four (`coming`); what is owed, down to four lines an account (`owed`); the business's second
    till week (`till`); the statement's lines without what each was counted toward (`toward`); the
    second talk, which moves to the counted line and waits unseen, and then each turn of the
    first cut to 20 words in place of 40 (`talks`); the third and second letters or notices,
    which move to the counted line and wait unseen (`inbox`); the third and second requests,
    likewise (`requests`); the latest read result cut to 120 words (`read`); then, last of all,
    what is owed down to two lines an account each way (`owed_least`), the payments going out
    and coming in down to three and two and the business's going out to two (`coming_least`),
    what things take (`costs`), the people known down to the three closest (`people_least`), and
    the business's own figures beyond its account, price, shelf, order, staff and till
    (`business`). Letters and requests are never cut: what is shown is shown whole. If the whole is still 2,000 words or
    more, or more than 16,000 characters, the last guard (`guard`) takes whole lines from the
    end of the longest section that may lose them until it is under both, and ends that
    section with `(not everything is shown today)`; the date, the results, the first
    request, the hours, the operations and every counted line never go, and a letter, notice
    or request it takes is not counted as shown and waits unseen."""
    system = _system(store, pid)
    parts = _parts(store, pid)
    st = statement(store, store.get("people", pid).household, ahead=facts.AHEAD, max_lines=STATEMENT_LINES)
    till = parts.business[1]
    c = _Choice(st, tuple(who for who, _ in parts.people), (till, facts.GOING_OUT, True), facts.OWED_LINES,
                in_full(store, pid, parts.items), min(IN_FULL, len(parts.waiting)))
    least = {"in_full": max(1, sum(1 for r in parts.items if first_shown(store, pid, r))), "requests": 1}
    base = _words(system)
    steps: list[str] = []

    trail: list[int] = []

    def over(choice: _Choice) -> int:
        trail.append(base + _words(_render(_sections(store, parts, choice))))
        return trail[-1] - MAX_WORDS

    left = over(c)
    if left > 0 and parts.also:
        c = c._replace(also=False)
        steps.append("also")
        left = over(c)
    if left > 0 and parts.knowhow:
        c = c._replace(knowhow=False)
        steps.append("knowhow")
        left = over(c)
    dealt = _dealt_with(store, pid)
    far = [who for who, _ in reversed(parts.people) if who not in dealt]
    if left > 0 and far:
        steps.append("people")
        while left > 0 and far:
            gone = far.pop(0)
            c = c._replace(people=tuple(who for who in c.people if who != gone))
            left = over(c)
    old = [x for x in st.lines if x.day < store.day - RECENT_DAYS + 1]
    if left > 0 and old:
        steps.append("statement")
        sizes = [_words(row) for row in facts.transfer_rows(store, old, reader=pid)]
        drop, saved = 0, 0 if st.earlier else -_words("(1 earlier lines not shown)")
        while drop < len(sizes) and saved < left:
            saved += sizes[drop]
            drop += 1
        c = c._replace(statement=st._replace(lines=st.lines[drop:], earlier=st.earlier + drop))
        left = over(c)
    if left > 0 and len(c.people) > PEOPLE_KEPT:
        steps.append("closest")
        while left > 0 and len(c.people) > PEOPLE_KEPT:
            c = c._replace(people=c.people[:-1])
            left = over(c)
    if left > 0:
        shorter = c._replace(going_out=COMING_KEPT[0], coming_in=COMING_KEPT[1],
                             business=c.business[:1] + (COMING_KEPT[2],) + c.business[2:])
        if _render(_sections(store, parts, shorter)) != _render(_sections(store, parts, c)):
            c = shorter
            steps.append("coming")
            left = over(c)
    def owed(most: int) -> tuple:
        return _once(parts, ("owed", most), lambda: _owed(store, pid, most))
    if left > 0 and owed(facts.OWED_KEPT) != owed(c.owed):
        c = c._replace(owed=facts.OWED_KEPT)
        steps.append("owed")
        left = over(c)
    if left > 0 and till > 1:
        c = c._replace(business=(1,) + c.business[1:])
        steps.append("till")
        left = over(c)
    if left > 0 and any(" (counted toward " in x.memo for x in c.statement.lines):
        c = c._replace(toward=False)
        steps.append("toward")
        left = over(c)
    if left > 0 and len(parts.talks) > 1:
        c = c._replace(talks=1)
        steps.append("talks")
        left = over(c)
    if left > 0 and parts.talks:
        c = c._replace(talk_words=TALK_CUT)
        if "talks" not in steps:
            steps.append("talks")
        left = over(c)
    for field, step in (("in_full", "inbox"), ("requests", "requests")):
        if left > 0 and getattr(c, field) > least[field]:
            steps.append(step)
            while left > 0 and getattr(c, field) > least[field]:
                c = c._replace(**{field: getattr(c, field) - 1})
                left = over(c)
    if left > 0 and parts.results.latest_read is not None:
        c = c._replace(read_words=READ_CUT)
        steps.append("read")
        left = over(c)
    if left > 0 and owed(facts.OWED_LEAST) != owed(c.owed):
        c = c._replace(owed=facts.OWED_LEAST)
        steps.append("owed_least")
        left = over(c)
    if left > 0:
        shorter = c._replace(going_out=COMING_LEAST[0], coming_in=COMING_LEAST[1],
                             business=c.business[:1] + (COMING_LEAST[2],) + c.business[2:])
        if _render(_sections(store, parts, shorter)) != _render(_sections(store, parts, c)):
            c = shorter
            steps.append("coming_least")
            left = over(c)
    if left > 0 and len(parts.hours) > 1:
        c = c._replace(costs=False)
        steps.append("costs")
        left = over(c)
    if left > 0 and len(c.people) > PEOPLE_LEAST:
        steps.append("people_least")
        while left > 0 and len(c.people) > PEOPLE_LEAST:
            c = c._replace(people=c.people[:-1])
            left = over(c)
    if left > 0 and parts.business[0](*c.business) != parts.business[0](*c.business[:2], False):
        c = c._replace(business=c.business[:2] + (False,))       # only ever less: what was cut stays cut
        steps.append("business")
        left = over(c)
    secs = _sections(store, parts, c)
    secs, taken, fired = _guard(secs, CEILING - base, CHAR_CEILING - len(system) - 0)
    if fired:
        steps.append("guard")
    ids = ([r.id for r in parts.results.shown] + parts.results.passed
           + [r.id for r in parts.items[:c.in_full] if r.id not in taken]
           + [rq.id for rq in parts.waiting[:c.requests] if rq.id not in taken]
           + [t.id for t in parts.talks[:c.talks] if t.id not in taken])
    return Layout(system, _render(secs), ids, steps, tuple(trail))


def _needed(sizes: list[int], over: int) -> int:
    """How many of `sizes`, taken in order, it takes to save `over` words (all of them if
    that is not enough)."""
    saved = 0
    for n, size in enumerate(sizes, 1):
        saved += size
        if saved >= over:
            return n
    return len(sizes)


def _people(store: Store, pid: str) -> list[tuple[str, str]]:
    """The people `pid` knows, closest first, each with their line: who they are to them, and the
    record of their dealings: when they last talked (or that they have not), and the letters
    between them this week, when there were any."""
    talked: dict[str, int] = {}
    for t in store.all("talks"):
        if t.status == "held" and pid in (t.a, t.b):
            other = t.b if t.a == pid else t.a
            talked[other] = max(talked.get(other, -1), t.day)
    monday = store.day - store.day % 7
    sent: dict[str, int] = {}
    got: dict[str, int] = {}
    for m in store.all("messages"):
        if m.day >= monday:
            if m.sender == pid:
                sent[m.to] = sent.get(m.to, 0) + 1
            elif m.to == pid:
                got[m.sender] = got.get(m.sender, 0) + 1
    out = []
    for o, _, words in facts.people_known(store, pid)[:facts.PEOPLE_SHOWN]:
        line = f"{store.get('people', o).name}, {words}; "
        line += f"last talked {date_text(talked[o])}" if o in talked else "not yet talked"
        if sent.get(o) or got.get(o):
            line += f"; letters this week: {sent.get(o, 0)} from you, {got.get(o, 0)} to you"
        out.append((o, line))
    return out


def _firm_line(store: Store) -> str | None:
    from townsim.town import product
    return product.firm_line(store)


def also_here(store: Store, pid: str, listed: set[str]) -> list[str]:
    """Every other resident not among those `listed`, one line each: their name, their street,
    and what they run or where they work."""
    out = []
    for p in store.all("people"):
        if p.id == pid or p.id in listed:
            continue
        h = store.get("households", p.household)
        work = [f"runs {o.name}" for o in store.all("orgs") if o.owner == p.id and not o.outside]
        work += [f"works at {store.get('orgs', j.org).name}" for j in jobs.held(store, person=p.id)
                 if store.has("orgs", j.org) and store.get("orgs", j.org).owner != p.id]
        out.append(", ".join([p.name] + ([h.street] if h.street else []) + ([" and ".join(work)] if work else [])))
    from townsim.town import product
    line = product.firm_line(store)
    pr = product.launched(store)
    if line and pr is not None and pid in product.company_people(store, pr.org):
        line = None                                   # the firm's own people know their firm
    return out + ([line] if line else [])


def _dealt_with(store: Store, pid: str) -> set[str]:
    """Those `pid` lives or works with, and those they have had a letter, a request, a talk or
    money from or to in the last four weeks. (A set for membership only: never iterated.)"""
    since = store.day - DEALT_DAYS
    found = set(store.get("households", store.get("people", pid).household).members)
    kinds = ties.kinds(store, pid)
    found |= {o for o, k in kinds.items() if {"employer", "employee", "coworker"} & set(k)}
    for m in store.all("messages"):
        if m.day >= since and pid in (m.sender, m.to):
            found |= {m.sender, m.to}
    for rq in store.all("requests"):
        if rq.day >= since and pid in (rq.sender, rq.to):
            found |= {rq.sender, rq.to}
    for t in store.all("talks"):
        if t.day >= since and pid in (t.a, t.b) and t.status == "held":
            found |= {t.a, t.b}
    mine = set(accounts_of(store, pid))
    others = {}
    for p in store.all("people"):
        others.setdefault(p.household, []).append(p.id)
    for x in reversed(store.ledger.transfers):
        if x.t < since:
            break
        if x.src in mine and x.dst in others:
            found |= set(others[x.dst])
        elif x.dst in mine and x.src in others:
            found |= set(others[x.src])
    return found


def _system(store: Store, pid: str) -> str:
    return f"{facts.who(store, pid)}\n\n{REPLY_FORM}"


def view(store: Store, pid: str) -> tuple[list[dict], list[str]]:
    """`person_view` and `shown_ids` together, laid out once."""
    v = layout(store, pid)
    from townsim.town import seat_ids
    user = seat_ids.for_client(store, pid, v.user)       # with lane B, ids their assistant sees, as it sees them
    return [{"role": "system", "content": v.system}, {"role": "user", "content": user}], v.ids


def shown_ids(store: Store, pid: str) -> list[str]:
    """The ids of the results, letters, notices and requests `person_view` shows in full,
    and of the results too old to be shown, which are passed over."""
    return layout(store, pid).ids


def person_view(store: Store, pid: str) -> list[dict]:
    """A system message and a user message for `pid`: see `layout`."""
    return view(store, pid)[0]


def mark_seen(store: Store, pid: str, ids: list[str], cause: str) -> None:
    """Mark as seen the messages, notices and requests to `pid`, the results of `pid`'s acts
    and the talks `pid` took part in, among `ids` that are still unseen."""
    for i in ids:
        if store.has("talks", i) and pid in store.get("talks", i).unseen:
            store.set("talks", i, cause, unseen=[p for p in store.get("talks", i).unseen if p != pid])
            continue
        for table, owner in (("messages", "to"), ("notices", "to"), ("requests", "to"), ("results", "actor")):
            if store.has(table, i):
                row = store.get(table, i)
                if getattr(row, owner) == pid and not row.seen:
                    store.set(table, i, cause, seen=True)


# the sections after a person's business, resolved when a view is built (not at import, when `product` may be only
# half loaded): the product's, what they heard, and the rules and the services and clubs they run (lane B)
def extra_sections() -> list[Callable[[Store, str], tuple[str, list[str]] | None]]:
    from townsim.town import hearing, product, rules, ventures
    return [*product.SECTIONS_OF_PRODUCT, hearing.section, rules.section, ventures.section, *EXTRA_SECTIONS]


# the modules whose operations and sections a view reads, imported with it as before (nothing is read from them here)
from townsim.town import hearing as _hearing, product as _product, rules as _rules, ventures as _ventures  # noqa: E402, F401
