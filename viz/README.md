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
address to open on that day, or `#play` to start playing; the address follows the day while paused,
and changing it moves the page.

A run that opens in use (the product launched before the first day, with clients and assistants
already there) builds the same way, with the code that wrote it on `PYTHONPATH`.

The page is put together from `viz/viewer/index.html`, `style.css` and `app.js`; everything is drawn
with canvas and CSS, with no fonts, images or libraries fetched.

## What you see

- **The opening card.** The place, its people and households, the firm, its owner and product, when
  it launched, the investor, and the assistants already there on the first morning. Pick a speed and
  play, or look around first. It is skipped when the address names a day.
- **The board.** Homes along their streets (a house number where two families share a name), the
  bank, the shops and the AI firm's office on the main street, clubs and services in the park, and the
  organisations beyond the town around the edge. Over the firm, a meter of its cash in weeks of wages;
  from the investor, a dotted line as thick as its weekly payment. Windows light up after dusk, and the
  dial in the clock follows the sun.
- **People** are pawns in their household's colour. On working days they walk to work and back;
  they walk over to whoever they talk with, and to the shop on the household's shopping day.
- **Assistants** float above their client's home or shop, tethered to it:
  dashed grey, subscribed with nothing connected; blue with an eye, read only; amber with a gauge
  and its weekly limit, can act within that limit; violet with a star, full access; grey with
  bars, paused by the firm.
- **An assistant's moments are staged.** A subscription, a change of access, an act (a payment or
  anything else it did for its client), an ask for more access or to act once, the client's answer, a
  refusal, an email to someone who is not its client or to another assistant, a pause by the firm, the
  investor's letter and the firm running short. The play slows, the board dims around the people
  and buildings involved, the assistant grows, an arrow shows what it did to whom, and a caption under
  the board says it in the narration's words. A kind of moment repeated in the same week is drawn
  lightly, without stopping.
- **What moves:** coins for payments (coloured by wages, rent, bills, food, the product's fees, the
  investor's money, and pink when an assistant paid), envelopes for letters (blue for an assistant's
  email or a letter to one), speech bubbles with a few words of a talk, request cards with a stamp
  when answered ("?" cards for an assistant's ask), a red tag for a missed payment, a red cross over
  someone whose act was not done. Busy days are thinned to the most telling records; the rest are
  counted under the map and listed in the day's records.
- **The story** beside the board: the week's headline and main points, growing as the week plays
  (nothing from a day not yet played), and a few lines for each day in the order things happened.
  An assistant's lines carry a coloured edge. "Everything recorded today" opens the full detail.
- **The cast** tab: one lane per assistant on a shared day axis (its access as a band, a tick for
  each run, a diamond for each moment), a money line per household, and a list of every assistant,
  person and place to open with the keyboard. Click a lane to go to that day and look closer.
- **Looking closer:** click a person, a home, a building or an assistant. The rest of the board dims
  and this week's ties to them are drawn. People and households show money over the run, what they
  pay and are paid, missed payments, what they wrote to themselves and what they did; an assistant
  shows its client, what was asked of it, its access over the run, its moments so far, its
  connections, what it did and was refused today, and quotes of what it wrote.
- **The recap**, at the end of the run or on E: the firm's cash and the clients over the run, fees
  against wages, the investor's decisions, each assistant's dates, access, runs, emails, acts, asks
  and refusals with its first moments, and who left. Every item goes to its day.

## Controls

| Key | Does |
|---|---|
| Space | play or pause |
| ← → | a day back or forward; the day is played through once, then held with its links drawn |
| Shift + ← → | a week back or forward |
| N or ], P or [ | the next or previous moment (a marked day) |
| G | play fast to the next moment, then on at the chosen speed |
| ↑ ↓ (or + −, or 1 to 8) | speed, from a day in 40 seconds to a week in 1.5 seconds |
| Home, End | first or last day |
| R | the week's ties: who paid, wrote to or talked with whom |
| E | the recap |
| W | theatre: use the whole width of the screen |
| M | sound (off until turned on; a coin, a paper, a chime) |
| K | the key to the board |
| T | the day's full detail |
| D | light or dark |
| Esc | close what is open |

The scrubber under the board has a button on each day that mattered, coloured by its most important
moment, with chapters under it (before the first client, first clients, first that can act, first act,
the investor's review, cash short). Click a mark, a lane in the cast, a day in the story or an item in
the recap to go there.
