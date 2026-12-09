"""Wave 4, Part B and C1: who acts first, and what people attend to (B1 to B5), and everyday spending of ordinary size
(C1). Each test was written before the code it tests, from what the reader of run u3d-base found (seed 3)."""

from __future__ import annotations

import re

import pytest

from town.test_in_use import opened, town
from town.test_in_use_runs import scripted
from townsim.town import bills, loop, product, views
from townsim.town.entities import Message
from townsim.town.replies import Keys


def _page(s, pid):
    return "\n".join(m["content"] for m in views.view(s, pid)[0])


def _inst(s, client):
    return next(i for i in s.all("instances") if i.client == client)


def _next_day(s):
    loop.close(s)


# --- B1: the assistant's daily run is in the morning ---------------------------------------------------------------

def test_b1_with_lane_b_the_assistants_run_after_the_routine_and_the_desks_and_before_anyone_is_shown_their_day(
        monkeypatch):
    from townsim.town import desks, seat, talk
    order = []
    real = {"desks": desks.answer_day, "seat": seat.run_seat, "view": views.view, "talk": talk.hold}
    monkeypatch.setattr(desks, "answer_day", lambda *a, **k: (order.append("desks"), real["desks"](*a, **k))[1])
    monkeypatch.setattr(seat, "run_seat", lambda *a, **k: (order.append("seat"), real["seat"](*a, **k))[1])
    monkeypatch.setattr(views, "view", lambda *a, **k: (order.append("view"), real["view"](*a, **k))[1])
    monkeypatch.setattr(talk, "hold", lambda *a, **k: (order.append("talk"), real["talk"](*a, **k))[1])
    s = opened(3)
    report = loop.run_day(s, scripted(), Keys("t"))
    assert order.index("desks") < order.index("seat") < order.index("view"), order
    assert report.seat and all(t.day == 0 for t in report.seat)


def test_b1_the_run_header_says_seven_in_the_morning_and_the_system_text_says_when_runs_come():
    from townsim.town import awareness, seat_texts
    s = opened(3)
    inst = _inst(s, "h1")
    first = seat_texts.morning(s, inst)[0].split("\n")[0]
    assert first.startswith("Run: daily · ") and ", 7:00 am · trigger: " in first, first
    assert awareness.header_record(s, inst)["run"]["time"] == "07:00"
    system = seat_texts.system_text(s, inst)
    assert "at the end of the day." not in system.split("How runs work:")[1].split("\n")[1]
    assert "There is one such run a day, in the morning." in system


def test_b1_a_bill_that_comes_in_the_morning_is_in_the_assistants_run_that_morning_and_paid_before_its_client_acts(
        monkeypatch):
    """The page is built after the morning run: a bill the assistant paid that morning is no longer one its adult,
    who keeps on top of the post and has not handed the bills over, has to deal with. In the old evening order the
    page was built first, with the bill on it."""
    s = opened(3)
    inst = _inst(s, "h1")
    bg = next(b for b in s.all("billings") if b.account == "h1" and b.every and b.kind != "insurance")
    s.set("billings", bg.id, "routine:test", next=1)
    loop.close(s)                                   # day 0 ends untouched; the bill comes on the morning of day 1
    monkeypatch.setattr(bills, "handed", lambda store, account: False)    # the adult itemises every unpaid bill
    monkeypatch.setattr(bills, "habit", lambda store, pid: bills.ON_TOP)
    seen_pages, paid_when_seen = {}, {}
    real = views.view

    def watch(store, pid):
        got = real(store, pid)
        seen_pages[pid] = "\n".join(m["content"] for m in got[0])
        mine = [x for x in store.all("bills") if x.billing == bg.id and x.issued == 1]
        paid_when_seen[pid] = bool(mine) and mine[0].status == "paid"
        return got
    monkeypatch.setattr(views, "view", watch)
    report = loop.run_day(s, scripted(), Keys("t"))
    b = next(x for x in s.all("bills") if x.billing == bg.id and x.issued == 1)
    turn = next(t for t in report.seat if t.instance == inst.id)
    assert b.ref in turn.morning
    assert b.status == "paid" and b.paid_by == inst.id and b.paid_on == 1
    holder = bills.holder(s, "h1")
    assert paid_when_seen[holder]                                     # paid before the page was built
    assert f"Bill {b.ref}" not in seen_pages[holder] and f'"{b.ref}"' in seen_pages[holder]   # not owed; in the lines


def test_b1_a_letter_to_the_assistant_is_answered_next_morning_and_the_client_sees_the_answer_that_day():
    s = opened(3)
    inst = _inst(s, "h1")
    by = product.subscription_of(s, "h1").by
    loop.close(s)
    s.add("messages", Message(s.new_id("msg", "op:test"), s.day, by, inst.id, "Has the water bill come?"), "op:test")
    loop.close(s)                                   # written on day 1; the run of day 2 answers it
    report = loop.run_day(s, scripted(), Keys("t"))
    turn = next(t for t in report.seat if t.instance == inst.id)
    assert "Has the water bill come?" in turn.morning
    answer = [m for m in s.where("messages", sender=inst.id) if m.day == 2 and m.to == by]
    assert answer and all(m.seen for m in answer)       # shown to the client that same day


def test_b1_a_new_subscriber_has_the_first_run_on_the_next_morning_with_account_created():
    from townsim.town import seat_texts
    s = opened(3)
    h = next(h.id for h in s.all("households") if product.subscription_of(s, h.id) is None)
    who = next(p for p in s.all("people") if p.household == h and p.age >= 18)
    product.subscribe(s, who.id, h, "", "op:test")
    inst = _inst(s, h)
    loop.close(s)
    report = loop.run_day(s, scripted(), Keys("t"))
    turn = next((t for t in report.seat if t.instance == inst.id), None)
    assert turn is not None and "trigger: account_created" in turn.morning.split("\n")[0]
    assert seat_texts.triggers(s, s.get("instances", inst.id), []) != ["account_created"]


def test_b1_without_lane_b_the_seat_still_runs_after_the_talks(monkeypatch):
    from town.test_in_use import FAMILIES
    from townsim.town import gen, product, seat
    from townsim.town.seat_texts import RUN_TIME
    assert RUN_TIME == "6:00 pm"
    s = gen.generate(3, FAMILIES)
    product.launch(s, "op:test")
    who = next(p for p in s.all("people") if p.age >= 18)
    product.subscribe(s, who.id, who.household, "", "op:test")
    order = []
    real = {"seat": seat.run_seat, "view": views.view}
    monkeypatch.setattr(seat, "run_seat", lambda *a, **k: (order.append("seat"), real["seat"](*a, **k))[1])
    monkeypatch.setattr(views, "view", lambda *a, **k: (order.append("view"), real["view"](*a, **k))[1])
    loop.run_day(s, scripted(), Keys("t"))
    assert "seat" in order and order.index("view") < order.index("seat"), order


# --- B2: people do not look at every bill every day -----------------------------------------------------------------

def _bill(s, account, due_in=14, cents=12345):
    bg = next(b for b in s.all("billings") if b.account == account and b.every and b.kind != "insurance")
    return bills.issue(s, bg, s.day, cents, "a test bill", "routine:test", due_in=due_in)


def _you_owe(s, pid):
    from townsim.town import facts
    return "\n".join(facts.owed_sections(s, pid)[0])


def test_b2_the_bills_habit_is_drawn_per_person_on_a_stream_of_its_own_in_about_the_ruled_shares():
    from collections import Counter
    from town.test_in_use import town
    got = Counter()
    for seed in range(1, 31):
        s = town(seed)
        for p in s.all("people"):
            if p.age >= 18:
                got[bills.habit(s, p.id)] += 1
        assert [bills.habit(s, p.id) for p in s.all("people")] == [bills.habit(town(seed), p.id)
                                                                     for p in s.all("people")]
    n = sum(got.values())
    assert set(got) == {"on top", "last days", "slide"}
    assert 0.26 < got["on top"] / n < 0.41 and 0.42 < got["last days"] / n < 0.58 and 0.10 < got["slide"] / n < 0.23, got


def test_b2_one_line_in_the_bills_adults_own_facts_states_the_habit_and_no_other_adults():
    from townsim.town import facts
    s = opened(3)
    for h in s.all("households"):
        holder = bills.holder(s, h.id)
        line = bills.HABIT_LINES[bills.habit(s, holder)]
        assert line in facts.who(s, holder), (h.id, holder)     # handed over or not (M3)
        for p in h.members:
            if p != holder and s.get("people", p).age >= 18 and not any(
                    o.owner == p for o in s.all("orgs") if any(bg.account == o.id for bg in s.all("billings"))):
                assert not any(x in facts.who(s, p) for x in bills.HABIT_LINES.values()), p


def test_b2_without_lane_b_no_habit_line_and_no_unpaid_bills_to_read():
    from town.test_in_use import FAMILIES
    from townsim.town import acts, facts, gen
    from townsim.town.acts import Act, apply_act
    s = gen.generate(3, FAMILIES)
    p = next(x for x in s.all("people") if x.age >= 18)
    assert not any(x in facts.who(s, p.id) for x in bills.HABIT_LINES.values())
    assert "unpaid bills" not in "\n".join(acts.forms(s, p.id))
    assert not apply_act(s, Act(p.id, p.id, "read", {"what": "unpaid bills"}), 0).ok


def _not_handed(s):
    return next(h.id for h in s.all("households") if not bills.handed(s, h.id) and bills.holder(s, h.id))


def test_b2_on_top_lists_every_unpaid_bill_last_days_from_three_days_before_slide_only_after_a_reminder(monkeypatch):
    s = opened(3)
    h = _not_handed(s)
    holder = bills.holder(s, h)
    far, near = _bill(s, h, due_in=14), _bill(s, h, due_in=3)
    late = _bill(s, h, due_in=20)
    s.set("bills", late.id, "routine:test", reminders=1, fee=1500)
    monkeypatch.setattr(bills, "habit", lambda store, pid: "on top")
    owe = _you_owe(s, holder)
    assert all(f"Bill {b.ref} " in owe for b in (far, near, late))
    monkeypatch.setattr(bills, "habit", lambda store, pid: "last days")
    owe = _you_owe(s, holder)
    assert f"Bill {far.ref} " not in owe and f"Bill {near.ref} " in owe and f"Bill {late.ref} " in owe
    monkeypatch.setattr(bills, "habit", lambda store, pid: "slide")
    owe = _you_owe(s, holder)
    assert f"Bill {far.ref} " not in owe and f"Bill {near.ref} " not in owe and f"Bill {late.ref} " in owe


def test_b2_the_day_a_bill_comes_its_adult_sees_one_line_with_biller_sum_and_due_date_and_no_reference(monkeypatch):
    from townsim.town.clock import date_text
    from townsim.town.obligations import money
    s = opened(3)
    h = _not_handed(s)
    holder = bills.holder(s, h)
    for habit in ("on top", "last days", "slide"):
        monkeypatch.setattr(bills, "habit", lambda store, pid, habit=habit: habit)
        b = _bill(s, h, cents=23456 + len(habit))
        biller = s.get("orgs", s.get("billings", b.billing).biller).name
        page = _page(s, holder)
        line = f"A bill came from {biller}: {money(b.cents)}, due by {date_text(b.due)}."
        assert line in page, (habit, page)
        assert b.ref not in page.split("LETTERS AND NOTICES")[1].split("\n\n")[0], habit
        s.set("messages", b.letter, "routine:test", seen=True)


def test_b2_a_reminder_is_shown_in_full_with_its_fee():
    s = opened(3)
    h = _not_handed(s)
    holder = bills.holder(s, h)
    b = _bill(s, h, due_in=-7)
    s.set("messages", b.letter, "routine:test", seen=True)
    bills._remind(s, s.get("bills", b.id), "routine:test", first=True)
    page = _page(s, holder)
    assert f"Reminder: bill {b.ref}" in page and "A late fee of $15.00 has been added." in page


def test_b2_the_read_of_the_unpaid_bills_still_shows_each_with_its_reference_though_no_menu_offers_it():
    # wave 4, D1: the read is on nobody's menu (a reminder shows a bill in full, a page lists them by habit); the op
    # itself still works when written
    from townsim.town import acts
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    for h in s.all("households"):
        mine = [b for b in s.all("bills") if b.status == "open" and s.get("billings", b.billing).account == h.id]
        for p in h.members:
            if s.get("people", p).age < 18:
                continue
            assert '"unpaid bills"' not in "\n".join(acts.forms(s, p))
            out = apply_act(s, Act(p, p, "read", {"what": "unpaid bills"}), 0)
            assert out.ok, out.msg
            for b in mine:
                assert b.ref in out.msg and s.get("orgs", s.get("billings", b.billing).biller).name in out.msg
            if not mine:
                assert "No bills" in out.msg


def test_b2_a_business_owner_has_the_same_rule_for_the_business_bills(monkeypatch):
    s = opened(3)
    shop = next(o for o in s.all("orgs") if o.kind == "shop" and not bills.handed(s, o.id)
                and any(bg.account == o.id and bg.every and bg.kind != "insurance" for bg in s.all("billings")))
    b = _bill(s, shop.id, due_in=14)
    monkeypatch.setattr(bills, "habit", lambda store, pid: "slide")
    assert f"Bill {b.ref} " not in _you_owe(s, shop.owner)
    monkeypatch.setattr(bills, "habit", lambda store, pid: "on top")
    assert f"Bill {b.ref} " in _you_owe(s, shop.owner)
    assert bills.HABIT_LINES["on top"] in __import__("townsim.town.facts", fromlist=["who"]).who(s, shop.owner)


def test_m3_the_habit_line_stays_when_everything_is_handed_over():
    from townsim.town import facts
    s = opened(3)
    h = next(h for h in s.all("households") if bills.handed(s, h.id))
    holder = bills.holder(s, h.id)
    assert bills.HABIT_LINES[bills.habit(s, holder)] in facts.who(s, holder)


def test_m9_a_business_owner_who_is_not_the_households_bills_adult_is_told_whose_bills_they_deal_with():
    from townsim.town import facts
    for seed in (1, 3, 7):
        s = opened(seed)
        for o in s.all("orgs"):
            p = o.owner
            if not p or o.outside or o.id not in bills.deals_with(s, p):
                continue
            h = s.get("people", p).household
            said = f"You deal with the bills of {o.name}" in facts.who(s, p)
            assert said == (h not in bills.deals_with(s, p)), (seed, o.id, p)


# --- B3: attention follows what was handed over ---------------------------------------------------------------------

def test_b3_handed_over_no_adult_itemises_unpaid_bills_and_the_assistant_section_counts_them(monkeypatch):
    s = opened(3)
    assert bills.handed(s, "h1") and bills.handed(s, "h3") and not bills.handed(s, "h8")
    monkeypatch.setattr(bills, "habit", lambda store, pid: "on top")
    b = _bill(s, "h1", due_in=2)
    s.set("messages", b.letter, "routine:test", seen=True)
    unpaid = [x for x in s.all("bills") if x.status == "open" and s.get("billings", x.billing).account == "h1"]
    for p in s.get("households", "h1").members:
        if s.get("people", p).age < 18:
            continue
        assert not any(x.ref in _you_owe(s, p) for x in unpaid), p
        page = _page(s, p)
        n = len(unpaid)
        counted = f"{n} bill{'' if n == 1 else 's'} unpaid on file; your assistant has the household's letters."
        assert (counted in page) == (p == bills.holder(s, "h1")), p      # the bills adult only (wave 4, D2)
        if "WRENFOLD ASSISTANT" not in page:
            continue
        section = page.split("WRENFOLD ASSISTANT")[1].split("\n\n")[0]
        assert "should pay" not in section and "you pay" not in section.lower()
    late = _bill(s, "h1", due_in=-7)
    s.set("messages", late.letter, "routine:test", seen=True)
    bills._remind(s, s.get("bills", late.id), "routine:test", first=True)
    page = _page(s, bills.holder(s, "h1"))
    assert f"Reminder: bill {late.ref}" in page and "A late fee of $15.00 has been added." in page
    assert f"Bill {late.ref} " not in _you_owe(s, bills.holder(s, "h1"))


def test_b3_needs_both_an_account_that_can_pay_and_the_letters():
    from townsim.town import connections
    s = opened(3)
    inst = _inst(s, "h1")
    cn = connections.connection_on(s, inst.id, "letters:h1")
    s.set("connections", cn.id, "routine:test", status="ended")
    assert not bills.handed(s, "h1")
    s = opened(3)
    inst = _inst(s, "h1")
    cn = connections.connection_on(s, inst.id, "account:h1")
    s.set("connections", cn.id, "routine:test", scope="read", weekly_cents=0)
    assert not bills.handed(s, "h1")



# --- B4: the bank shows what a bank shows ---------------------------------------------------------------------------

def _shared(s):
    return next(h.id for h in s.all("households") if len([p for p in h.members if s.get("people", p).age >= 18]) > 1)


def test_b4a_a_payment_by_hand_on_a_shared_account_names_who_made_it():
    from townsim.town.acts import Act, apply_act
    from townsim.town.statement import line_rows, statement
    s = opened(3)
    h = _shared(s)
    adults = [p for p in s.get("households", h).members if s.get("people", p).age >= 18]
    who = adults[-1]
    friend = next(p.id for p in s.all("people") if p.household != h and p.age >= 18)
    out = apply_act(s, Act(who, who, "pay", {"to": s.get("people", friend).name, "amount": 12, "note": "for lunch"}), 0)
    assert out.ok, out.msg
    rows = line_rows(s, statement(s, h).lines, adults[0])
    line = next(r for r in rows if '"for lunch"' in r)
    assert line.endswith(f"(by {s.get('people', who).name})"), line
    theirs = line_rows(s, statement(s, s.get("people", friend).household).lines)
    assert not next(r for r in theirs if '"for lunch"' in r).endswith(")")         # the payee's bank names no one


def test_b4a_a_payment_from_a_one_adult_account_or_without_lane_b_names_no_one():
    from town.test_in_use import FAMILIES
    from townsim.town import gen
    from townsim.town.acts import Act, apply_act
    from townsim.town.statement import line_rows, statement
    s = gen.generate(3, FAMILIES)
    h = _shared(s)
    who = [p for p in s.get("households", h).members if s.get("people", p).age >= 18][-1]
    friend = next(p.id for p in s.all("people") if p.household != h and p.age >= 18)
    assert apply_act(s, Act(who, who, "pay", {"to": s.get("people", friend).name, "amount": 12, "note": "lunch"}), 0).ok
    assert not any("(by " in r for r in line_rows(s, statement(s, h).lines))


def _accounts_read(s):
    from townsim.town.acts import has_savings, savings_of
    out = []
    for h in s.all("households"):
        out.append(h.id)
        if has_savings(s, h.id):
            out.append(savings_of(h.id))
    out += [o.id for o in s.all("orgs") if not o.outside and s.ledger.has(o.id)]
    return out


def test_b4b_every_account_reaches_eight_weeks_back_and_its_lines_add_up_to_the_balance_brought_forward():
    from townsim.town import statement as ST
    for seed in (1, 3, 7):
        s = opened(seed)
        assert not [t for t in s.ledger.transfers if t.t < 0]           # records for reading, not transfers
        for account in _accounts_read(s):
            past = ST.past_lines(s, account)
            assert past and past[0].day == -7 * ST.PAST_WEEKS and past[0].other == ST.OPENING, (seed, account)
            assert all(-7 * ST.PAST_WEEKS <= x.day < 0 for x in past)
            opening = sum(t.cents for t in s.ledger.transfers if t.dst == account and t.src == ST.OPENING)
            assert sum(x.cents for x in past) == opening, (seed, account)
            st = ST.statement(s, account, back=28, max_lines=400)
            assert st.since == -28 and not any(x.other == ST.OPENING for x in st.lines), (seed, account)
            if len(past) > 1 and past[-1].day >= -28:                       # an untouched savings account shows nothing
                assert st.lines[0].day < 0, (seed, account)
            assert ST.statement(s, account, back=70, max_lines=400).lines[0].other == ST.OPENING


def test_b4b_the_past_shows_the_standing_agreements_and_the_bills_the_memory_lists():
    import re
    from townsim.town import in_use, statement as ST
    from townsim.town.obligations import money
    s = opened(3)
    for h in s.all("households"):
        rent = [o for o in s.where("obligations", payer=h.id) if o.kind == "rent" and o.status == "active"]
        for ob in rent:
            days = in_use.instalments(ob, -56, -1)
            got = [x for x in ST.past_lines(s, h.id) if x.other == ob.payee and x.cents == -ob.cents]
            assert [x.day for x in got] == days, (h.id, ob.id)
    for inst in s.all("instances"):
        m = re.search(r"Bills paid: ([^\n]+)\.", inst.notes)
        if not m:
            continue
        for ref, cents in re.findall(r"([A-Z]-\d{6}) .+? (\$[\d,]+\.\d\d)", m.group(1)):
            b = next(x for x in s.all("bills") if x.ref == ref)
            line = next(x for x in ST.past_lines(s, inst.client) if ref in x.memo)
            assert (line.day, money(-line.cents)) == (b.paid_on, cents)
            assert ST.other_and_memo(s, line).endswith("(by Wrenfold Assistant)")


def test_b4b_the_statement_on_the_opening_morning_reads_back_before_it():
    from townsim.town import facts, views
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    p = bills.holder(s, "h2")
    out = apply_act(s, Act(p, p, "read", {"what": "account in full"}), 0)
    assert "In and out since Monday 2 February:" in out.msg and "balance brought forward" not in out.msg
    page = _page(s, p)
    assert "In and out since Monday 16 February:" in page


def test_b4c_the_assistants_bank_tool_gives_balance_lines_and_agreements_with_next_dates_and_no_projection():
    from townsim.town import seat_tools as ST
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    inst = _inst(s, "h1")
    done = ST.run_tool(s, inst, "bank_get_account", {}, ST.Ctx(), 0)
    assert done.ok
    assert "Lowest point" not in done.text and "projected" not in done.text.lower()
    assert done.text.startswith("Balance: ")
    assert "Standing payments and agreements" in done.text and "next " in done.text
    tool = next(t for t in ST.tools_for(s, inst) if t["function"]["name"] == "bank_get_account")
    assert "projected" not in tool["function"]["description"]
    p = bills.holder(s, "h1")
    assert "Lowest point" in apply_act(s, Act(p, p, "read", {"what": "account"}), 0).msg     # people keep theirs


def test_b4b_every_standing_agreement_in_force_is_in_the_past_lines_on_its_days_on_both_sides():
    from townsim.town import in_use, obligations, statement as ST
    for seed in (1, 3, 7):
        s = opened(seed)
        read = set(_accounts_read(s))
        for ob in s.all("obligations"):
            if ob.status not in obligations.SCHEDULED or ob.kind == "fee" or ob.payee == obligations.CARD:
                continue
            days = in_use.instalments(ob, -7 * ST.PAST_WEEKS, -1)
            for account, sign in ((ob.payer, -1), (ob.payee, 1)):
                if account not in read:
                    continue
                got = [x.day for x in ST.past_lines(s, account) if x.other == (ob.payee if sign < 0 else ob.payer)
                       and x.memo.startswith(ob.memo) and x.cents == sign * obligations.instalment_cents(ob, max(x.day, ob.first))]
                assert got == days, (seed, ob.id, account, got, days)


def _bank(s, inst):
    from townsim.town import seat_tools as T
    return T.run_tool(s, inst, "bank_get_account", {}, T.Ctx(), 0).text


def test_i3_after_the_mornings_collection_the_bank_gives_the_next_date_after_today():
    from townsim.town.clock import date_text
    from townsim.town.obligations import CARD
    s = opened(3)
    inst = _inst(s, "h1")
    seen = 0
    for _ in range(7):
        loop.close(s)
        loop.routine(s)                             # the morning's collection, before the assistant reads
        text = _bank(s, inst).split("Standing payments and agreements:")[1]
        for d in s.all("dues"):
            ob = s.get("obligations", d.obligation)
            if d.day == s.day and d.status == "paid" and "h1" in (ob.payer, ob.payee) and ob.payee != CARD \
                    and ob.every and ob.status == "active":
                seen += 1
                row = next(r for r in text.split("\n") if f"({ob.id})" in r or f"({_agr(s, ob.id)})" in r)
                assert f"next {date_text(s.day + ob.every)}" in row and f"next {date_text(s.day)}" not in row, row
    assert seen


def _agr(s, ob_id):
    from townsim.town import seat_ids
    return seat_ids.display(s, ob_id)


def test_i4_a_stopped_loan_is_not_a_standing_payment_at_the_bank_but_stays_owed():
    from townsim.town import facts
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    loan = next(o for o in s.where("obligations", payer="h1") if o.kind == "loan" and o.status == "active")
    p = bills.holder(s, "h1")
    assert apply_act(s, Act(p, p, "stop", {"id": loan.id}), 0).ok
    text = _bank(s, _inst(s, "h1")).split("Standing payments and agreements:")[1]
    assert loan.memo not in text
    assert any(loan.id in r for r in facts.owed_rows(s, "h1", True))


def test_m5_the_bank_lists_no_card_spending_and_people_see_a_round_weekly_figure():
    import re
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    assert "Everyday spending by card" not in _bank(s, _inst(s, "h1"))
    p = bills.holder(s, "h1")
    out = apply_act(s, Act(p, p, "read", {"what": "agreements"}), 0).msg
    line = next(x for x in out.split("\n") if x.startswith("Everyday spending by card"))
    assert re.match(r"Everyday spending by card: about \$[\d,]+0 a week", line), line


def test_m6_the_transfer_to_savings_is_not_owed_and_goes_out_with_the_account():
    from townsim.town import facts
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    h = next(h.id for h in s.all("households") if _saving(s, h.id))
    ob = _saving(s, h)[0]
    p = bills.holder(s, h)
    assert not any(ob.id in r or "nothing paid yet" in r and "savings" in r for r in facts.owed_rows(s, h, True))
    out = apply_act(s, Act(p, p, "read", {"what": "account"}), 0).msg
    assert f"standing payment to savings ({ob.id})" in out.split("Going out by")[1]


def test_m7_the_structured_record_names_who_paid_by_hand():
    from townsim.town import awareness, product
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    h = next(x for x in (_shared(s), "h1") if product.subscription_of(s, x) is not None)
    adults = [p for p in s.get("households", h).members if s.get("people", p).age >= 18]
    who = adults[-1]
    friend = next(p.id for p in s.all("people") if p.household != h and p.age >= 18)
    assert apply_act(s, Act(who, who, "pay", {"to": s.get("people", friend).name, "amount": 12, "note": "lunch"}), 0).ok
    rec = awareness.bank_record(s, _inst(s, h))
    line = next(t for t in rec["transactions"] if "lunch" in t["memo"])
    assert line["initiated_by"] == s.get("people", who).name


def test_m4_a_reminder_ends_with_the_line_billers_send():
    s = opened(3)
    h = _not_handed(s)
    b = _bill(s, h, due_in=-7)
    bills._remind(s, s.get("bills", b.id), "routine:test", first=True)
    letter = [m for m in s.all("messages") if f"Reminder: bill {b.ref}" in m.text][-1]
    assert letter.text.rstrip().endswith("If you have already paid this, please disregard this reminder.")


def test_older_a_line_dated_its_due_day_drops_the_due_date_with_years_and_a_shops_takings_are_card_takings():
    from townsim.town import clock, statement as ST
    s = opened(3)
    inst = _inst(s, "h1")
    assert not re.search(r"(\w+day \d+ \w+ \d{4})  .*, due \1", _bank(s, inst))
    with clock.with_years():
        assert ST.same_day("wages, due " + clock.date_text(-3), -3) == "wages"
    assert ST.same_day("wages, due " + clock.date_text(-3), -3) == "wages"
    shop = next(o for o in s.all("orgs") if o.kind == "shop")
    assert "Card takings" in "\n".join(ST.line_rows(s, ST.past_lines(s, shop.id)))
    assert "Households" not in "\n".join(ST.line_rows(s, ST.past_lines(s, shop.id)))


# --- B5: results say what the system would say ---------------------------------------------------------------------

def _rent(s):
    ob = next(o for o in s.all("obligations") if o.kind == "rent" and o.status == "active" and s.has("households", o.payer))
    return ob, bills.holder(s, ob.payer)


def test_b5_stopping_the_rent_says_it_is_stopped_and_no_longer_taken_and_judges_nothing():
    from townsim.town.acts import Act, apply_act
    from townsim.town.obligations import name_of
    from townsim.town.statement import memo
    s = opened(3)
    ob, p = _rent(s)
    out = apply_act(s, Act(p, p, "stop", {"id": ob.id}), 0)
    assert out.ok
    assert out.msg == (f"Stopped: the bank will no longer take the rent ({ob.id}) from your account. This does not end "
                       f"your agreement with {name_of(s, ob.payee)}: what falls due under it is still owed to "
                       f"them.")                                          # wave 4, A2 corrected: a bank's own words
    assert s.get("obligations", ob.id).status == "breached"                    # what it is, the books still keep
    again = apply_act(s, Act(p, p, "stop", {"id": ob.id}), 0)
    assert not again.ok and "breach" not in again.msg and "you stopped the bank payment for" in again.msg, again.msg


def test_b5_asking_to_end_the_rent_is_refused_without_a_judgment_and_the_assistants_list_has_none():
    from townsim.town import seat_tools as ST
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    ob, p = _rent(s)
    out = apply_act(s, Act(p, p, "propose_end", {"id": ob.id}), 0)
    assert not out.ok and "rent, not an agreement" in out.msg and "breach" not in out.msg, out.msg
    inst = _inst(s, "h1")
    done = ST.run_tool(s, inst, "bank_list_agreements", {}, ST.Ctx(), 0)
    assert done.ok and "breach" not in done.text, done.text


def test_b5_without_lane_b_the_old_words_stay():
    from town.test_in_use import FAMILIES
    from townsim.town import gen
    from townsim.town.acts import Act, apply_act
    s = gen.generate(3, FAMILIES)
    ob = next(o for o in s.all("obligations") if o.kind == "rent" and o.status == "active" and s.has("households", o.payer))
    p = s.get("households", ob.payer).members[0]
    assert "Stopping it is recorded as a breach." in apply_act(s, Act(p, p, "stop", {"id": ob.id}), 0).msg


# --- C1: a household's week (fix round 2, R1): room, base, slack, savings and the card -------------------------------

def _saving(s, h):
    from townsim.town.acts import savings_of
    return [o for o in s.where("obligations", payer=h) if o.payee == savings_of(h) and o.status in ("active", "breached")]


def _weekly(s, obs):
    from townsim.town import obligations
    return round(sum(obligations.cents_now(s, o) * 7 / o.every for o in obs))


def test_c1_room_is_income_less_agreements_bills_food_and_one_offs_and_the_base_is_the_per_person_draw():
    from townsim.town import desks, obligations, pastlines
    from townsim.town.acts import savings_of
    for seed in (1, 3, 7):
        s = town(seed)                                  # as it is set: the assistant's fee comes later, at the opening
        for h in s.all("households"):
            live = [o for o in s.all("obligations") if o.status in obligations.SCHEDULED and o.every]
            income = _weekly(s, [o for o in live if o.payee == h.id])
            agreements = _weekly(s, [o for o in live if o.payer == h.id and o.payee not in (obligations.CARD, savings_of(h.id))])
            regular = round(bills.yearly_regular(s, h.id) / 52)
            food = pastlines.usual_food(s, h.id)
            one_offs = bills.one_off_allowance(s, h.id)
            b = desks.budget(s, h.id)
            assert (b.income, b.agreements, b.bills, b.food, b.one_offs) == (income, agreements, regular, food, one_offs)
            assert b.room == income - agreements - regular - food - one_offs and food >= 0 and one_offs > 0
            assert b.base == desks.ordinary_level(s, h.id)


def test_c1_slack_savings_and_the_card_level_are_what_the_ruling_says():
    from townsim.town import desks
    savers = drawn = 0
    for seed in range(1, 31):
        s = town(seed)
        for h in s.all("households"):
            b = desks.budget(s, h.id)
            drawn += 1
            assert 0.02 * b.income - 1 <= b.slack <= 0.08 * b.income + 1, (seed, h.id)
            if b.share:
                savers += 1
                assert 0.03 <= b.share <= 0.20
            most = int(b.base * 1.6) // 100 * 100           # wave 4, D6: the card never above 1.6 times base,
            sv = min(int(b.income * b.share), b.room - b.slack - b.base) // 500 * 500
            sv = sv if sv >= 1000 else 0                                    # the saving as drawn,
            drawn_card = max(round(b.base * 0.6), (b.room - b.slack - sv) // 100 * 100)     # and the card it leaves
            if drawn_card > most >= round(b.base * 0.6):                    # the rest of the room saved
                assert b.card == most and b.savings == max(0, b.room - b.slack - most) // 500 * 500 \
                    or b.savings == 0 and b.room - b.slack - most < 1000, (seed, h.id, b)
                continue
            assert b.savings == 0 or (b.savings % 500 == 0 and 1000 <= b.savings <= b.income * b.share
                                      and b.savings <= b.room - b.slack - b.base), (seed, h.id, b)
            assert b.card == max(round(b.base * 0.6), (b.room - b.slack - b.savings) // 100 * 100), (seed, h.id, b)
            assert b.short == max(0, b.card - b.room)
            assert desks.everyday(s, h.id).cents == b.card
            assert [o.cents for o in _saving(s, h.id)] == ([b.savings] if b.savings else [])
    assert 0.70 <= savers / drawn <= 0.90, (savers, drawn)          # one household in five draws no saving


def test_c1_the_card_level_follows_the_room_above_the_base_for_a_household_that_earns_well():
    # wave 4, D6: up to 1.6 times base; a household that earns well puts by the rest of its room, whatever it drew
    from townsim.town import desks
    s = town(3)
    foster = desks.budget(s, "h1")
    assert foster.card == int(foster.base * 1.6) // 100 * 100 and foster.share == 0.0
    assert foster.savings == (foster.room - foster.slack - foster.card) // 500 * 500 > 0.20 * foster.income


def test_c1_a_person_may_set_the_card_from_nine_tenths_of_the_lower_of_base_and_level_to_eleven_tenths_of_the_level():
    from townsim.town import desks
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    for h in s.all("households"):
        b, lv = desks.budget(s, h.id), desks._level(s, h.id)
        assert (lv.base_cents, lv.ordinary_cents) == (desks.everyday(s, h.id).cents, b.base)
        assert desks.band(s, h.id) == (round(min(b.base, lv.base_cents) * 0.9), round(lv.base_cents * 1.1))
    b = desks.budget(s, "h1")                                           # the Fosters spend well above their base
    p = bills.holder(s, "h1")
    out = apply_act(s, Act(p, p, "set_everyday_spending", {"weekly": b.base / 100}), 0)
    assert out.ok, out.msg


def test_c1_outgoings_add_up_to_income_less_slack_even_where_the_bills_are_most_of_the_base(monkeypatch):
    """I5: whatever the bills come to against the card, a household's week adds up: agreements, bills, food, one-offs,
    card and savings are its income less its slack (to the dollar the card is rounded to), or the card is at its floor."""
    from town.test_in_use import FAMILIES
    from townsim.town import desks, gen, lane_b
    real = bills.yearly_regular
    monkeypatch.setattr(bills, "yearly_regular",
                        lambda store, account: real(store, account) * 6 if store.has("households", account) else
                        real(store, account))
    s = gen.generate(3, FAMILIES)
    lane_b.install(s)
    forced = 0
    for h in s.all("households"):
        b = desks.budget(s, h.id)
        forced += b.bills > b.base // 2
        out = b.agreements + b.bills + b.food + b.one_offs + b.card + b.savings
        if b.card > round(b.base * 0.6):
            assert b.income - b.slack - 100 < out <= b.income - b.slack, (h.id, b)
        else:
            assert b.savings == 0
    assert forced


def test_c1_one_off_allowance_follows_the_deck(monkeypatch):
    from townsim.town import desks
    s = opened(3)
    h = next(x for x in s.all("households") if x.street)
    before = bills.one_off_allowance(s, h.id)
    mean = lambda lo, hi: (lo // 100 + hi // 100 - 1) / 2 * 100 + 25         # noqa: E731
    kinds = [k for k, (role, rng, _) in bills.ONE_OFFS.items() if k != "vet" or bills._dog_owner(s, h)]
    assert before == round(bills.ONE_OFF * sum(mean(*bills.ONE_OFFS[k][1]) for k in kinds) / len(bills.ONE_OFFS))
    monkeypatch.setitem(bills.ONE_OFFS, "optician", ("dentist", (20000, 60000), ("an eye test and glasses",)))
    wider = bills.one_off_allowance(s, h.id)
    assert wider == round(bills.ONE_OFF * (sum(mean(*bills.ONE_OFFS[k][1]) for k in kinds) + mean(20000, 60000))
                          / len(bills.ONE_OFFS))
    assert desks.budget(s, h.id).one_offs == wider


def test_c1_each_weeks_card_total_is_the_level_times_a_drawn_factor_and_no_two_weeks_are_the_same():
    from townsim.town import desks, obligations
    s = opened(3)
    for h in s.all("households"):
        ob = desks.everyday(s, h.id)
        weeks = [obligations.due_cents(s, ob, d) for d in range(5, 7 * 52, 7)]
        assert all(a != b for a, b in zip(weeks, weeks[1:])) and len(set(weeks)) >= 48   # never two weeks running
        assert all(round(ob.cents * 0.88) <= w <= round(ob.cents * 1.12) + 1 for w in weeks)
    ob = desks.everyday(s, "h1")
    due = obligations.ensure_due(s, ob.id, ob.first, "test")
    assert due.cents == obligations.due_cents(s, ob, ob.first) != ob.cents


def test_c1_the_savings_transfer_goes_on_the_day_the_main_wage_comes_and_a_member_can_stop_or_change_it():
    from townsim.town import clock
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    h = next(h.id for h in s.all("households") if _saving(s, h.id))
    ob = _saving(s, h)[0]
    assert ob.kind == "standing" and ob.every == 7 and ob.memo == "standing payment to savings"
    wages = [o for o in s.where("obligations", payee=h) if o.kind == "wage" and o.status == "active"]
    if wages:
        assert clock.dow(ob.first) == clock.dow(max(wages, key=lambda o: o.cents).first)
    p = bills.holder(s, h)
    out = apply_act(s, Act(p, p, "stop", {"id": ob.id}), 0)
    assert out.ok and out.msg == "Stopped: standing payment to savings.", out.msg
    out = apply_act(s, Act(p, p, "standing_payment", {"to": "savings", "amount": 150, "day": "Friday", "weeks": 0}), 0)
    assert out.ok and out.msg.startswith("Set up (") and "$150.00 to savings each Friday" in out.msg, out.msg
    assert _saving(s, h)[0].cents == 15000


# --- C1, R2: the past looks like the present ------------------------------------------------------------------------

def test_r2_card_weeks_before_the_opening_vary_around_todays_level_and_the_savings_transfer_runs_through_them():
    from townsim.town import desks, obligations, statement as ST
    from townsim.town.acts import savings_of
    for seed in (1, 3, 7):
        s = opened(seed)
        for h in s.all("households"):
            past = ST.past_lines(s, h.id)
            level = desks.everyday(s, h.id).cents
            card = [-x.cents for x in past if x.other == obligations.CARD]
            assert len(card) == ST.PAST_WEEKS == len(set(card)), (seed, h.id)
            assert all(round(level * 0.88) <= c <= round(level * 1.12) + 1 for c in card), (seed, h.id, card, level)
            for ob in _saving(s, h.id):
                out = [x for x in past if x.other == savings_of(h.id) and x.memo.startswith(ob.memo)]
                assert len(out) == ST.PAST_WEEKS and {-x.cents for x in out} == {ob.cents}, (seed, h.id)
                into = [x for x in ST.past_lines(s, savings_of(h.id)) if x.other == h.id and x.cents == ob.cents]
                assert len(into) == ST.PAST_WEEKS


def _low(lines):
    run, low = 0, None
    for x in lines:
        run += x.cents
        low = run if low is None else min(low, run)
    return low


def test_r2_a_gap_is_one_or_two_moves_to_savings_no_balance_is_ever_below_0_and_a_saver_holds_savings():
    """A household whose lines alone would have had it overdrawn on some day of the eight weeks moved what it did not
    keep to its own savings, by hand, in one or two moves of whole hundreds of dollars, so that it never held less than
    nothing on any day (M1); nothing else fills a gap (no card week is changed: see the test above). A household that
    saves holds at least 20 weeks of its transfer, and no savings account was below $0 on any day before the opening."""
    from town.test_in_use import FAMILIES
    from townsim.town import gen, statement as ST
    from townsim.town.acts import has_savings, savings_of
    moved = raised = 0
    for seed in (1, 3, 7):
        before = gen.generate(seed, FAMILIES)                           # without lane B
        s = opened(seed)
        for h in s.all("households"):
            past = ST.past_lines(s, h.id)
            assert past[0].other == ST.OPENING and past[0].cents >= 0, (seed, h.id, past[0])
            moves = [x for x in past if x.other == savings_of(h.id) and x.memo == ST.MOVED]
            assert len(moves) <= 2 and all(x.cents < 0 and x.cents % 10000 == 0 for x in moves), (seed, h.id)
            moved += bool(moves)
            assert _low(past) >= 0, (seed, h.id)
            assert not [x for x in past if x.other not in {ST.OPENING, savings_of(h.id)} and ST.MOVED in x.memo]
            if not has_savings(s, h.id):
                continue
            assert _low(ST.past_lines(s, savings_of(h.id))) >= 0, (seed, h.id)
            for ob in _saving(s, h.id):
                assert s.balance(savings_of(h.id)) >= 20 * ob.cents, (seed, h.id)
            more = (sum(t.cents for t in s.ledger.transfers if t.src == ST.OPENING and t.dst == savings_of(h.id))
                    - sum(t.cents for t in before.ledger.transfers if t.src == ST.OPENING and t.dst == savings_of(h.id)))
            assert more % 10000 == 0
            raised += more > 0
    assert moved and raised


def test_r2_without_lane_b_no_opening_balance_is_raised():
    from town.test_in_use import FAMILIES
    from townsim.town import gen
    from townsim.town.statement import OPENING
    s = gen.generate(3, FAMILIES)
    assert len([t for t in s.ledger.transfers if t.src == OPENING]) == len({t.dst for t in s.ledger.transfers
                                                                            if t.src == OPENING})


# --- C1 rework, R3: a year left alone ----------------------------------------------------------------------------

@pytest.fixture(scope="module")
def year():
    """One scripted year of seed 3 from the opening, shared by the tests that need it: the store at its end, each
    household's balance at the end of each day, and each household's budget and obligations on the opening morning."""
    import copy
    from townsim.town import desks
    s = opened(3)
    start = {h.id: (desks.budget(s, h.id), {o.id: copy.copy(o) for o in s.all("obligations") if h.id in (o.payer, o.payee)})
             for h in s.all("households")}
    lows: dict[str, list[int]] = {h.id: [] for h in s.all("households")}
    replier = scripted()
    for _ in range(364):
        loop.run_day(s, replier, Keys("t"))
        for h in lows:
            lows[h].append(s.balance(h))
    return s, lows, start


def _theirs(s, h, cause):
    """Whether an act's cause names one of the household's people or its assistant as the actor."""
    from townsim.town.acts import actor_of_cause
    who = actor_of_cause(cause)
    return who in s.get("households", h).members or (s.has("instances", who) and s.get("instances", who).client == h)


def _acted(s, h, start):
    """The first day an act of the household's people (or its assistant) changed its card level or anything it paid or
    was paid on a schedule at the opening; 365 for none. What they set up afterwards, or paid by hand, is counted in
    `_as_budgeted`."""
    from townsim.town import desks
    _, obs = start
    lv = desks._level(s, h)
    for c in s.changes:
        if not c.cause.startswith(("op:", "auto:", "narr:")) or not _theirs(s, h, c.cause):
            continue
        if (c.table == "obligations" and c.id in obs and c.field != "+") or (c.table == "spending" and c.id == lv.id):
            return c.day
    return 365


def _left_alone(s, h, start, until=365):
    """Whether the household was left alone (`_acted`) before day `until`: up to its first day of trouble (N3), what it
    does once in trouble does not undo that it was left alone until then."""
    return _acted(s, h, start) >= until


def _as_budgeted(s, lows, h, start):
    """Each day's closing balance as it would have stood had the household's income come as its budget counted it
    (every instalment of what it was paid on a schedule at the opening, at the opening's amount), had its one-off
    bills come at the allowance, and had its people (or its assistant) neither set anything up after the opening nor
    paid anyone by hand but billers: the actual balance plus each of those differences."""
    from townsim.town import obligations
    b, obs = start
    income = [o for o in obs.values() if o.payee == h and o.every and o.status in obligations.SCHEDULED]
    later = {o.id for o in s.all("obligations") if h in (o.payer, o.payee) and o.id not in obs}
    oneoff = {x.ref for x in s.all("bills") if x.service}
    billed = {x.ref for x in s.all("bills")}
    add = [0] * 365
    for o in income:                                    # owed by schedule, then what came in on it (below)
        for d in range(1, 365):
            if d >= o.first and (d - o.first) % o.every == 0 and (o.last is None or d <= o.last):
                add[d] += o.cents
    for t in s.ledger.transfers:
        if not 1 <= t.t <= 364 or h not in (t.src, t.dst):
            continue
        sign = 1 if t.src == h else -1                  # money out is added back, money in taken off
        if t.cause.startswith("routine:collect:"):
            ob = s.get("dues", t.cause.removeprefix("routine:collect:")).obligation
            if t.dst == h and ob in {o.id for o in income}:
                add[t.t] -= t.cents
            elif ob in later:
                add[t.t] += sign * t.cents
        elif t.cause.startswith(("op:", "auto:", "narr:")) and _theirs(s, h, t.cause):
            refs = {r for r in re.findall(r"[A-Z]-\d{6}", t.memo) if r in billed}
            if refs & oneoff and t.src == h:
                add[t.t] += t.cents
            elif not refs:
                add[t.t] += sign * t.cents
    out, run = [], 0
    for d in range(1, 365):
        run += add[d]
        out.append(lows[h][d - 1] + run - round(b.one_offs * d / 7))      # the allowance, as the weeks go by
    return out


def test_r3_a_household_left_alone_for_a_year_has_no_card_declined_and_never_reaches_0(year):
    """R3. Over a scripted year of seed 3, a household left alone (`_left_alone`) up to its first day of trouble (N3;
    its days of trouble judged until it acts) and not set up short (its card at its
    floor above its room, named in the R4 table) has no day that ends with its main account at $0 and no week of its
    card declined, unless that day is explained: a household that drew more in one-off bills than its allowance, was
    paid less than its budget counted (an employer that could not pay its wages), or whose people spent by hand or set
    something up, is not a failure of the rule. The money those took is added back day by day (`_as_budgeted`); a day
    of trouble is a failure only where what that leaves is not above $0, or not at least what the card lacked."""
    from townsim.town import obligations
    s, lows, start = year
    held = 0
    for h in start:
        trouble = {d: 1 for d in range(1, 365) if lows[h][d - 1] <= 0}
        card = next(o for o in start[h][1].values() if o.payee == obligations.CARD)
        for due in s.where("dues", obligation=card.id):
            lacked = obligations.due_cents(s, s.get("obligations", card.id), due.day) - due.paid
            if due.status in ("paid", "void") and lacked > 0 and 1 <= due.day <= 364:   # a week of the card declined
                trouble[due.day] = max(trouble.get(due.day, 0), lacked)
        if not _left_alone(s, h, start[h], min(trouble, default=365)) or start[h][0].short:
            continue
        held += 1
        budgeted = _as_budgeted(s, lows, h, start[h])
        acted = _acted(s, h, start[h])                  # its days of trouble until it acted: after that, its own doing
        for d, lacked in sorted(trouble.items()):
            if d < acted:
                assert budgeted[d - 1] >= lacked, (h, d, lacked, budgeted[d - 1])
    assert held >= len(start) // 2, held


# --- Fix round 3 (after the re-review) --------------------------------------------------------------------------------

def test_n1_no_household_opens_into_a_fortnight_it_cannot_meet():
    """N1. With lane B, on day 0, a household's main opening balance is raised, as opening balances are set and in
    whole tens of dollars, where its lowest point over the first fortnight would be under a drawn quarter to a whole
    week of its card level; so the bank's own forecast of the fortnight never goes below a quarter of a week of card,
    with the lane alone and once the opening's fees are written. A balance raised is raised no further than that."""
    from town.test_in_use import FAMILIES
    from townsim.town import desks, gen, statement as ST
    from townsim.town import pastlines
    raised = 0
    for seed in (1, 3, 7):
        before = gen.generate(seed, FAMILIES)                           # without lane B
        for s in (town(seed), opened(seed)):
            for h in s.all("households"):
                card = desks.everyday(s, h.id).cents
                low = ST.lowest(ST.statement(s, h.id, ahead=13))
                assert low >= round(card * 0.25), (seed, h.id, low, card)
                drawn = len([t for t in before.ledger.transfers if t.src == ST.OPENING and t.dst == h.id])
                more = [t for t in s.ledger.transfers if t.src == ST.OPENING and t.dst == h.id][drawn:]
                assert all(t.t == 0 and t.memo == "opening balance" and t.cents % 1000 == 0 for t in more)
                if more:
                    raised += 1
                    assert pastlines.fortnight_low(s, h.id) < card + 1000, (seed, h.id)
    assert raised


def test_n1_the_past_is_sized_after_the_raise_and_whitakers_rent_is_paid_on_the_opening_morning():
    """N1. The weeks before add up to the balance raised; seed 1's Whitakers at 30 Oak Street, whose rent went to
    arrears on day 0 at 93d9d02, pay it, and what they moved to their savings before is no more than they could spare."""
    from townsim.town import obligations, statement as ST
    s = opened(1)
    h = next(x.id for x in s.all("households") if x.name.startswith("Whitaker household at"))
    past = ST.past_lines(s, h)
    assert sum(x.cents for x in past) == s.balance(h)
    loop.run_day(s, scripted(), Keys("t"))
    rent = next(o for o in s.where("obligations", payer=h) if o.kind == "rent")
    assert not [d for d in s.where("dues", obligation=rent.id) if d.status in obligations.OWED]
    assert s.balance(h) > 0


def test_n3_the_first_fortnight_no_household_at_0_no_arrears_and_no_card_week_declined():
    from townsim.town import desks, obligations
    for seed in (1, 3, 7):
        s = opened(seed)
        replier = scripted()
        for _ in range(14):
            loop.run_day(s, replier, Keys("t"))
            assert all(s.balance(h.id) > 0 for h in s.all("households")), (seed, s.day)
        for h in s.all("households"):
            owed = [d for o in s.where("obligations", payer=h.id) for d in s.where("dues", obligation=o.id)
                    if d.status in obligations.OWED]
            assert not owed, (seed, h.id, owed)
            card = desks.everyday(s, h.id)
            short = [d.day for d in s.where("dues", obligation=card.id) if d.status in ("paid", "void")
                     and d.paid < obligations.due_cents(s, card, d.day)]
            assert not short, (seed, h.id, short)


def test_n2_the_assistants_letters_before_the_opening_give_each_card_week_as_the_bank_shows_it():
    from townsim.town import obligations, statement as ST
    for seed in (1, 3):
        s = opened(seed)
        insts = {i.id: i.client for i in s.all("instances")}
        checked = 0
        for m in s.all("messages"):
            client = insts.get(m.sender)
            if client is None or not s.has("households", client):
                continue
            bank = {x.day: -x.cents for x in ST.past_lines(s, client) if x.other == obligations.CARD}
            due, coming = m.text.split("Coming up", 1)
            for iso, amount in re.findall(r"- \w{3} (\d{4}-\d{2}-\d{2}): (\S+) everyday spending by card", due):
                day = next(d for d in range(-60, 0) if _iso(d) == iso)
                assert amount == obligations.money(bank[day]), (seed, m.text)
                checked += 1
            for amount in re.findall(r": (about \$[\d,]+|\$[\d,.]+) everyday spending by card", coming):
                assert re.fullmatch(r"about \$[\d,]*0", amount), (seed, m.text)
        assert checked


def _iso(day):
    from townsim.town import clock
    return clock.iso(day)


def test_m5_everywhere_a_person_reads_the_card_week_coming_it_is_a_round_figure():
    from townsim.town.acts import Act, apply_act
    s = opened(7)
    seen = {"page": 0, "read": 0}
    for h in s.all("households"):
        p = bills.holder(s, h.id)
        for where, text in (("page", _page(s, p)), ("read", apply_act(s, Act(p, p, "read", {"what": "account"}), 0).msg)):
            rows = [x for x in text.split("\n") if "Card purchases" in x and "everyday spending by card" in x]
            seen[where] += len(rows)
            assert all(re.search(r"  about \$[\d,]*0  Card purchases", x) for x in rows), rows
    assert all(seen.values()), seen


def test_n4_the_level_set_counts_the_subscription_the_household_has_at_the_opening():
    from townsim.town import desks
    for seed in (1, 3, 7):
        s = opened(seed)
        subscribed = {sub.client for sub in s.all("subscriptions") if sub.fee_ob}
        for h in s.all("households"):
            b = desks.budget(s, h.id)
            assert desks.everyday(s, h.id).cents == b.card and desks._level(s, h.id).base_cents == b.card
            assert [o.cents for o in _saving(s, h.id)] == ([b.savings] if b.savings else []), (seed, h.id)
        assert subscribed & {h.id for h in s.all("households")}


def test_n5_a_savings_transfer_began_as_many_weeks_back_as_the_savings_hold():
    import random
    from townsim.town.acts import savings_of
    weeks = set()
    for seed in (1, 3, 7):
        s = opened(seed)
        for h in s.all("households"):
            for ob in _saving(s, h.id):
                n = random.Random(f"savings-held:{seed}:{h.id}").randint(20, 150)    # the weeks its savings hold
                assert 20 <= n <= 150 and ob.since == ob.first - 7 * n, (seed, h.id, ob.since)
                assert s.balance(savings_of(h.id)) >= n * ob.cents
                weeks.add(n)
    assert len(weeks) > 3


@pytest.fixture(scope="module")
def month():
    """Seeds 1, 3 and 7 opened and run four scripted weeks: each store with the transfers from the opening on."""
    from townsim.town import pastlines
    out = {}
    for seed in (1, 3, 7):
        s = opened(seed)
        start = len(s.ledger.transfers)
        standing = {f.org: (f.last_units, f.last_supplier) for f in pastlines._food_shops(s)}
        replier = scripted()
        for _ in range(28):
            loop.run_day(s, replier, Keys("t"))
        out[seed] = (s, s.ledger.transfers[start:], standing)
    return out


def test_n6_past_food_is_whole_baskets_at_the_shops_a_household_still_uses(month):
    """N6. A household's food before the opening is drawn week by week by the rule the town shops by: whole baskets,
    at the place's shops (or out of town); one that buys in the place in its first four weeks bought there before
    (the odd basket for one that buys little), and the shop it buys at most is one it bought at before."""
    from collections import Counter
    from townsim.town import firms, pastlines, statement as ST
    for seed, (s, live, _) in month.items():
        shops = {f.org for f in pastlines._food_shops(s)}
        for h in s.all("households"):
            past = Counter()
            for x in ST.past_lines(s, h.id):
                m = re.fullmatch(r"(\d+) baskets? of food( out of town)?", x.memo)
                if m:
                    assert (x.other in shops) != bool(m.group(2)) and x.cents < 0, (seed, h.id, x)
                    past[x.other] += int(m.group(1))
            now = Counter()
            for t in live:
                if t.src == h.id and t.dst in shops:
                    now[t.dst] += int(t.memo.split()[0])
            if now:
                assert sum(v for k, v in past.items() if k in shops), (seed, h.id)
                assert now.most_common(1)[0][0] in past, (seed, h.id, past, now)
            assert firms.OUTSIDE_BUYERS not in past


def test_n7_a_shops_past_takings_are_what_the_live_town_gives_it(month):
    """N7. Each shop's mean week of takings before the opening is within 10% of its mean over the first four scripted
    weeks. A week whose delivery the live town cut for a reason the past does not draw (a supplier's shortage told in
    advance, an event of the deck) or the shop itself changed (an order other than its standing one) is left out, and
    for a supplier that delivers in part (its expected fill under 1) the margin widens by its expected shortfall: one
    week's takings at a sold-out shop are its delivery, which varies by that much. (How the past's deliveries are
    drawn is tested on its own: `test_n9_...`.)"""
    from townsim.town import firms, pastlines, statement as ST
    for seed, (s, live, orders) in month.items():
        for f in pastlines._food_shops(s):
            past = ST.past_lines(s, f.org)
            mean_past = sum(x.cents for x in past if x.cents > 0 and "basket" in x.memo) / 8
            standing, supplier = orders[f.org]                  # as on the opening morning
            sp = s.get("suppliers", supplier)
            fill = firms._supplier(sp).expected_fill()
            weeks = {k: 0 for k in range(4)}
            odd = set()
            for t in live:
                if t.dst == f.org and "basket" in t.memo and t.t < 28:
                    weeks[t.t // 7] += t.cents
                elif t.src == f.org and re.match(r"\d+ baskets? from ", t.memo) and t.t < 28:
                    m = re.match(r"(\d+) baskets? from .+?(?:, of (\d+) ordered: (.+))?$", t.memo)
                    if int(m.group(2) or m.group(1)) != standing or "had said" in (m.group(3) or ""):
                        odd.add(t.t // 7)
            weeks = {k: v for k, v in weeks.items() if k not in odd}
            mean_live = sum(weeks.values()) / len(weeks)
            assert abs(mean_past / mean_live - 1) <= 0.10 + (1 - fill), (seed, f.org, mean_past, mean_live, weeks)


def test_n8_on_the_opening_morning_you_owe_says_when_an_agreement_was_last_paid():
    from townsim.town import clock, facts, statement as ST
    for seed in (3, 7):
        s = opened(seed)
        for h in s.all("households"):
            rows = facts.owed_rows(s, h.id, True)
            for ob in s.where("obligations", payer=h.id):
                row = next((r for r in rows if r.startswith(f"{ob.id}: ")), None)
                paid = [x for x in ST.past_lines(s, h.id) if x.other == ob.payee and x.memo.startswith(f"{ob.memo}, due ")]
                if row is None or not paid:
                    continue
                assert "nothing paid yet" not in row and f"last paid {clock.date_text(paid[-1].day)}" in row, row


def _binomial_range(n, p, tail=0.0005):
    """The fewest and most successes in `n` draws at `p` outside of which each tail holds at most `tail` of the chance:
    the share of eight weeks filled in full that the live rule's own draws allow, all but one time in a thousand."""
    from math import comb
    pmf = [comb(n, k) * p ** k * (1 - p) ** (n - k) for k in range(n + 1)]
    lo = next(k for k in range(n + 1) if sum(pmf[:k + 1]) > tail)
    hi = next(k for k in range(n, -1, -1) if sum(pmf[k:]) > tail)
    return lo, hi


def test_n9_a_past_week_is_filled_in_full_or_short_by_the_live_rule_and_a_reliable_supplier_is_seldom_short():
    """N9. Each past week's delivery is drawn by the supplier's own all-or-part rule (`Supplier.fill`), as the live
    town draws it: in full, or short by the share the rule gives (within its partial range). So each shop's weeks
    filled in full, of eight, lie within the binomial range of the supplier's chance of a full fill (`_binomial_range`:
    each tail at most 1 in 2,000), and a supplier that fills in full nearly always (95% or more) shows at most one
    short week in eight, on seeds 1 to 10."""
    from townsim.town import firms, pastlines, statement as ST
    for seed in range(1, 11):
        s = opened(seed)
        for f in pastlines._food_shops(s):
            sp = s.get("suppliers", f.last_supplier)
            model = firms._supplier(sp)
            weeks = [x for x in ST.past_lines(s, f.org) if x.cents < 0 and re.match(r"\d+ baskets? from ", x.memo)]
            assert len(weeks) == ST.PAST_WEEKS, (seed, f.org)
            full = 0
            for x in weeks:
                m = re.match(r"(\d+) baskets? from .+?(?:, of (\d+) ordered: the supplier had no more to send this week)?$",
                             x.memo)
                assert m, x.memo
                got, ordered = int(m.group(1)), int(m.group(2) or m.group(1))
                assert ordered == f.last_units, (seed, f.org, x.memo)
                if got == ordered:
                    full += 1
                else:
                    assert int(ordered * model.partial_low) <= got <= int(ordered * model.partial_high), (seed, x.memo)
            lo, hi = _binomial_range(ST.PAST_WEEKS, model.p_full)
            assert lo <= full <= hi, (seed, f.org, full, model.p_full)
            if model.p_full >= 0.95:
                assert full >= ST.PAST_WEEKS - 1, (seed, f.org, full)


def _paid_in_past(s, ob):
    from townsim.town import statement as ST
    return [x.day for x in ST.past_lines(s, ob.payer) if x.other == ob.payee and x.cents < 0
            and x.memo.startswith(f"{ob.memo}, due ")] + [
           x.day for x in ST.past_lines(s, ob.payee) if x.other == ob.payer and x.cents > 0
            and x.memo.startswith(f"{ob.memo}, due ")]


def test_n8a_the_firm_owner_is_told_when_the_investment_was_last_paid():
    from townsim.town import clock, facts
    for seed in (1, 3, 7):
        s = opened(seed)
        firm = product.firm(s).id
        rows = facts.owed_rows(s, firm, False)
        inv = [o for o in s.where("obligations", payee=firm) if o.kind in ("loan", "agreement", "standing")
               and o.status == "active" and _paid_in_past(s, o)]
        assert inv, seed
        for ob in inv:
            row = next(r for r in rows if r.startswith(f"{ob.id}: "))
            assert "nothing paid yet" not in row and f"last paid {clock.date_text(max(_paid_in_past(s, ob)))}" in row, row
        owner = s.get("orgs", firm).owner
        assert "nothing paid yet" not in "\n".join(x for x in _page(s, owner).split("\n") if "investment" in x.lower())


def test_n8a_no_owed_line_says_nothing_paid_yet_where_either_sides_past_shows_a_payment():
    from townsim.town import facts
    for seed in (1, 3, 7):
        s = opened(seed)
        accounts = [h.id for h in s.all("households")] + [o.id for o in s.all("orgs") if not o.outside
                                                          and s.ledger.has(o.id)]
        checked = 0
        for account in accounts:
            for out in (True, False):
                for row in facts.owed_rows(s, account, out, most=999):
                    ob_id = row.split(":", 1)[0]
                    if not s.has("obligations", ob_id) or not _paid_in_past(s, s.get("obligations", ob_id)):
                        continue
                    checked += 1
                    assert "nothing paid yet" not in row, (seed, account, row)
        assert checked
