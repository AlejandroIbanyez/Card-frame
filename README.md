# card-frame

I collect a deck of playing cards from every country I visit and display one card from each in a
wall frame, laid out as a full 52-card deck plus a fifth row of jokers and card backs. Deciding which
card of which deck goes where, while keeping each deck's favorites and never using a slot twice, gets
complicated fast. This script does it.

It treats the layout as an **assignment problem** and solves it exactly, so you get the best
possible overall result for your preferences instead of a first-come, first-served one.

![Example output](docs/frame.png)

[See a live example](https://alejandroibanyez.github.io/Card-frame/examples/frame.html)

## Features

- Two levels of preference per deck (favorites and second choices), plus a card that is **required**.
- Groups for decks where you don't care much: `ANY`, `FACES`, `ACES`.
- A symmetric fifth row: backs on the sides, jokers in the middle. The number of jokers is chosen for you.
- **Fill mode**: when you own fewer decks than slots, fill the rest with duplicates, spread evenly.
  Cards of the same country are kept apart, and each deck gets at most one joker and one back.
- **Color balance**: tag decks with their dominant color and similar tones are kept apart.
- **Several proposals** at once, in a single HTML page, to pick the one you like most.
- **Keeps what is already hung**: when a new deck arrives, only the cards that need to move do.
  You can pin slots you do not want touched.

## Install

Python 3.9 or newer.

```
pip install -r requirements.txt
```

## Quick start

```
python card_frame.py examples/decks.yaml
```

This prints the layout and writes `frame.html`, a picture of the frame ([live example](https://alejandroibanyez.github.io/Card-frame/examples/frame.html)): each slot shows the deck
and is colored by how much you like that card (gold = required, green = favorite, blue = second
choice, gray = neither).

More examples:

```
python card_frame.py examples/decks.yaml --fill                # fill every slot with duplicates
python card_frame.py examples/decks.yaml --fill -n 5           # five alternative layouts
python card_frame.py examples/decks.yaml --save frame.md       # save the layout you chose
python card_frame.py examples/decks.yaml --current frame.md    # later: change as little as possible
```

## The decks file

One YAML entry per deck. Every key is optional.

```yaml
Japan:
  color: [red, gold]          # dominant tone(s), free text
  favorites: [A♠, K♥, JOKER]  # cards you love
  second_choices: [Q♣, 3♠, BACK]
  required: A♠                # this card must be the one used
  missing: [JOKER, 7♣]        # cards this deck does not have (or can't be used)
  avoid: [K♠]                 # cards you would rather not see: used only as a last resort
```

| Key | Meaning |
|---|---|
| `favorites` | Cards you love. Worth 10 points. |
| `second_choices` | Acceptable alternatives. Worth 3 points. |
| `required` | A card that must go in this deck's slot. Worth 1000, so it wins any conflict. If two decks require the same card, only one gets it and you are warned. |
| `missing` | Cards the deck does not have, or that are unusable (damaged, say). They are never placed. |
| `avoid` | Cards you would rather not see in the frame. They are used only when nothing better is left, and shown in light red in the HTML. |
| `no_joker` | Shorthand for `missing: [JOKER]`. |
| `color` | One tone or a list of tones, used by the color balance. Decks that share tones are kept apart. |

Cards are written `A♠`, `10♥`, `K♦`, `7♣`, or with letters (`AS`, `10H`, `KD`, `7C`; `S H D C` are spades, hearts,
diamonds, clubs). `JOKER` and `BACK` are also valid. A card that is not in any list is neutral (0 points).

The groups `ANY` (all 52 cards), `FACES` (J, Q, K) and `ACES` can be used inside `favorites` and
`second_choices`. They never include the joker or the back. A deck with `favorites: [ANY]` becomes a wildcard
that fills whatever gaps the other decks leave.

When a card appears in several lists, the first applicable rule wins: `missing`, then `required`, then `avoid`,
then `favorites`, then `second_choices`. So `favorites: [FACES]` with `avoid: [K♠]` means "any face card except
the king of spades".

### The frame

The frame is 13 columns by 5 rows: four rows of 13 (one suit per row, ace to king) and a fifth row
of jokers (center) and card backs (sides). The order of the suits, top to bottom, is the `SUITS` list at the top of
`card_frame.py`. Edit it to match your frame.

## Modes

**Default.** Every deck gets exactly one card; the slots that are left stay empty. The best layout is found
with the Hungarian algorithm, so it is exactly optimal for your preferences. The script tries 3, 5, 7 and 9
jokers in the fifth row and keeps the best (`--min-jokers` / `--max-jokers`).

**`--fill`.** Every slot is filled. Each deck appears at least once with its best card, and the remaining
slots are shared out as duplicates, as evenly as possible and favoring cards you like. `--dup-penalty` controls
how strongly duplicates are spread out. A deck appears at most once as a joker and once as a back, unless there
are too few decks to cover the fifth row (you need roughly seven or more).

## Keeping what is already hung

```
python card_frame.py decks.yaml --save frame.md            # when you like a result
python card_frame.py decks.yaml --current frame.md         # after adding a deck or editing a list
```

`--save` writes the frame as an aligned table (a row per rank, a column per suit; use
`--orientation horizontal` to get the shape of the frame instead). If what is hung differs from what is
saved, edit the names in the table by hand: `·` means empty, and a `!` after a name (`Japan!`) pins that slot.
The reader goes by the labels in the header and first column, not by position, so you can reorder columns or
rows freely.

With `--current`, every card that has to move or be replaced has a cost (`--move-cost`, default 6), so it only
moves when that really pays off, for example to give a deck one of its favorites. The result lists the exact
changes, and in the HTML those slots are outlined in orange with the previous deck shown.

The optimizer also starts from the frame you have, not just from a fresh layout, and finishes with a pass that
applies every swap that still helps. So saving a result and running again with unchanged lists leaves the frame
alone. A card only moves when the gain is larger than `--move-cost`; raise it if you want the frame stickier.

## Understanding the result

After the layout, the report lists every deck that got less than the best card it rated, and who holds the
better ones. This is the quickest way to see which lists to adjust. For example, with two decks requiring the
same card and four decks that only want the joker but just three joker slots:

```
Missed preferences:
  Germany: has A♣ (neutral), wanted JOKER (favorite): all joker slots go to England, Norway, Poland
  Italy: has K♥ (favorite), wanted A♠ (required): held by Japan (required)
```

If every deck got its top-rated card, it says so instead. Cards of the same value are not counted as missed:
a deck that has one favorite is not reported for lacking another.

## Options

| Option | Default | Description |
|---|---|---|
| `--fill` | off | Fill every slot with duplicates. |
| `-n`, `--proposals` | 1 | Number of distinct layouts to generate (all go in the same HTML). |
| `--current FILE` | | Frame as it is hung now. |
| `--move-cost` | 6 | Cost of moving or replacing a card already hung. |
| `--change-jokers` | off | With `--current`, allow the number of jokers to change. |
| `--save FILE` | | Save the result as a table readable by `--current`. With `-n 3` it writes `FILE_1`, `_2`, `_3`. |
| `--orientation` | vertical | Table layout for `--save`: `vertical` or `horizontal`. |
| `--spread` | 20 | Weight of keeping cards of the same deck apart (fill mode). 0 disables. |
| `--color-weight` | 4 | Weight of keeping decks of the same color apart. 0 disables. |
| `--dup-penalty` | 5 | Cost of each repeat of the same deck (fill mode). |
| `--max-copies` | auto | Most cards of one deck in fill mode. |
| `--min-jokers`, `--max-jokers` | 3, 9 | Odd joker counts to try. |
| `--iterations` | 200000 | Annealing iterations for the position optimizer. |
| `--seed` | 0 | Seed for repeatable results. |
| `--html FILE` | frame.html | Where to write the HTML. |
| `--quiet` | off | No progress messages. |

## How it works

1. **Assignment.** Decks are rows and slots are columns of a score matrix: the value is 1000 for a required
   card, 10 for a favorite, 3 for a second choice, 0 otherwise, and impossible if the deck lacks that card.
   `scipy.optimize.linear_sum_assignment` finds the best one-to-one assignment. This part is exact.
2. **Fill mode.** Each deck is expanded into interchangeable "copies" whose cost grows with each repeat, which
   spreads duplicates evenly, plus one joker and one back. The same solver then assigns copies to slots.
3. **Positions.** Which exact slot a deck ends up in, among equally good ones, matters visually. A
   simulated-annealing pass swaps occupants to keep same-deck and same-color cards apart, with a penalty that
   falls off with distance and is evaluated incrementally. This part is heuristic: it works very well in practice
   but is not a proof of optimality, and `--seed` gives you different but comparable layouts.

## Limitations

- Built for a 13x5 frame and 52-card decks (plus jokers and backs).
- `--fill` needs between 1 and 52 decks.
- Preferences are per card and per deck; there is no model of how cards look next to each other beyond
  same-deck and same-color spacing.

## Tests

```
pip install -r requirements-dev.txt
pytest
```

## License

MIT, see [LICENSE](LICENSE).
