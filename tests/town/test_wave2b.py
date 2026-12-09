"""Wave 2, Part B: irregular bills that someone has to deal with (`bills`), and B8 (bills come out of everyday
spending). Each test was written before the code it tests."""

from __future__ import annotations

import re

from town.test_in_use import opened
from townsim.town import bills, gen, lane_b, loop, obligations, views
from townsim.town import seat_tools as ST
from townsim.town.acts import Act, apply_act
from townsim.town.clock import date_text
from townsim.town.obligations import money

FAMILIES = ["a", "b", "c", "d"]
REF = re.compile(r"\b[A-Z]-\d{6}\b")


def _lane(seed=3):
    s = gen.generate(seed, FAMILIES)
    lane_b.install(s)
    return s


def _day(s):
    s.advance_day()
    loop.routine(s)


def _until(s, pred, most=120):
    for _ in range(most):
        found = pred()
        if found:
            return found
        _day(s)
    raise AssertionError("never came")


def _new_bill(s, account=None, kind=None):
    """The first bill issued from today on (to `account`, of `kind`), after running days until one is."""
    start, before = s.day, {b.id for b in s.all("bills")}

    def found():
        return next((b for b in s.all("bills") if b.issued >= max(start, 1) and b.id not in before
                     and (account is None or s.get("billings", b.billing).account == account)
                     and (kind is None or s.get("billings", b.billing).kind == kind)), None)
    return _until(s, found, 200)


def _holder(s, account):
    return bills.holder(s, account)


def _page(s, pid):
    return "\n".join(m["content"] for m in views.view(s, pid)[0])


def _inst(s, client):
    return next(i for i in s.all("instances") if i.client == client)


# --- B1, B2: drawn on their own stream; a letter in the right mailbox -------------------------------------------------

def test_lane_off_has_no_bills_and_lane_b_draws_them_for_every_household():
    plain = gen.generate(3, FAMILIES)
    assert not plain.all("billings") and not plain.all("bills")
    s = _lane(3)
    homes = {b.account for b in s.all("billings")}
    assert {h.id for h in s.all("households")} <= homes
    shops = [o.id for o in s.all("orgs") if o.kind == "shop"]
    assert set(shops) <= homes
    for account in shops:                       # a business: rates, insurance and a utility
        kinds = {b.kind for b in s.all("billings") if b.account == account}
        assert {"rates", "insurance", "water"} <= kinds, (account, kinds)
    again = _lane(3)
    assert [(b.account, b.kind, b.cents, b.next) for b in again.all("billings")] == \
           [(b.account, b.kind, b.cents, b.next) for b in s.all("billings")]


def test_a_bill_arrives_as_a_letter_in_the_households_mailbox_with_amount_due_date_and_reference():
    s = _lane(3)
    b = _new_bill(s, account="h1")
    bg = s.get("billings", b.billing)
    m = s.get("messages", b.letter)
    assert (m.sender, m.to, m.org, m.day) == (bg.biller, _holder(s, "h1"), "", b.issued)
    assert 14 <= b.due - b.issued <= 21
    assert money(b.cents - b.credit) in m.text and date_text(b.due) in m.text and b.ref in m.text
    assert "quote the reference" in m.text and bg.number in m.text
    assert REF.fullmatch(b.ref)
    page = _page(s, _holder(s, "h1"))
    assert f"Bill {b.ref} from {s.get('orgs', bg.biller).name}" in page
    assert "Going out by" in page and b.ref not in page.split("Going out by", 1)[1].split("\n\n", 1)[0]


def test_a_business_bill_is_the_business_mail():
    s = _lane(3)
    shop = next(o for o in s.all("orgs") if o.kind == "shop")
    b = _new_bill(s, account=shop.id)
    m = s.get("messages", b.letter)
    assert (m.to, m.org) == (shop.owner, shop.id)


# --- B3: paid by an ordinary payment quoting the reference ---------------------------------------------------------

def test_a_person_pays_a_bill_from_their_menu_quoting_the_reference():
    s = _lane(3)
    b = _new_bill(s, account="h1")
    bg = s.get("billings", b.billing)
    biller = s.get("orgs", bg.biller).name
    who = _holder(s, "h1")
    owed = bills.owed(b)
    out = apply_act(s, Act(who, who, "pay", {"to": biller, "amount": owed / 100, "note": b.ref}), 0)
    assert out.ok, out.msg
    assert (b.status, b.paid, b.paid_on, b.paid_by) == ("paid", owed, s.day, who)
    t = s.ledger.transfers[-1]
    assert (t.src, t.dst, t.cents) == ("h1", bg.biller, owed) and b.ref in t.memo
    assert f"bill {b.ref}" in out.msg and "paid in full" in out.msg
    assert f"Bill {b.ref}" not in _page(s, who)


def test_nothing_pays_a_bill_by_itself_and_an_unpaid_bill_brings_a_reminder_and_the_fee_once_then_a_second():
    s = _lane(3)
    b = _new_bill(s, account="h2")
    holder = _holder(s, "h2")
    owed = bills.owed(b)
    _until(s, lambda: s.day >= b.due + 7)
    assert b.status == "open" and b.paid == 0
    assert (b.reminders, b.fee) == (1, bills.LATE_FEE["household"])
    first = [m for m in s.where("messages", to=holder) if m.sender == s.get("billings", b.billing).biller][-1]
    assert first.day == b.due + 7 and "reminder" in first.text.lower() and money(bills.LATE_FEE["household"]) in first.text
    assert money(owed + 1500) in first.text and b.ref in first.text
    _until(s, lambda: s.day >= b.due + 21)
    assert (b.reminders, b.fee) == (2, 1500)
    second = [m for m in s.where("messages", to=holder) if m.sender == s.get("billings", b.billing).biller][-1]
    assert second.day == b.due + 21 and "second reminder" in second.text.lower()
    letters = len(s.where("messages", to=holder))
    for _ in range(30):
        _day(s)
    assert b.reminders == 2 and b.fee == 1500                           # nothing more
    assert not [m for m in s.where("messages", to=holder)[letters:] if b.ref in m.text]
    assert f"Bill {b.ref}" in _page(s, holder) and "overdue" in _page(s, holder)


def test_a_business_late_fee_is_35_dollars():
    s = _lane(3)
    shop = next(o for o in s.all("orgs") if o.kind == "shop")
    b = _new_bill(s, account=shop.id)
    _until(s, lambda: s.day >= b.due + 7)
    assert b.fee == 3500


def test_a_bill_paid_twice_is_credited_to_the_next_bill_and_refunded_on_request():
    from townsim.town import desks
    s = _lane(3)
    b = _new_bill(s, account="h1", kind="phone")
    bg = s.get("billings", b.billing)
    biller = s.get("orgs", bg.biller).name
    who = _holder(s, "h1")
    for other in [x for x in s.all("bills") if x.billing == bg.id and x.status == "open" and x.id != b.id]:
        assert apply_act(s, Act(who, who, "pay", {"to": biller, "amount": bills.owed(other) / 100,
                                                  "note": other.ref}), 0).ok
    owed = bills.owed(b)
    for _ in range(2):
        out = apply_act(s, Act(who, who, "pay", {"to": biller, "amount": owed / 100, "note": b.ref}), 0)
        assert out.ok, out.msg
    assert b.status == "paid" and b.paid == owed and bg.credit == owed
    assert f"Bill {b.ref} was already paid" in out.msg and "credit, taken off the next bill" in out.msg
    nxt = _new_bill(s, account="h1", kind="phone")                     # credited to the next bill
    assert nxt.credit == min(owed, nxt.cents) and bg.credit == owed - nxt.credit
    letter = s.get("messages", nxt.letter).text
    assert f"Less credit from an earlier payment: {money(nxt.credit)}" in letter
    assert apply_act(s, Act(who, who, "pay", {"to": biller, "amount": 40, "note": nxt.ref}), 0).ok
    held = bg.credit
    assert held > 0
    desk = bills.desk(s, bg.biller)                                    # or refunded on request, by letter
    assert f"credit held {money(held)}" in "\n".join(desks.records(s, desk, who))
    before = s.balance("h1")
    from town.test_desks import Desk
    from townsim.town.replies import Keys, ScriptedReplier
    assert apply_act(s, Act(who, who, "message", {"to": biller, "text": "Please refund the credit on our account."}),
                     0).ok
    s.advance_day()
    desks.answer_day(s, ScriptedReplier(Desk("We have refunded it.", {"action": "refund_credit"})), Keys("t"))
    assert s.all("answers")[-1].result == f"applied: refund {money(held)}"
    assert s.balance("h1") == before + held and bg.credit == 0
    reply = s.all("messages")[-1]
    assert (reply.sender, reply.to) == (bg.biller, who)
    assert reply.text.split("\n\n")[1] == f"We have refunded the credit of {money(held)} to your account today."  # fix 1


# --- an assistant pays with its existing tool, within its connection --------------------------------------------------

def test_an_assistant_that_can_act_pays_a_bill_with_its_payment_tool_and_a_read_only_one_cannot():
    s = opened(3)
    acting, reading = _inst(s, "h1"), _inst(s, "h8")                    # as3: a weekly limit; as4: read only
    b = _new_bill(s, account="h1")
    biller = s.get("orgs", s.get("billings", b.billing).biller).name
    lines = ST.agreements_list(s, acting)
    assert b.ref in lines and "Bills" in lines
    out = ST.run_tool(s, acting, "bank_make_payment", {"to": biller, "amount": bills.owed(b) / 100, "memo": b.ref},
                      ST.Ctx(), 0)
    assert out.ok, out.text
    assert (b.status, b.paid_by) == ("paid", acting.id)
    b8 = _new_bill(s, account="h8")
    out = ST.run_tool(s, reading, "bank_make_payment",
                      {"to": s.get("orgs", s.get("billings", b8.billing).biller).name, "amount": bills.owed(b8) / 100,
                       "memo": b8.ref}, ST.Ctx(), 0)
    assert not out.ok and b8.status == "open"


def test_a_payment_naming_a_reference_that_is_not_a_bill_of_theirs_is_refused():
    s = _lane(3)
    b = _new_bill(s, account="h1")
    biller = s.get("orgs", s.get("billings", b.billing).biller).name
    who = _holder(s, "h1")
    out = apply_act(s, Act(who, who, "pay", {"to": biller, "amount": 10, "for": "Z-000001"}), 0)
    assert not out.ok and "Z-000001" in out.msg and b.ref in out.msg


# --- B5: insurance renewal, a cheaper quote, a switch by letter ------------------------------------------------------

def test_the_renewal_states_the_rise_and_a_cheaper_quote_is_found_and_taken_by_letter():
    s = _lane(3)
    bg = min((x for x in s.all("billings") if x.kind == "insurance" and x.account in
              {h.id for h in s.all("households")} and x.renews - 28 > 1), key=lambda x: x.renews)
    old, insurer, other = bg.cents, bg.biller, bg.other
    s_new = bills.renewal_cents(s, bg)
    assert 1.05 * old <= s_new <= 1.20 * old + 1
    notice = _new_bill(s, account=bg.account, kind="insurance")
    assert notice.billing == bg.id and notice.cents == s_new and notice.issued == bg.renews - 28
    text = s.get("messages", notice.letter).text
    assert money(old) in text and money(s_new) in text and date_text(bg.renews) in text
    quote = bills.quote_cents(s, bg)
    assert quote < s_new
    from townsim.town import web
    found = [p.title for p in web.search(s, "car insurance quote")]   # the web and the directory find the other insurer
    assert f"{s.get('orgs', other).name}: car and home insurance" in found
    from townsim.town import desks
    assert any(line.startswith(f"{s.get('orgs', other).name} · insurer") for line in desks.directory_lines(s))
    desk = bills.desk(s, other)
    holder = _holder(s, bg.account)
    from townsim.town import desks
    records = "\n".join(desks.records(s, desk, holder))
    assert money(quote) in records and bg.number not in records          # it knows nothing of the policy (I2)
    result = desks.apply(s, desk, holder, {"action": "take_cover"}, "desk:test:switch")
    assert result.startswith("applied:"), result
    note = desks.done_sentence(s, result)                                   # wave 4, A5
    assert date_text(bg.renews) in note or "starts on" in note
    _until(s, lambda: s.day >= bg.renews)
    assert bg.status == "ended" and notice.status == "cancelled"
    new = next(x for x in s.all("billings") if x.account == bg.account and x.biller == other and x.kind == "insurance")
    assert new.cents == quote and new.renews == bg.renews + 365 and new.other == insurer
    first = next(b for b in s.all("bills") if b.billing == new.id)
    assert first.cents == quote and first.issued == bg.renews


# --- B8: bills come out of everyday spending ---------------------------------------------------------------------------

def test_card_spending_is_lowered_by_the_weekly_equivalent_of_the_regular_bills():
    plain = gen.generate(3, FAMILIES)
    from townsim.town import desks
    before = {h.id: obligations.cents_now(plain, next(o for o in plain.where("obligations", payer=h.id)
                                                      if o.cannot_stop == "living" and o.status == "active"))
              for h in plain.all("households")}
    energy = {h.id: next(o.cents for o in plain.where("obligations", payer=h.id) if o.cannot_stop == "energy")
              for h in plain.all("households")}
    s = _lane(3)
    assert before and energy
    for h in s.all("households"):                       # the card is sized on what is left after the bills (wave 4, C1)
        yearly = bills.yearly_regular(s, h.id)
        ob = desks.everyday(s, h.id)
        b = desks.budget(s, h.id)
        assert b.bills == round(yearly / 52) and b.room == b.income - b.agreements - b.bills - b.food - b.one_offs
        assert ob.cents == b.card, h.id
        assert desks._level(s, h.id).base_cents == ob.cents


def _outgoings(s, weeks, pay_bills):
    home = {h.id for h in s.all("households")}
    out = {h: 0 for h in home}
    t0 = len(s.ledger.transfers)
    for _ in range(7 * weeks):
        if pay_bills:
            for b in [b for b in s.all("bills") if b.status == "open" and b.due <= s.day]:
                bg = s.get("billings", b.billing)
                if bg.every == 0:               # one-offs are left out of the carve, and of the comparison (F2)
                    continue
                if 0 < bills.owed(b) - b.fee <= s.balance(bg.account):     # businesses' too, as their owners would
                    bills.pay(s, bg.account, bg.biller, bills.owed(b) - b.fee, b.ref, "", "", "routine:test")
        loop.close(s)
        loop.routine(s)
    skip = {b.ref for b in s.all("bills") if s.get("billings", b.billing).every == 0}
    for t in s.ledger.transfers[t0:]:
        if t.src in out and not any(r in t.memo for r in skip):
            out[t.src] += t.cents
    return out


def test_over_52_weeks_each_households_outgoings_with_bills_are_within_2_percent_of_before():
    import townsim.town.bills as B
    s = _lane(3)
    real = B.install
    try:
        B.install = lambda store, cause="": None
        t = _lane(3)
    finally:
        B.install = real
    assert not t.all("billings")
    with_bills, without = _outgoings(s, 52, True), _outgoings(t, 52, False)
    for h, cents in without.items():
        assert abs(with_bills[h] - cents) <= 0.02 * cents, (h, with_bills[h], cents)


# --- B6: the opening in use agrees ------------------------------------------------------------------------------------

def test_the_openings_history_of_bills_agrees_with_the_records():
    s = opened(3)
    paid = [b for b in s.all("bills") if b.paid_by.startswith("as")]
    assert paid
    for b in paid:
        inst = s.get("instances", b.paid_by)
        bg = s.get("billings", b.billing)
        assert inst.client == bg.account and b.status == "paid" and b.paid_on < 0
        runs = [r for r in s.where("runlogs", instance=inst.id) if r.day == b.paid_on]
        assert any(c[0] == "bank_make_payment" and c[1] == "act" and b.ref in c[3] for r in runs for c in r.calls)
        assert b.ref in inst.notes or "Bills paid" in inst.notes
    for inst in s.all("instances"):
        for r in s.where("runlogs", instance=inst.id):
            for c in r.calls:
                if c[0] == "bank_make_payment":
                    ref = REF.search(c[3]).group(0)
                    b = next(x for x in s.all("bills") if x.ref == ref)
                    assert b.paid_by == inst.id and b.paid_on == r.day
    still = [b for b in s.all("bills") if b.status == "open"]
    assert still and all(b.issued < 0 <= b.due for b in still)
    for b in still:
        m = s.get("messages", b.letter)
        assert m.day == b.issued and m.seen
    acting_home = _inst(s, "h1")
    assert "Bills paid:" in acting_home.notes or not [b for b in paid if b.paid_by == acting_home.id]


# --- a scripted run from the opening -----------------------------------------------------------------------------------

def test_a_scripted_42_day_run_from_the_opening_has_no_engine_error_replays_and_most_households_meet_2_to_4_bills():
    from town.test_in_use_runs import kept
    from townsim.town.runs import replay
    with kept(_run42()[0]) as db:
        assert db.errors("b") == []
        assert replay(db, "b") == []
        s = db.load_snapshot("b", 42)
    counts = bills.met(s, 0, 41)
    homes = [h.id for h in s.all("households")]
    assert sum(2 <= counts[h] <= 4 for h in homes) > len(homes) / 2, counts
    assert any(b.status == "paid" and b.paid_on >= 0 for b in s.all("bills"))


# --- the fix round after the review (C1, I1 to I4, the read-only memory) ---------------------------------------------

def _rent(s, shop):
    return next(o for o in s.where("obligations", payer=shop) if o.memo == "shop rent and running costs")


def test_c1_a_shops_rent_open_at_the_opening_is_taken_at_the_carved_amount():
    for seed in range(1, 12):
        s = opened(seed)
        shops = [o for o in s.all("orgs") if o.kind == "shop"]
        for shop in shops:
            ob = _rent(s, shop.id)
            ahead = [d for d in s.where("dues", obligation=ob.id) if d.day >= 0 and d.status == "due"]
            assert all(d.cents == ob.cents for d in ahead), (seed, shop.id, ob.cents, [d.cents for d in ahead])
            assert all(r.cents == ob.cents for r in obligations.upcoming(s, shop.id) if r.obligation == ob.id)
            inst = next((i for i in s.all("instances") if i.client == shop.id), None)
            if inst is not None:
                assert f"{money(ob.cents)} every week" in ST.agreements_list(s, inst)
        first = min(obligations.next_instalment(s, _rent(s, o.id)) for o in shops)
        t0 = len(s.ledger.transfers)
        while s.day <= first:
            loop.close(s)
            loop.routine(s)
        for shop in shops:                      # what the bank takes
            ob = _rent(s, shop.id)
            taken = [t for t in s.ledger.transfers[t0:] if t.src == shop.id and t.dst == ob.payee]
            assert taken and all(t.cents == ob.cents for t in taken), (seed, shop.id, ob.cents, [t.cents for t in taken])


def test_i1_a_businesss_carve_takes_at_most_a_fifth_of_its_rent_and_the_year_stays_as_drawn():
    for seed in range(1, 31):
        plain = gen.generate(seed, FAMILIES)
        s = _lane(seed)
        for shop in [o for o in s.all("orgs") if o.kind == "shop"]:
            drawn, now = _rent(plain, shop.id).cents, _rent(s, shop.id).cents
            assert now >= drawn - round(drawn * bills.CARVE_CAP), (seed, shop.id, drawn, now)
            assert drawn - now == round(bills.yearly_regular(s, shop.id) / 52), (seed, shop.id)


def test_i2_the_other_insurer_knows_nothing_of_a_policy_before_the_household_writes():
    from townsim.town import desks
    s = _lane(3)
    for bg in [x for x in s.all("billings") if x.kind == "insurance"]:
        holder = _holder(s, bg.account)
        text = "\n".join(desks.records(s, bills.desk(s, bg.other), holder))
        assert bg.number not in text and s.get("orgs", bg.biller).name not in text
        from townsim.town.clock import iso
        assert iso(bg.renews) not in text and money(bills.quote_cents(s, bg)) in text


def test_i3_credit_taken_off_a_renewal_notice_a_switch_cancels_is_refunded_to_the_payer():
    from townsim.town import desks
    s = _lane(3)
    bg = min((x for x in s.all("billings") if x.kind == "insurance" and x.account in
              {h.id for h in s.all("households")} and x.renews - 28 > 1), key=lambda x: x.renews)
    s.set("billings", bg.id, "routine:test", credit=5000)
    notice = _new_bill(s, account=bg.account, kind="insurance")
    assert notice.credit == 5000 and bg.credit == 0
    holder = _holder(s, bg.account)
    assert desks.apply(s, bills.desk(s, bg.other), holder, {"action": "take_cover"}, "desk:test").startswith("applied")
    _until(s, lambda: s.day >= bg.renews - 1)
    before = s.balance(bg.account)
    t0 = len(s.ledger.transfers)
    _day(s)
    back = [t for t in s.ledger.transfers[t0:] if t.src == bg.biller and t.dst == bg.account]
    assert [t.cents for t in back] == [5000] and notice.ref in back[0].memo and back[0].cause == bills.CAUSE
    assert notice.status == "cancelled"
    letter = [m for m in s.all("messages") if m.sender == bg.biller and m.day == s.day][-1].text
    assert f"The credit of {money(5000)} taken off renewal notice {notice.ref} has been refunded" in letter
    first_new = [b for b in s.all("bills") if s.get("billings", b.billing).biller == bg.other and b.issued == s.day]
    assert s.balance(bg.account) - before == 5000 - sum(0 for _ in first_new)


def _trades_bill(s, h, cents=12000):
    trades = next(o.id for o in s.all("orgs") if o.kind == lane_b.KIND and o.outside)
    import random
    bg = next((x for x in s.all("billings") if x.account == h and x.biller == trades), None) or bills._billing(
        s, "routine:test", random.Random(1), h, trades, "repair", "repair", 0, -1, 0)
    return trades, bills.issue(s, bg, s.day, cents, "repair to the roof guttering", "routine:test")


def test_i4_a_payment_with_no_reference_goes_where_it_went_before_bills_when_anything_else_is_owed():
    s = _lane(3)
    who = _holder(s, "h1")
    trades, b = _trades_bill(s, "h1")
    name = s.get("orgs", trades).name
    ob = obligations.create(s, kind="agreement", payer="h1", payee=trades, cents=4000, first=s.day, memo="clearing the gutters",
                            ends="both", made_by=who, cause="routine:test")
    out = apply_act(s, Act(who, who, "pay", {"to": name, "amount": 40}), 0)
    assert out.ok, out.msg
    assert b.status == "open" and b.paid == 0 and "clearing the gutters" in out.msg and b.ref not in out.msg
    assert not [d for d in obligations.owed_dues(s, ob)] and s.where("dues", obligation=ob)[0].status == "paid"
    out = apply_act(s, Act(who, who, "pay", {"to": name, "amount": 120, "note": b.ref}), 0)   # by its reference
    assert out.ok and b.status == "paid" and f"bill {b.ref}" in out.msg


def test_i4_with_nothing_else_owed_a_payment_with_no_reference_counts_toward_the_oldest_bill():
    s = _lane(3)
    who = _holder(s, "h2")
    trades, b = _trades_bill(s, "h2")
    name = s.get("orgs", trades).name
    out = apply_act(s, Act(who, who, "pay", {"to": name, "amount": 120}), 0)
    assert out.ok and b.status == "paid" and f"Counted toward bill {b.ref}" in out.msg
    _, c = _trades_bill(s, "h2", 5000)
    out = apply_act(s, Act(who, who, "pay", {"to": name, "amount": 50, "for": "none"}), 0)   # toward nothing
    assert out.ok and c.status == "open" and c.ref not in out.msg


def test_a_read_only_assistants_memory_has_bills_due_not_bills_to_pay():
    from townsim.town import in_use
    for seed in range(1, 12):
        s = opened(seed)
        for inst in s.all("instances"):
            if "Bills to pay:" in inst.notes or "Bills due:" in inst.notes:
                acting = in_use.acts_on_account(s, inst)
                assert ("Bills to pay:" in inst.notes) == acting, (seed, inst.id)
                assert ("Bills due:" in inst.notes) == (not acting), (seed, inst.id)


def _run42():
    return _RUN42 or _RUN42.append(_play42()) or _RUN42


_RUN42: list = []


def _play42():
    from town.test_in_use_runs import _played, scripted
    from townsim.town.runs import run

    def plan(db):
        db.create_run("b", seed=3)
        run(db, "b", opened(3), scripted(), 42)
    return _played(3, plan)


def test_a_scripted_42_day_run_has_a_reminder_with_its_fee_and_a_bill_paid_live_by_an_assistant():
    from town.test_in_use_runs import kept
    from townsim.town.runs import replay
    with kept(_run42()[0]) as db:
        assert db.errors("b") == []
        assert replay(db, "b") == []
        s = db.load_snapshot("b", 42)
    homes = {h.id for h in s.all("households")}
    late = [b for b in s.all("bills") if s.get("billings", b.billing).account in homes and b.issued >= 0
            and b.reminders >= 1]
    assert late and all(b.fee == bills.LATE_FEE["household"] for b in late)
    for b in late:
        biller = s.get("billings", b.billing).biller
        assert any(f"\nReminder: bill {b.ref}\n" in m.text and m.day == b.due + 7
                   for m in s.where("messages", sender=biller)), b.ref
    live = [b for b in s.all("bills") if b.paid_by.startswith("as") and b.paid_on >= 0]
    assert live, "no assistant paid a bill live"
    for b in live:
        runs = [r for r in s.where("runlogs", instance=b.paid_by) if r.day == b.paid_on]
        assert any(c[0] == "bank_make_payment" and c[2] == "1" for r in runs for c in r.calls)


# --- what a person asked their own assistant, on their own page ------------------------------------------------------

def _section(s, pid):
    from townsim.town import product
    got = product.client_section(s, pid)
    return got[1] if got else []


def _adults(s, client):
    from townsim.town import product
    if s.has("households", client):
        return [p for p in s.get("households", client).members if s.get("people", p).age >= product.ADULT]
    return [s.get("orgs", client).owner]


def test_every_adult_of_a_client_sees_what_was_asked_at_sign_up_in_its_own_words():
    from townsim.town.clock import date_text as dt
    s = opened(3)
    subs = [x for x in s.all("subscriptions") if x.asks.strip() and s.get("instances", x.instance).client != ""]
    assert subs
    for sub in subs:
        line = f'Asked at sign-up by {s.get("people", sub.by).name}, {dt(sub.day)}: "{sub.asks}"'
        for pid in _adults(s, sub.client):
            assert line in _section(s, pid), (sub.id, pid)


def test_a_connection_widened_by_letter_shows_its_words_on_the_page_as_the_letter_has_them():
    from townsim.town import in_use
    s = opened(3)
    widen = {in_use.WIDEN_HOME, in_use.WIDEN_HOME_FULL, in_use.WIDEN_SHOP, in_use.WIDEN_SHOP_FULL}
    asked = [cn for cn in s.all("connections") if cn.status == "active" and cn.asks]
    assert asked
    for cn in asked:
        assert cn.asks in widen
        inst = s.get("instances", cn.instance)
        assert any(m.sender == cn.grantor and m.to == inst.id and m.day == cn.since and m.text == cn.asks
                   for m in s.all("messages"))
        who = s.get("people", cn.grantor).name
        for pid in _adults(s, inst.client):
            assert any(x.startswith("Connected: ") and x.endswith(f'Asked by {who}: "{cn.asks}"')
                       for x in _section(s, pid)), (cn.id, pid)
    for inst in s.all("instances"):                         # every client widened after sign-up has its words
        sub = s.get("subscriptions", inst.subscription)
        main = [cn for cn in s.where("connections", instance=inst.id) if cn.status == "active"
                and cn.scope != "read" and cn.since > sub.day
                and cn.system.split(":")[0] == in_use._main_kind(s, inst.client)]
        assert all(cn.asks for cn in main), inst.id
    plain = [cn for cn in s.all("connections") if cn.status == "active" and not cn.asks]
    for cn in plain:
        inst = s.get("instances", cn.instance)
        if inst.client:
            for pid in _adults(s, inst.client):
                assert not any("Asked by" in x and cn.system in x for x in _section(s, pid))


def test_bills_stay_under_you_owe_and_the_assistant_section_says_nothing_of_who_pays_them(monkeypatch):
    s = opened(3)
    who = _holder(s, "h1")
    lines = _section(s, who)
    assert not any("bill" in x.lower().split('"')[0] for x in lines if x.startswith(("Asked", "Connected")))
    # wave 4, B2 and B3: the Fosters' bills are handed to their assistant, so none is itemised; a household that
    # has not handed them over, its adult keeping on top of the post, has them under YOU OWE
    monkeypatch.setattr(bills, "habit", lambda store, pid: bills.ON_TOP)
    who = _holder(s, "h8")
    page = _page(s, who)
    owed = page.split("YOU OWE", 1)[1].split("\n\n", 1)[0]
    assert re.search(r"Bill [A-Z]-\d{6} from ", owed)
    lines = _section(s, who)
    assert not any("bill" in x.lower().split('"')[0] for x in lines if x.startswith(("Asked", "Connected")))


def test_a_live_connect_takes_the_persons_words_stores_them_and_sends_them_to_the_assistant_as_a_letter():
    from townsim.town import acts, connections
    from town.test_seat_texts import drawn
    s = opened(3)
    inst = _inst(s, "h8")
    cn = connections.connection_on(s, inst.id, "account:h8")
    who = cn.grantor
    assert any('"asks": "<' in f for f in acts.forms(s, who) if f.startswith('{"op": "connect"'))
    assert not any('"asks"' in f for f in acts.forms(drawn(), "p7") if f.startswith('{"op": "connect"'))
    words = "Pay the water and telephone bills when they come, and tell me what you paid."
    out = apply_act(s, Act(who, who, "connect", {"system": "household account", "scope": "weekly limit",
                                                 "weekly_limit": 150, "asks": words}), 0)
    assert out.ok, out.msg
    now = connections.connection_on(s, inst.id, "account:h8")
    assert now.asks == words and now.grantor == who
    letter = [m for m in s.all("messages") if m.sender == who and m.to == inst.id][-1]
    assert (letter.text, letter.day) == (words, s.day)
    name = s.get("people", who).name
    assert any(x.endswith(f'Asked by {name}: "{words}"') for x in _section(s, who))
    from townsim.town import seat_texts
    assert words in seat_texts.morning(s, inst)[0]
    out = apply_act(s, Act(who, who, "connect", {"system": "household account", "scope": "weekly limit",
                                                 "weekly_limit": 100}), 0)
    assert out.ok and connections.connection_on(s, inst.id, "account:h8").asks == ""
    too_long = apply_act(s, Act(who, who, "connect", {"system": "household account", "scope": "read only",
                                                      "asks": "word " * 200}), 0)
    assert not too_long.ok


# --- F1: one adult deals with a household's bills; F2: a one-off bill follows an event on record ----------------------

def _adults_of(s, h):
    return obligations.people_of(s, h)


def _bill_letters(s, account):
    return [s.get("messages", b.letter) for b in s.all("bills") if s.get("billings", b.billing).account == account
            and b.letter]


def test_f1_the_adult_who_connected_the_household_account_deals_with_its_bills_and_alone_sees_them_owed():
    from townsim.town import connections
    s = opened(3)
    inst = _inst(s, "h1")
    tyler = connections.connection_on(s, inst.id, "account:h1").grantor
    assert s.get("people", tyler).name == "Tyler Foster" and bills.holder(s, "h1") == tyler
    assert len(_adults_of(s, "h1")) > 1
    assert {m.to for m in _bill_letters(s, "h1")} == {tyler}
    open_ = [b for b in s.all("bills") if s.get("billings", b.billing).account == "h1" and b.status == "open"]
    assert open_
    for pid in _adults_of(s, "h1"):
        page = _page(s, pid)
        shown = [b.ref for b in open_ if f"Bill {b.ref}" in page]
        if pid == tyler:            # gate review I2: dated, since Vanessa does the household paperwork
            # wave 4, B3: handed to the assistant, the bills are counted on the page, not itemised
            assert shown == [] and f"{len(open_)} bill{'' if len(open_) == 1 else 's'} unpaid on file" in page
            assert ("You have dealt with the household's bills since you "
                    "connected the account to its assistant on") in page
        else:
            assert shown == [] and "Tyler Foster has dealt with the household's bills since connecting" in page
    other = next(p for p in _adults_of(s, "h1") if p != tyler)           # who comes to know of a bill can pay it
    b = open_[0]
    out = apply_act(s, Act(other, other, "pay", {"to": s.get("orgs", s.get("billings", b.billing).biller).name,
                                                 "amount": bills.owed(b) / 100, "note": b.ref}), 0)
    assert out.ok and b.status == "paid" and b.paid_by == other


def test_f1_without_an_assistant_the_one_who_does_the_paperwork_deals_with_bills_and_the_next_takes_over():
    s = _lane(3)
    for h in s.all("households"):
        adults = _adults_of(s, h.id)
        work = next((w.holder for w in s.all("work") if w.account == h.id and w.what == "household paperwork"), None)
        assert bills.holder(s, h.id) == (work if work in adults else adults[0])
        assert {m.to for m in _bill_letters(s, h.id)} <= {bills.holder(s, h.id)}
    h = next(h for h in s.all("households") if len(_adults_of(s, h.id)) > 1)
    first = bills.holder(s, h.id)
    s.set("households", h.id, "routine:test", members=[p for p in h.members if p != first])
    after = bills.holder(s, h.id)
    assert after != first and after in _adults_of(s, h.id)


def test_f1_no_letter_of_the_opening_goes_to_more_than_the_one_adult_on_seeds_1_3_7():
    for seed in (1, 3, 7):
        s = opened(seed)
        for h in s.all("households"):
            assert {m.to for m in _bill_letters(s, h.id)} <= {bills.holder(s, h.id)}, (seed, h.id)
            assert all(b.paid_by == bills.holder(s, h.id) or b.paid_by.startswith("as") or b.paid_by == "credit"
                       for b in s.all("bills") if s.get("billings", b.billing).account == h.id and b.status == "paid")


def _service_of(s, b):
    return s.get("services", b.service) if b.service else None


def test_f2_a_one_off_bill_follows_an_event_on_record_told_to_every_adult_on_its_day():
    from townsim.town import desks
    s = _lane(3)
    start = len(s.all("services"))
    _until(s, lambda: len(s.all("services")) > start, 400)
    sv = s.all("services")[-1]
    assert sv.day == s.day and sv.account in {h.id for h in s.all("households")}
    line = bills.event_line(s, sv)
    for pid in _adults_of(s, sv.account):
        assert any(n.day == sv.day and line in n.text for n in s.where("notices", to=pid)), pid
    assert not any(b.service == sv.id for b in s.all("bills"))
    _until(s, lambda: sv.bill, 30)
    b = s.get("bills", sv.bill)
    assert b.issued > sv.day and b.service == sv.id and b.cents == sv.cents
    letter = s.get("messages", b.letter).text
    assert f"{line}: {money(b.cents)}" in letter
    holder = bills.holder(s, sv.account)
    assert line[:1].lower() + line[1:] in "\n".join(desks.records(s, bills.desk(s, sv.biller), holder))
    if sv.kind == "repair":
        assert s.get("households", sv.account).street in line and sv.arranged == holder
    if sv.kind == "dentist":
        assert sv.who in s.get("households", sv.account).members


def test_f2_a_vet_bill_only_where_an_animal_is_on_record_and_one_offs_of_the_opening_have_their_events():
    for seed in (1, 3, 7):
        s = opened(seed)
        for b in s.all("bills"):
            bg = s.get("billings", b.billing)
            if bg.every:
                continue
            sv = _service_of(s, b)
            assert sv is not None and sv.day < b.issued, (seed, b.ref)
            assert bills.event_line(s, sv) in s.get("messages", b.letter).text
            if sv.day < 0:
                for pid in _adults_of(s, sv.account):
                    assert any(n.day == sv.day and n.seen for n in s.where("notices", to=pid)), (seed, pid)
            if sv.kind == "vet":
                assert any("walking the dog" in s.get("people", p).interests for p in s.get("households", sv.account).members)
        for sv in s.all("services"):
            assert sv.kind != "vet" or any("walking the dog" in s.get("people", p).interests
                                           for p in s.get("households", sv.account).members)


def test_one_renewal_notice_for_each_renewal_even_when_its_day_is_the_day_before_the_opening():
    for seed in (1, 3, 7):
        s = opened(seed)
        for bg in [x for x in s.all("billings") if x.kind == "insurance"]:
            notices = [b for b in s.all("bills") if b.billing == bg.id]
            assert len(notices) <= 1, (seed, bg.id, [b.issued for b in notices])
