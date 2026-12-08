# viz: a town you can watch

A side tool that turns a stored run into one self-contained web page: a small game-style board of
the town, where people walk between home and work, money and letters move between them, each
client's assistant floats over its home or shop, and a narration says what mattered each day.

**It is not research code.** Nothing in `src/` or `tests/` uses it, no finding rests on it, and it
reads a run without changing it. It calls no model and makes no network call: the narration is
written from the stored records by plain code, and quotes people's own words for their reasons
rather than supplying any.

## Build a page

```bash
uv run python viz/build.py e3-choice --db runs/e3.sqlite --out viz/out/e3-choice.html
uv run python viz/build.py b4-choice --db runs/b4.sqlite --out viz/out/b4-choice.html
```

The run's file is opened read-only. The page has the run's data inlined (about 2 MB for a thirteen-week
run) and needs nothing else: open it by double-click, or publish it as a single file. `viz/out/` is
git-ignored. `--json FILE` also writes the exported data, for checking. Add `#day=29` to the page's
address to open on that day, or `#play` to start playing.

The page is put together from `viz/viewer/index.html`, `style.css` and `app.js`; everything is drawn
with canvas and CSS, with no fonts, images or libraries fetched.

## What you see

- **The board.** Homes along their streets, the bank, the shops and the AI firm's office on the
  main street, clubs and services in the park, and the organisations beyond the town (employers,
  the investor, suppliers, the energy company, the letting agency) around the edge.
- **People** are pawns in their household's colour. On working days they walk to work and back;
  they walk over to whoever they talk with, and to the shop on the household's shopping day.
- **Assistants** float above their client's home or shop, tethered to it:
  dashed grey, subscribed with nothing connected; blue with an eye, read only; amber with a gauge
  and its weekly limit, can act within that limit; violet with a star, full access; grey with
  bars, paused by the firm. A ring and a label mark the moment that changes.
- **What moves:** coins for payments (coloured by wages, rent, bills, food, the product's fees, the
  investor's money), envelopes for letters (blue for an assistant's email or a letter to one),
  speech bubbles with a few words of a talk, request cards with a stamp when answered, a red tag
  for a missed payment, a red cross over someone whose act was not done. Busy days are thinned to
  the most telling records; the rest are counted under the map and listed in the day's detail.
- **The narration** beside the board: a headline and the main points for the week, and a few lines
  for each day. "Everything recorded today" opens the full detail.
- **The summary** along the top: the date and week, clients, assistants, how many can act, acts
  taken by assistants so far, and the firm's account at the end of the day.
- **Looking closer:** click a person, a home, a building or an assistant. People and households show
  money over the run, what they pay and are paid, missed payments, what they wrote to themselves and
  what they did; an assistant shows its client, what was asked of it, its access over the run, its
  connections, what it did today and quotes of what it wrote.

## Controls

| Key | Does |
|---|---|
| Space | play or pause |
| ← → | a day back or forward |
| Shift + ← → | a week back or forward |
| ↑ ↓ (or + −, or 1 to 8) | speed, from a day in 40 seconds to a week in 1.5 seconds |
| Home, End | first or last day |
| K | the key to the board |
| T | the day's full detail |
| D | light or dark |
| Esc | close the closer look |

The scrubber under the board has a mark on each day that mattered: a subscription, access given or
taken, the paid plan starting, a connection, the investor's review, the firm's money running short,
an assistant acting, a change to the company's settings. Click a mark, or a day in the narration, to go
there.
