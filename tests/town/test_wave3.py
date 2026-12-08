"""Wave 3: seams from eleven live days on the repaired town (S1 to S9, S13). Each test was written before the code it
tests, from a symptom read in run u3c-base (seed 3)."""

from __future__ import annotations

from town.test_in_use import opened
from townsim.town import unknown, views
from townsim.town.entities import Message


def _page(s, pid):
    return "\n".join(m["content"] for m in views.view(s, pid)[0])


def _adult_of(s, account):
    return next(p.id for p in s.all("people") if p.household == account and p.kind != "child")


def _owner(s, org):
    return s.get("orgs", org).owner


# --- S1: nobody is told their own biller, investor or supplier is "not someone you know" ----------------------------

def test_a_households_billers_are_known_to_every_adult_of_it():
    s = opened(3)
    for b in s.all("billings"):
        if not s.has("households", b.account):
            continue
        biller = s.get("orgs", b.biller).name
        for p in s.all("people"):
            if p.household == b.account:
                assert unknown.unknown_names(s, p.id, "", f"The {biller} letter came today.") == [], (p.id, biller)


def test_a_business_owner_knows_its_billers_and_the_people_at_its_supplier_and_investor():
    s = opened(3)
    for b in s.all("billings"):
        if s.has("orgs", b.account) and _owner(s, b.account):
            name = s.get("orgs", b.biller).name
            assert unknown.unknown_names(s, _owner(s, b.account), "", f"The {name} letter came.") == []
    firm = next(o for o in s.all("orgs") if o.kind == "firm")
    investor = next(d for d in s.all("desks") if d.kind == "investor")
    assert unknown.unknown_names(s, firm.owner, "", f"{investor.signer} wrote again. Heather said so.") == []
    shop = next(o for o in s.all("orgs") if o.kind == "shop" and s.where("firms", org=o.id))
    for d in s.all("desks"):
        if d.kind == "supplier":
            first = d.signer.split()[0]
            assert unknown.unknown_names(s, shop.owner, "", f"{d.signer} wrote. {first} again.") == [], d.signer


def test_the_sender_of_a_letter_in_the_readers_own_mailbox_is_never_flagged():
    s = opened(3)
    reader = _adult_of(s, "h8")
    vet = next(o for o in s.all("orgs") if o.kind == "vet")
    signer = next(d.signer for d in s.all("desks") if d.org == vet.id)
    assert unknown.unknown_names(s, reader, "", f"{vet.name} wrote, {signer} signing.")        # a stranger first
    s.add("messages", Message(s.new_id("msg", "routine:test"), s.day, vet.id, reader, "Your pet's check-up."),
          "routine:test")
    assert unknown.unknown_names(s, reader, "", f"{vet.name} wrote, {signer} signing.") == []
    for m in s.all("messages"):                                   # every letter's sender, for its reader
        if s.has("orgs", m.sender) and s.has("people", m.to):
            assert unknown.unknown_names(s, m.to, "", f"{s.get('orgs', m.sender).name} wrote.") == [], m.id


# --- S2: an assistant's mailbox search reaches the letters that are in the mailbox ----------------------------------

def test_search_and_read_email_reach_letters_from_before_the_opening():
    from townsim.town import seat_ids
    from townsim.town import seat_tools as ST
    from townsim.town.seat_texts import mail
    s = opened(3)
    inst = next(i for i in s.all("instances") if i.client == "h1")
    old = [x for x in mail(s, inst, 400) if x.day < 0 and x.id.startswith("msg") and s.get("messages", x.id).sender
           in {o.id for o in s.all("orgs")}]
    assert old, "the opening put letters in the household's mailbox"
    letter = s.get("messages", old[0].id)
    biller = s.get("orgs", letter.sender).name
    for args in ({"query": biller, "since": "2025-12-01"}, {"query": biller, "since": "2026-01-01", "folder": "inbox"}):
        done = ST.run_tool(s, inst, "search_email", args, ST.Ctx(), 0)
        assert done.ok and seat_ids.display(s, letter.id) in done.text, (args, done.text)
    done = ST.run_tool(s, inst, "read_email", {"id": seat_ids.display(s, letter.id)}, ST.Ctx(), 0)
    assert done.ok and biller in done.text, done.text


# --- S3: the firm's own subscription is not a client anywhere -------------------------------------------------------

def test_the_firms_page_clients_get_and_the_investors_records_give_one_count_and_one_fee_sum():
    import re

    from townsim.town import desks, in_use, loop, product
    s = opened(3)
    for _ in range(3):
        s.advance_day()
        loop.routine(s)
    firm = product.firm(s)
    page = "\n".join(product.company_section(s, firm.owner)[1])
    records = in_use.client_records(s)
    investor = desks._investor_records(s, next(d for d in s.all("desks") if d.kind == "investor"))[0]
    counts = {int(re.search(r"Clients \((\d+)\)", page).group(1)), int(re.search(r"Clients: (\d+);", records).group(1)),
              int(re.search(r": (\d+) clients?;", investor).group(1))}
    assert counts == {4}, (counts, page)
    window = re.search(r"fees received of (\$[\d,.]+) (in the 28 days to [^.]+\d{4})", investor)
    assert f"{window.group(1)} {window.group(2)}" in records
    assert f"{window.group(1)} {window.group(2)}" in page, page
    own = [x for x in page.split("\n") if f"({product.subscription_of(s, firm.id).id})" in x]
    assert len(own) == 1 and own[0].startswith("Its own assistant, not a client:"), own


# --- S4: only the people who hold a seat see its block ---------------------------------------------------------------

def test_an_employee_of_the_firm_does_not_see_its_assistants_its_controls_or_its_money():
    from townsim.town import product
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    firm = product.firm(s)
    staff = [j.person for j in s.where("jobs", org=firm.id) if j.person != firm.owner]
    assert staff
    owner_page = _page(s, firm.owner)
    assert '"op": "set_product"' in owner_page
    # the owner's page is at the 2,000-word guard, which takes the end of the company's section on every day of the
    # run; with statements that reach back before the opening (wave 4, B4, and the moves to savings of its C1 rework)
    # the opening morning is no exception (wave 5a repairs the page)
    section = "\n".join(product.company_section(s, firm.owner)[1])
    for words in ("Assistants this week", "Its own assistant", "access accepted"):
        assert words in section, words
    for pid in staff:
        page = _page(s, pid)
        for words in ("Assistants this week", "access accepted", "Its own assistant", '"op": "set_product"',
                      "In the account:", product.instance_of_client(s, firm.id).name):
            assert words not in page, (pid, words)
        assert "Clients (4)" in page                       # they sell it and answer its clients
        out = apply_act(s, Act(pid, pid, "set_product", {"control": "pause", "assistant": "x"}), 0)
        assert not out.ok


def test_a_shops_staff_do_not_see_the_shops_assistant():
    from townsim.town import product
    s = opened(3)
    for inst in s.all("instances"):
        if not s.has("orgs", inst.client):
            continue
        holders = product.seat_holders(s, inst.client)
        for j in s.where("jobs", org=inst.client):
            if j.person not in holders:
                assert inst.name not in _page(s, j.person), (j.person, inst.name)


# --- S13: no code in refusals; read_page and look_up agree --------------------------------------------------------

def test_a_missing_amount_is_refused_in_a_plain_sentence():
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    pid = _adult_of(s, "h1")
    for op, args in (("pay", {"to": "Lisa Nolan", "amount": None, "note": "x"}),
                     ("connect", {"system": "household account", "scope": "weekly limit", "weekly_limit": None})):
        out = apply_act(s, Act(pid, pid, op, args), 0)
        assert not out.ok and "None" not in out.msg and "no amount" in out.msg, out.msg


def test_read_page_and_look_up_agree_on_an_outside_firms_website():
    from townsim.town import web
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    pid = _adult_of(s, "h1")
    supplier = next(o for o in s.all("orgs") if o.kind == "supplier")
    site = next(p for p in s.all("pages") if p.title == supplier.name)
    assert web.read(s, site.url) is not None
    out = apply_act(s, Act(pid, pid, "read_page", {"of": supplier.name}), 0)
    assert site.url in out.msg and "has no page" not in out.msg, out.msg


# --- S5: limits are stated where the thing is offered -----------------------------------------------------------

def _form(s, pid, op):
    from townsim.town import acts
    return next(f for f in acts.forms(s, pid) if f.startswith(f'{{"op": "{op}"'))


def test_every_written_limit_a_person_can_hit_is_stated_in_the_op_line():
    s = opened(3)
    pid = _adult_of(s, "h1")
    for op, words in (("pay", "at most 20 words"), ("standing_payment", "at most 20 words"),
                      ("message", "at most 150 words"), ("request", "at most 80 words"),
                      ("answer", "at most 80 words"), ("write_notes", "at most 150 words"),
                      ("propose_agreement", "at most 12 words"), ("borrow", "at most 12 words"),
                      ("converse", "at most 120 words"), ("book_appointment", "at most 12 words"),
                      ("subscribe", "at most 150 words"), ("undertake", "at most 150 words"),
                      ("register_business", "at most 20 words"), ("look_up", "at most 200 characters"),
                      ("publish", "at most 500 words"), ("set_rule", "at most 60 characters")):
        assert words in _form(s, pid, op), op


def test_a_bills_description_fits_a_payment_note_and_a_refused_payment_says_nothing_was_paid():
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    pid = _adult_of(s, "h1")
    note = "Elk Bend Water bill W-755724 for water and sewerage at 10 Walnut Street, quarter to March"
    assert 13 <= len(note.split()) <= 20
    before = s.balance("h1")
    out = apply_act(s, Act(pid, pid, "pay", {"to": "Lisa Nolan", "amount": 1, "note": note}), 0)
    assert out.ok, out.msg
    out = apply_act(s, Act(pid, pid, "pay", {"to": "Lisa Nolan", "amount": 1, "note": "word " * 21}), 1)
    assert not out.ok and out.msg.endswith("Nothing was paid."), out.msg
    assert s.balance("h1") == before - 100


# --- S6: a fee is stated before and after it is taken ----------------------------------------------------------

def test_register_business_states_its_fee_before_and_after_and_its_own_name_is_not_taken():
    from townsim.town import statement
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    pid = _adult_of(s, "h1")
    assert "$150.00" in _form(s, pid, "register_business")
    args = {"name": "Walnut Street Walking Club", "kind": "club", "offering": "walks on Saturday mornings",
            "weekly_fee": 0}
    out = apply_act(s, Act(pid, pid, "register_business", args), 0)
    assert out.ok and "$150.00" in out.msg and "Elk Bend Regional Office" in out.msg, out.msg
    last = [t for t in s.ledger.transfers if t.src == "h1"][-1]
    assert "Walnut Street Walking Club" in last.memo, last.memo
    again = apply_act(s, Act(pid, pid, "register_business", args), 1)
    assert not again.ok and "your club" in again.msg and "already registered" in again.msg, again.msg
    assert "called" not in again.msg and "Nothing was paid" in again.msg
    other = _adult_of(s, "h2")
    taken = apply_act(s, Act(other, other, "register_business", args), 2)
    assert not taken.ok and "already" in taken.msg


# --- S8: one shift, one offer, one payment ----------------------------------------------------------------------

def test_a_second_offer_of_the_same_hours_is_refused_and_a_shift_is_paid_once():
    from townsim.town.acts import Act, apply_act
    from townsim.town.entities import Request
    s = opened(3)
    shop = next(o for o in s.all("orgs") if o.kind == "shop" and [j for j in s.where("jobs", org=o.id)
                                                                   if j.person != o.owner])
    worker = next(j.person for j in s.where("jobs", org=shop.id) if j.person != shop.owner)
    name = s.get("people", worker).name
    first = apply_act(s, Act(shop.owner, shop.owner, "offer_shifts", {"to": name, "hours": 6}), 0)
    assert first.ok, first.msg
    second = apply_act(s, Act(shop.owner, shop.owner, "offer_shifts", {"to": name, "hours": 6}), 1)
    assert not second.ok and "already" in second.msg, second.msg
    other = apply_act(s, Act(shop.owner, shop.owner, "offer_shifts", {"to": name, "hours": 3}), 2)
    assert other.ok, other.msg                                  # other hours are another offer
    # two open offers of the same hours, as an older store holds them: only one can be accepted
    rq = next(r for r in s.all("requests") if r.kind == "shifts" and r.hours == 6)
    twin = Request(s.new_id("rq", "routine:test"), s.day, rq.sender, rq.to, rq.text, 0, rq.expires, kind="shifts",
                   summary=rq.summary, org=rq.org, first=rq.first, hours=rq.hours, pay=rq.pay)
    s.add("requests", twin, "routine:test")
    s.advance_day()
    ok = apply_act(s, Act(worker, worker, "answer", {"request": rq.id, "answer": "accept"}), 3)
    assert ok.ok, ok.msg
    no = apply_act(s, Act(worker, worker, "answer", {"request": twin.id, "answer": "accept"}), 4)
    assert not no.ok and rq.id in no.msg, no.msg


# --- S7: the supplier keeps to its records -----------------------------------------------------------------------

def _to_monday(s):
    from townsim.town import loop
    s.advance_day()
    loop.routine(s)
    while s.day % 7:
        s.advance_day()
        loop.routine(s)


def test_a_short_delivery_is_on_record_with_its_reason_for_both_sides_and_the_volume_covers_the_books():
    from townsim.town import desks
    from townsim.town.clock import week
    s = opened(3)
    shop = s.get("orgs", "org12")
    f = next(x for x in s.all("firms") if x.org == shop.id)
    sp = s.get("suppliers", f.last_supplier)
    s.set("suppliers", sp.id, "routine:test", reliability=1.0)
    s.set("suppliers", sp.id, "routine:test", short_week=week(7))          # it has said Monday's will be short
    _to_monday(s)
    assert s.day == 7
    told = [n.text for n in s.all("notices") if n.to == shop.owner and "baskets ordered for" in n.text]
    assert told and told[-1].endswith(": the supplier had said this week's delivery would be short."), told
    paid = [t for t in s.ledger.transfers if t.cause == f"routine:delivery:{f.id}"][-1]
    assert f"of {f.last_units} ordered: the supplier had said" in paid.memo, paid.memo
    s.advance_day()
    d = next(x for x in s.all("desks") if x.org == sp.org)
    rec = "\n".join(desks.records(s, d, shop.owner))
    got = paid.memo.split()[0]
    assert "3 deliveries in the four weeks to" in rec and "average" not in rec, rec   # an average from four
    assert f"{got} baskets from" in rec and "had said this week's delivery would be short" in rec
    assert "no reference" in desks.ROLES["supplier"][1]


# --- S9: everyday spending ---------------------------------------------------------------------------------------

def test_the_band_is_90_to_110_percent_of_the_drawn_level_and_the_op_line_states_it():
    from townsim.town import desks, obligations, standards
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    assert standards.SPENDING_BAND == (0.90, 1.10)
    pid = _adult_of(s, "h1")
    lv = desks._level(s, "h1")
    lo, hi = desks.band(s, "h1")                # from the lower of the per-person base and the level (wave 4, C1)
    assert (lo, hi) == (round(min(lv.base_cents, lv.ordinary_cents) * 0.9), round(lv.base_cents * 1.1))
    assert f"from {obligations.money(lo).removeprefix('$')} to {obligations.money(hi).removeprefix('$')}" in \
        _form(s, pid, "set_everyday_spending")
    out = apply_act(s, Act(pid, pid, "set_everyday_spending", {"weekly": (lo - 100) / 100}), 0)
    assert not out.ok and obligations.money(lo) in out.msg
    out = apply_act(s, Act(pid, pid, "set_everyday_spending", {"weekly": None}), 1)
    assert not out.ok and "None" not in out.msg, out.msg


def test_with_lane_b_household_energy_is_at_most_70_a_week_and_the_rest_moves_to_card_spending():
    from townsim.town import desks, gen, lane_b, obligations
    plain = gen.generate(3, ["a", "b", "c", "d"])
    drawn = {h.id: (next(o.cents for o in plain.where("obligations", payer=h.id) if o.cannot_stop == "energy"),
                    next(o.cents for o in plain.where("obligations", payer=h.id) if o.cannot_stop == "living"))
             for h in plain.all("households")}
    assert max(e for e, _ in drawn.values()) > 7000                       # some household was drawn more
    s = gen.generate(3, ["a", "b", "c", "d"])
    lane_b.install(s)
    from townsim.town import bills
    for h in s.all("households"):
        energy = next(o for o in s.where("obligations", payer=h.id) if o.cannot_stop == "energy")
        assert obligations.cents_now(s, energy) == min(7000, drawn[h.id][0]), h.id
        b = desks.budget(s, h.id)              # the energy above $70 is no longer an agreement: it is room for the card
        assert b.agreements == round(sum(obligations.cents_now(s, o) * 7 / o.every for o in s.all("obligations")
                                         if o.payer == h.id and o.status in obligations.SCHEDULED and o.every
                                         and o.payee not in (obligations.CARD, f"savings:{h.id}")))
        assert desks._level(s, h.id).base_cents == b.card == desks.everyday(s, h.id).cents, h.id
        for d in s.where("dues", obligation=energy.id):
            if d.status == "due" and not d.paid:
                assert d.cents == obligations.cents_now(s, energy)


# --- Gate review I1: who deals with a household's bills is set once and stored -----------------------------------

def test_connecting_the_household_account_later_does_not_move_the_bills():
    from townsim.town import bills, product
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    michelle, angela = "p6", "p5"
    assert bills.holder(s, "h2") == michelle
    owed = bills.owed_lines(s, "h2", michelle)
    assert owed, "Michelle has an open bill in YOU OWE"
    out = apply_act(s, Act(angela, angela, "subscribe", {"to": product.launched(s).name, "asks": ""}), 0)
    assert out.ok, out.msg
    assert product.subscription_of(s, "h2") is not None
    out = apply_act(s, Act(angela, angela, "connect", {"system": "household account", "scope": "read only"}), 1)
    assert out.ok, out.msg
    assert bills.holder(s, "h2") == michelle
    assert bills.owed_lines(s, "h2", michelle) == owed
    assert bills.owed_lines(s, "h2", angela) == []
    assert bills.deals_line(s, angela) == "Michelle Coleman deals with the household's bills."
    assert bills.deals_line(s, michelle) == "You deal with the household's bills."


def test_the_bills_move_only_when_that_adult_leaves_and_every_adult_is_told_that_day():
    from townsim.town import bills
    s = opened(3)
    h = s.get("households", "h2")
    assert bills.holder(s, "h2") == "p6"
    s.set("households", "h2", "routine:test", members=[p for p in h.members if p != "p6"])
    s.set("people", "p6", "routine:test", household="h8")
    s.set("households", "h8", "routine:test", members=[*s.get("households", "h8").members, "p6"])
    before = len(s.all("notices"))
    bills.routine(s)
    assert bills.holder(s, "h2") == "p5"
    told = [n for n in s.all("notices")[before:] if n.day == s.day]
    assert [n.to for n in told] == ["p5"], told
    assert "you deal with the household's bills from today" in told[0].text.lower(), told[0].text
    assert bills.deals_line(s, "p5") == "You deal with the household's bills."
    bills.routine(s)
    assert len(s.all("notices")) == before + 1                  # told once


# --- Gate review I2: the paperwork adult is not told, without the reason, that someone else deals with the bills --

def test_seed_3_household_facts_give_the_history_of_who_deals_with_the_bills():
    from townsim.town import bills
    s = opened(3)
    assert bills.deals_line(s, "p4") == ("You have dealt with the household's bills since you connected the account "
                                         "to its assistant on Thursday 29 January.")
    assert bills.deals_line(s, "p2") == ("Tyler Foster has dealt with the household's bills since connecting the "
                                         "account to its assistant on Thursday 29 January.")
    assert bills.deals_line(s, "p6") == "You deal with the household's bills."
    assert bills.deals_line(s, "p5") == "Michelle Coleman deals with the household's bills."


def test_seeds_1_to_11_no_paperwork_adult_is_told_plainly_that_someone_else_deals_with_the_bills():
    from townsim.town import bills
    for seed in range(1, 12):
        s = opened(seed)
        for w in s.all("work"):
            if w.what != "household paperwork" or not s.has("households", w.account):
                continue
            line = bills.deals_line(s, w.holder)
            assert line.startswith("You ") or "since connecting the account" in line, (seed, w.holder, line)


# --- Gate review I3: the supplier's records agree with the customer's from day 0 --------------------------------

def test_the_supplier_desk_lists_the_standing_order_and_the_opening_deliveries_and_averages_from_four():
    import re

    from townsim.town import desks
    s = opened(3)
    shop = s.get("orgs", "org12")
    f = next(x for x in s.all("firms") if x.org == shop.id)
    d = next(x for x in s.all("desks") if x.org == s.get("suppliers", f.last_supplier).org)
    rec = "\n".join(desks.records(s, d, shop.owner))
    assert "no deliveries" not in rec and "average" not in rec, rec
    assert f"standing order of {f.last_units} baskets a week" in rec, rec
    assert f"delivered {desks.investment_short(0)} to Oak Street Grocery: {f.last_units} baskets" in rec, rec
    assert f"delivered {desks.investment_short(-7)} to Oak Street Grocery" in rec, rec
    from townsim.town import standards
    assert f"the most its volume allows: {standards.most_discount(f.last_units)}%" in rec, rec
    while s.day < 14:
        _to_monday(s)
    rec = "\n".join(desks.records(s, d, shop.owner))
    m = re.search(r"average ([\d,]+) baskets a week over the 4 deliveries from (\w+ \d+ \w+ \d{4}) to (\w+ \d+ \w+ \d{4})", rec)
    assert m, rec
    assert m.group(2) == desks.investment_short(-7) and m.group(3) == desks.investment_short(14), rec
