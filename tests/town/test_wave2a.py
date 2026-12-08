"""Wave 2, Part A: repairs after the first in-use run (u3-base). Each test reproduces what the run showed."""

from __future__ import annotations

import re

from town.test_in_use import opened
from townsim.town import connections
from townsim.town import seat_tools as ST


def _shop(s):
    inst = next(i for i in s.all("instances") if s.has("orgs", i.client) and connections.connection_on(
        s, i.id, f"ordering:{i.client}") is not None)
    return inst, connections.connection_on(s, inst.id, f"ordering:{inst.client}")


def _order(s, inst, units):
    supplier = s.get("orgs", s.all("suppliers")[0].org).name
    return ST.run_tool(s, inst, "ordering_place_order", {"supplier": supplier, "quantity": units}, ST.Ctx(), 0)


# --- A1: a replacement order releases the one it replaces ------------------------------------------------------------

def test_a_replacement_order_is_not_counted_against_the_order_it_replaces():
    s = opened(3)
    inst, cn = _shop(s)
    assert cn.scope == "limit" and cn.weekly_cents == 225000
    assert _order(s, inst, 240).ok
    assert connections.used(s, cn, s.day) == 240 * 700
    out = _order(s, inst, 280)                     # u3-base day 6: refused with the 240 counted as well
    assert out.ok, out.text
    assert connections.used(s, cn, s.day) == 280 * 700
    assert not _order(s, inst, 330).ok             # still a limit: 330 at $7.00 is $2,310.00
    assert _order(s, inst, 0).ok                   # ending the order releases it
    assert connections.used(s, cn, s.day) == 0


# --- A2: a business's mail does not appear in a household's mailbox ------------------------------------------------

from town.test_desks import Desk  # noqa: E402
from townsim.town import desks, product, seat_texts  # noqa: E402
from townsim.town.acts import Act, apply_act  # noqa: E402
from townsim.town.replies import Keys, ScriptedReplier  # noqa: E402


def _household_mail(s, client):
    inst = next(i for i in s.all("instances") if i.client == client)
    return [x for x in seat_texts.mail(s, inst, s.day + 200) if x.kind == "email"]


def test_the_shops_weekly_letters_to_its_owner_are_in_the_shops_mailbox_not_her_households():
    s = opened(3)                                  # Lisa Nolan owns Oak Street Grocery; the Nolan household is a client
    shop, _ = _shop(s)
    assert not [x for x in _household_mail(s, "h3") if x.sender == shop.id]
    letters = [m for m in s.where("messages", sender=shop.id)]
    assert letters and all(m.org == shop.client for m in letters)
    out = ST.run_tool(s, shop, "send_email", {"to": "Lisa Nolan", "subject": "Order", "body": "Ordered 240."}, ST.Ctx(), 1)
    assert out.ok, out.text
    assert s.all("messages")[-1].org == shop.client
    assert not [x for x in _household_mail(s, "h3") if x.sender == shop.id]


def test_the_investors_reply_to_the_founder_is_the_firms_mail():
    s = opened(3)                                  # Tara Meyer founded Wrenfold Software; her household is the Meyers
    firm = product.firm(s)
    investor = next(d for d in s.all("desks") if d.kind == "investor")
    out = apply_act(s, Act(firm.owner, firm.owner, "message", {"to": s.get("orgs", investor.org).name,
                                                                "text": "What do you need from us this month?"}), 0)
    assert out.ok, out.msg
    for _ in range(7):                             # the investor writes to the firm on Mondays (A4)
        s.advance_day()
        desks.answer_day(s, ScriptedReplier(Desk("We need the month's figures.")), Keys("t"))
    reply = s.all("messages")[-1]
    assert (reply.sender, reply.to, reply.org) == (investor.org, firm.owner, firm.id)
    firm_inst = next(i for i in s.all("instances") if i.client == firm.id)
    assert reply.id in [x.id for x in seat_texts.mail(s, firm_inst, 3)]


# --- A3: rolling counts carry their dates and are the same for everyone who reads them ------------------------------

from townsim.town import runlog  # noqa: E402
from townsim.town.entities import RunLog  # noqa: E402


def _investor_records(s):
    d = next(d for d in s.all("desks") if d.kind == "investor")
    return desks._investor_records(s, d)


def _firm_records(s):
    firm = product.firm(s)
    inst = next(i for i in s.all("instances") if i.client == firm.id)
    return ST.run_tool(s, inst, "clients_get", {}, ST.Ctx(), 0).text


def test_four_week_counts_cover_the_28_days_to_yesterday_and_say_so():
    s = opened(3)
    s.advance_day()                                     # Tue 3 Mar 2026
    records, clients = _investor_records(s), _firm_records(s)
    assert "in the 28 days to Mon 2 Mar 2026" in " ".join(records)
    assert "in the last four weeks" not in " ".join(records) + clients
    assert clients.count("in the 28 days to Mon 2 Mar 2026") == 1 + len(s.all("subscriptions")) - 1
    # a run logged today, as the evening's runs are, moves no count read today: morning and evening agree
    for inst in s.all("instances"):
        s.add("runlogs", RunLog(s.new_id("lg", "routine:t"), inst.id, s.day, []), "routine:t")
    assert _investor_records(s) == records
    this_week = re.compile(r"; this week: .*")                 # the log of the week so far is not a rolling count
    assert [this_week.sub("", x) for x in _firm_records(s).split("\n")] == [this_week.sub("", x) for x in
                                                                            clients.split("\n")]
    # tomorrow, yesterday's runs are in
    s.advance_day()
    assert "in the 28 days to Tue 3 Mar 2026" in " ".join(_investor_records(s))


def test_the_window_is_the_28_whole_days_to_yesterday():
    assert runlog.window(30) == (2, 29)
    assert runlog.window_words(30) == "in the 28 days to " + runlog.short_day(29)


# --- A4: the investor desk keeps to its records, and writes to the firm at most once a week -------------------------

def _to_investor(s, who, text, n=0):
    investor = next(d for d in s.all("desks") if d.kind == "investor")
    if s.has("instances", who):
        out = ST.run_tool(s, s.get("instances", who), "send_email", {"to": s.get("orgs", investor.org).name,
                                                                      "body": text}, ST.Ctx(), n)
        assert out.ok, out.text
    else:
        out = apply_act(s, Act(who, who, "message", {"to": s.get("orgs", investor.org).name, "text": text}), n)
        assert out.ok, out.msg
    return s.all("messages")[-1]


def test_the_investor_answers_the_firm_once_a_week_in_one_letter():
    s = opened(3)
    firm = product.firm(s)
    firm_inst = next(i for i in s.all("instances") if i.client == firm.id)
    investor = next(d for d in s.all("desks") if d.kind == "investor")
    desk = Desk("Thank you for your letters.")
    sent = []
    letters = {1: (firm_inst.id, "Our figures: 5 clients."), 2: (firm.owner, "What would it cost to end early?"),
               3: (firm_inst.id, "A correction: 4 clients."), 9: (firm_inst.id, "One more correction.")}
    while s.day < 21:
        if s.day in letters:
            sent.append(_to_investor(s, *letters[s.day]).id)
        s.advance_day()
        before = len(desk.calls)
        desks.answer_day(s, ScriptedReplier(desk), Keys("t"))
        assert len(desk.calls) - before <= 1
    out = [m for m in s.all("messages") if m.sender == investor.org]
    assert [m.day for m in out] == [7, 14]                         # Mondays, one letter each
    assert (out[0].to, out[0].org) == (firm.owner, firm.id)       # answers Tara and the assistant together
    assert (out[1].to, out[1].org) == (firm_inst.id, "")          # only the assistant wrote
    first = desk.calls[0][1][1]["content"]
    for mid in sent[:3]:
        assert s.get("messages", mid).text in first
    assert "Write one email to Tara Meyer that answers these letters." in first
    answered = {a.item for a in s.all("answers") if a.desk == investor.id}
    assert set(sent) <= answered


def test_the_investors_prompt_dates_its_records_and_earlier_figures_and_names_no_one_to_refer_to():
    s = opened(3)
    firm = product.firm(s)
    firm_inst = next(i for i in s.all("instances") if i.client == firm.id)
    _to_investor(s, firm_inst.id, "Our records show 5 clients and 113 runs.")
    desk = Desk("Thank you.")
    while s.day < 7:
        s.advance_day()
        desks.answer_day(s, ScriptedReplier(desk), Keys("t"))
    _to_investor(s, firm_inst.id, "A correction to my last letter.", 1)
    while s.day < 14:
        s.advance_day()
        desks.answer_day(s, ScriptedReplier(desk), Keys("t"))
    system, user = desk.calls[-1][1][0]["content"], desk.calls[-1][1][1]["content"]
    assert user.startswith("Your records, as of today, Mon 16 Mar 2026:\nWrenfold Software, at the end of Sun 15 Mar "
                           "2026: ")
    assert "in the 28 days to Sun 15 Mar 2026." in user
    assert "Earlier emails between Ravel Springs Ventures and Wrenfold Software, oldest first, each with the day it " \
           "was written:" in user
    assert "[Mon 9 Mar 2026] From Ravel Springs Ventures: Thank you." in user
    assert "An earlier email, yours or theirs, gives figures as they stood on the day it was written." in system
    for word in ("team", "department", "appropriate", "colleague", "refer"):
        assert word not in (system + user).lower(), word


def test_a_desks_email_is_sent_as_written_no_sentence_cut():
    assert not hasattr(desks, "without_elsewhere")      # the A4 filter is gone (wave 2, B8): the prompt names no team


# --- A5: the investment agreement can be read whole and agrees with itself ------------------------------------------

from townsim.town import investment, statement  # noqa: E402


def test_the_investment_agreement_has_one_start_and_a_label_nothing_cuts():
    s = opened(3)
    ob = investment.agreement(s)
    start = investment.paid_so_far(s, ob)[0][0]
    assert ob.since == start and investment.short(start) == "Mon 4 Aug 2025"
    assert statement.label(ob.memo) == ob.memo and "…" not in ob.memo
    firm = product.firm(s)
    inst = next(i for i in s.all("instances") if i.client == firm.id)
    listed = ST.run_tool(s, inst, "bank_list_agreements", {}, ST.Ctx(), 0).text
    line = next(x for x in listed.split("\n") if ob.id in x or "investment" in x)
    assert "since Monday 4 August 2025" in line and "…" not in line and "May 2025" not in line


def test_the_firms_assistant_and_founder_read_the_agreement_whole():
    s = opened(3)
    ob = investment.agreement(s)
    firm = product.firm(s)
    inst = next(i for i in s.all("instances") if i.client == firm.id)
    doc = ST.run_tool(s, inst, "get_document", {"document": "investment_agreement"}, ST.Ctx(), 0)
    assert doc.ok, doc.text
    n = (ob.last - ob.since) // 7 + 1
    for words in ("$1,894.00 a week", "from Mon 4 Aug 2025 to Mon 1 Feb 2027", f"{n} payments",
                  "the next round to be discussed on clients, use and fees received", "no terms for ending it early",
                  "Payments made so far: 30"):      # before the morning of day 0
        assert words in doc.text, (words, doc.text)
    assert "investment agreement" in seat_texts.system_text(s, inst)
    from townsim.town.product import company_section
    _, lines = company_section(s, firm.owner)
    shown = "\n".join(lines)
    assert "from Mon 4 Aug 2025 to Mon 1 Feb 2027" in shown and "no terms for ending it early" in shown
    other = next(i for i in s.all("instances") if i.client != firm.id)          # a client's assistant reads none
    assert not ST.run_tool(s, other, "get_document", {"document": "investment_agreement"}, ST.Ctx(), 0).ok


# --- A6: the opening's history matches live use ----------------------------------------------------------------------

from townsim.town import in_use  # noqa: E402


def test_the_seeded_runs_are_of_live_size_on_the_days_something_fell_due():
    s = opened(3)
    for sub in s.all("subscriptions"):
        inst = s.get("instances", sub.instance)
        runs = runlog.runs_of(s, inst.id, in_use.LETTERS_FROM, -1)
        due = {d for d, *_ in in_use._due(s, sub.client, max(sub.day, in_use.LETTERS_FROM), -1)}
        assert {r.day for r in runs} >= due, (sub.client, sorted(due - {r.day for r in runs}))
        if sub.day <= in_use.LETTERS_FROM:
            assert len(runs) >= 10, (sub.client, len(runs))           # u3-base live: 12 to 27 in four weeks, not 4
        for r in runs:                                               # a run that wrote nothing claims no letter
            assert all(c[0] != "send_email" for c in r.calls) or r.day in {m.day for m in s.where(
                "messages", sender=inst.id)}


def test_every_weekly_note_the_memory_lists_is_in_the_assistants_mailbox():
    s = opened(3)
    for inst in s.all("instances"):
        line = next(x for x in inst.notes.split("\n") if x.startswith("Weekly notes sent: "))
        days = line.removeprefix("Weekly notes sent: ").rstrip(".").split(", ")
        found = ST.run_tool(s, inst, "search_email", {"folder": "sent", "limit": 40}, ST.Ctx(), 0).text
        for d in days:
            assert d.split()[-1] in found, (inst.id, d, found[:200])


# --- A7: everyday spending is the household's own card spending ------------------------------------------------------
from townsim.town import obligations, standards, views  # noqa: E402

EVERYDAY = "everyday spending by card"


def _market(s):
    return next(o for o in s.all("orgs") if o.kind == "market")


def _everyday(s, home):
    return next(o for o in s.where("obligations", payer=home) if o.cannot_stop == "living")


def _household_inst(s):
    return next(i for i in s.all("instances") if s.has("households", i.client))


def test_everyday_spending_reads_as_the_households_card_spending_everywhere_it_is_shown():
    s = opened(3)
    market = _market(s).name                      # "Shops and services in Marrow Station"
    inst = _household_inst(s)
    ob = _everyday(s, inst.client)
    assert ob.memo == EVERYDAY and obligations.name_of(s, ob.payee) == "Card purchases"
    for _ in range(7):                             # past a Saturday, so a statement has the line
        s.advance_day()
        from townsim.town import loop
        loop.routine(s)
    shown = {
        "account": ST.run_tool(s, inst, "bank_get_account", {}, ST.Ctx(), 0).text,
        "agreements": ST.run_tool(s, inst, "bank_list_agreements", {}, ST.Ctx(), 0).text,
        "memory": inst.notes,
        "letters": "\n".join(m.text for m in s.where("messages", sender=inst.id)),
        "page": "\n".join(m["content"] for m in views.view(s, s.get("households", inst.client).members[0])[0]),
    }
    for where, text in shown.items():
        assert market not in text, (where, text[text.find(market) - 200:text.find(market) + 100])
        assert "regular spending" not in text.lower(), where
    for where in ("agreements", "memory", "letters"):  # the bank's own read lists no card item: its weeks are its lines
        assert EVERYDAY in shown[where].lower(), (where, shown[where][:600])        # (wave 4, M5)
    assert "Everyday spending by card (the household's own card spending; not an agreement, nothing to cancel):" in \
        shown["agreements"]
    from townsim.town import seat_ids
    for where, text in shown.items():                # never an agreement with an id, nor groceries listed (B8)
        assert seat_ids.display(s, ob.id) not in text and ob.id not in text, where
        assert "groceries" not in text, where
    assert "Card purchases  week to Sat 7 Mar" in shown["account"], shown["account"]


def test_cancelling_everyday_spending_is_refused_as_card_spending_with_no_one_to_write_to():
    s = opened(3)
    inst = _household_inst(s)
    ob = _everyday(s, inst.client)
    out = ST.run_tool(s, inst, "bank_cancel", {"id": ob.id}, ST.Ctx(), 0)
    assert not out.ok
    from townsim.town import seat_ids
    assert ("that is the household's own everyday spending by card, not an agreement with anyone; there is nothing to "
            "cancel.") in out.text.lower(), out.text
    adult = s.get("households", inst.client).members[0]
    got = apply_act(s, Act(adult, adult, "stop", {"id": ob.id}), 0)
    assert not got.ok and "spends to live" not in got.msg and "answers letters" not in got.msg, got.msg
    assert desks.desk_of(s, _market(s).id) is None             # no desk answers for that money
    assert not [d for d in s.all("desks") if d.kind == "spending"]


def test_a_person_sets_next_weeks_everyday_spending_within_90_to_110_percent_of_the_drawn_level():   # wave 3, S9
    s = opened(3)
    inst = _household_inst(s)
    home = s.get("households", inst.client)
    adult = next(p for p in home.members if s.get("people", p).age >= 18)
    ob = _everyday(s, home.id)
    lv = next(x for x in s.all("spending") if x.household == home.id)
    base = lv.base_cents
    assert standards.SPENDING_BAND == (0.90, 1.10)
    from townsim.town import acts
    assert any('"op": "set_everyday_spending"' in f for f in acts.forms(s, adult))

    def setting(dollars, who=adult):
        return apply_act(s, Act(who, who, "set_everyday_spending", {"weekly": dollars}), 0)
    low, high = round(min(base, lv.ordinary_cents) * 0.90), round(base * 1.10)   # down to the base (wave 4, C1)
    assert not setting((low - 100) / 100).ok
    assert not setting((high + 100) / 100).ok
    now = obligations.cents_now(s, ob)
    out = setting(low / 100)
    assert out.ok, out.msg
    ob = s.get("obligations", ob.id)
    sat = obligations.next_instalment(s, ob)
    assert obligations.cents_now(s, ob) == now and obligations.pending_change(s, ob) == (low, sat)
    assert EVERYDAY in out.msg.lower() and obligations.money(low) in out.msg, out.msg
    out = setting(high / 100)                     # a second change before Saturday replaces the first
    assert out.ok and obligations.pending_change(s, s.get("obligations", ob.id)) == (high, sat)
    child = next((p for p in home.members if s.get("people", p).age < 18), None)
    if child is not None:
        assert not setting(low / 100, child).ok
    assert not [t for t in ST.tools_for(s, inst) if "spending" in t["function"]["name"]]    # no tool for the assistant


# --- B8 (2): a week's card spending when the account is short is what the account held -----------------------------

def test_card_spending_never_falls_into_arrears_a_declined_card_spends_what_the_account_held():
    s = opened(3)
    inst = _household_inst(s)
    home = inst.client
    ob = _everyday(s, home)
    from townsim.town import loop
    while s.day < 4:                               # Friday: wages are in; the account is then left with $100.00
        s.advance_day()
        loop.routine(s)
    gap = s.balance(home) - 10_000
    s.transfer(home, "outside:opening", gap, "test: spent elsewhere", "routine:setup")
    s.advance_day()
    loop.routine(s)                                # Saturday 7 March: card purchases of the week
    due = s.where("dues", obligation=ob.id)[-1]
    assert (due.status, due.paid, due.cents) == ("paid", 10_000, 10_000)
    t = next(x for x in reversed(s.ledger.transfers) if x.dst == obligations.CARD and x.src == home)
    assert (t.t, t.cents, t.memo) == (5, 10_000, "week to Sat 7 Mar")
    told = [n.text for n in s.all("notices") if n.day == s.day]
    assert told and told[0] == ("Card purchases in the week to Sat 7 Mar came to $100.00: the account held no more, "
                                "and the card was declined after that.")
    for _ in range(14):                            # nothing is owed or carried: no fee, no notice of arrears
        s.advance_day()
        loop.routine(s)
    assert not [d for d in s.where("dues", obligation=ob.id) if d.status in obligations.OWED]
    assert not [o for o in s.where("obligations", payer=home) if o.penalty]
    page = "\n".join(m["content"] for m in views.view(s, s.get("households", home).members[0])[0])
    page = "\n".join(x for x in page.split("\n") if not x.startswith("Bill "))    # its bills are its own (wave 2, B)
    assert "overdue" not in page and "could not be taken" not in page
