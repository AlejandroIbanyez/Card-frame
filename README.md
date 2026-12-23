# card-frame

[![tests](https://github.com/AlejandroIbanyez/Card-frame/actions/workflows/tests.yml/badge.svg)](https://github.com/AlejandroIbanyez/Card-frame/actions/workflows/tests.yml)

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
- **Any frame**: other decks (Spanish 40-card, tarot...) and any number of rows and columns, with or without
  the row of jokers and backs. See [Custom frames](#custom-frames).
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

## Starting a decks file

You do not have to write the decks file from scratch. `--init` writes one to fill in, and the file named in the
command is the one that gets **created** (it is never overwritten unless you add `--force`):

```
python card_frame.py decks.yaml --init --names "Japan, Norway, Portugal"
```

Each deck gets just `favorites` and `second_choices`; the rest is optional. At the top of the file there is a short
explanation and two commented example decks that show **every** option (`required`, `missing`, `avoid`, `no_joker`,
`color`, and a group with an exception such as "any face card except the king of spades"), ready to copy and
paste. The cards in the examples come from the frame you use, so with `--frame` they say `7oros` or `Queencups`,
and a frame without a joker row never mentions jokers. Without `--names` you get two placeholder decks to rename.
A value you leave empty simply means "not set", so you can copy a block, fill in what you need and leave the rest blank.

If you already have cards hung, start from them. `--from-current` reads the table saved with `--save` (the same one
`--current` reads) and fills `favorites` with the cards each deck has hung:

```
python card_frame.py decks.yaml --init --from-current frame.md
```

Names are matched ignoring case, cards come out in frame order, and decks are sorted alphabetically. If some of the
cards were hung only for looks, move them to `second_choices` afterwards, or use `--as second_choices` to start with
everything there and promote the ones you love. `--names` can be combined with it to add decks you have not hung
yet. The script prints how many cards each deck has and points out decks with a single card, which is usually a
misspelled name in the table.

Examples: [`decks_template.yaml`](examples/decks_template.yaml), [`decks_template_spanish.yaml`](examples/decks_template_spanish.yaml)
(a Spanish frame) and [`decks_from_current.yaml`](examples/decks_from_current.yaml) (made from `examples/current_frame.md`).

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

A list can be written `[A♠, K♥]` or just `A♠, K♥` (and a single card needs no brackets).

Cards are written `A♠`, `10♥`, `K♦`, `7♣`, or with letters (`AS`, `10H`, `KD`, `7C`; `S H D C` are spades, hearts,
diamonds, clubs). `JOKER` and `BACK` are also valid. A card that is not in any list is neutral (0 points).
These are the names of the default French frame; other frames define their own (see [Custom frames](#custom-frames)).

The groups `ANY` (every card of the frame) and, in the default frame, `FACES` (J, Q, K) and `ACES` can be used inside
`favorites`, `second_choices`, `missing` and `avoid`. They never include the joker or the back. A deck with `favorites: [ANY]` becomes a wildcard
that fills whatever gaps the other decks leave.

When a card appears in several lists, the first applicable rule wins: `missing`, then `required`, then `avoid`,
then `favorites`, then `second_choices`. So `favorites: [FACES]` with `avoid: [K♠]` means "any face card except
the king of spades".

## Custom frames

By default the frame is a French deck: 13 columns (ace to king), one row per suit (hearts, clubs, diamonds,
spades, top to bottom) and a last row of jokers (center) and card backs (sides). To use another deck or
another shape, describe it in a small YAML file and pass it with `--frame`:

```yaml
ranks: [1, 2, 3, 4, 5, 6, 7, 10, 11, 12]     # one column per rank
suits: [oros, copas, espadas, bastos]          # one row per suit, top to bottom
groups:                                        # optional: named groups of ranks
  FACES: [10, 11, 12]
aliases:                                       # optional: other ways to write a rank or suit
  ranks: {sota: 10, caballo: 11, rey: 12}
special_row: true                              # optional: false = no row of jokers and backs
```

```
python card_frame.py decks.yaml --frame examples/frames/spanish-40.yaml
```

- **Cards** are written rank followed by suit, case-insensitive and ignoring spaces: `7oros`, `rey copas`,
  `10 espadas`. In the decks file, `JOKER` and `BACK` also work when the frame has the special row.
- **Size**: any number of ranks and suits. The frame has one column per rank and one row per suit, plus the
  special row unless `special_row: false`. Fill mode needs no more decks than the frame has normal slots.
- **Jokers and backs**: the jokers sit in the middle of the last row with the same number of backs on each
  side, so their count has the same parity as the number of columns (odd for 13 columns, even for 10). The
  default search covers the middle half of the row; change it with `--min-jokers` and `--max-jokers`.
- **Without the special row**, JOKER and BACK in a decks file are ignored with a warning, so one decks file can
  be reused across frames. There is no joker count to search, and saved tables have no `Row N` column or `jokers:` line.
- **Validation**: labels cannot be empty, contain spaces, repeat, or be `JOKER`, `BACK` or `ANY`; aliases and
  groups must point at real ranks and suits; and two rank/suit pairs cannot give the same card name. Quote labels
  that YAML would read as something else (`"no"`, `"on"`).
- Saved tables (`--save`) and the `--current` reader use the frame's own labels in the headers, and the last row
  is called `Row N`, with N the number of rows.
- A saved table records which frame it came from (`frame-id`, a short fingerprint of the rank and suit labels
  and of the special row; their order does not matter). `--current` refuses a table saved with a different
  frame and tells you which one to pass with `--frame`. Tables saved by earlier versions have no id and are not checked.

Included frames, in `examples/frames/`:

| File | Frame | Try it with | Result |
|---|---|---|---|
| `french-13x5.yaml` | French deck plus jokers and backs: 13 columns, 5 rows (the default) | `examples/decks.yaml` | [live page](https://alejandroibanyez.github.io/Card-frame/examples/frame.html) |
| `french-no-jokers.yaml` | French deck only: 13 columns, 4 rows | `examples/decks.yaml` | [live page](https://alejandroibanyez.github.io/Card-frame/examples/frame-french-no-jokers.html) |
| `spanish-40.yaml` | Spanish deck plus jokers and backs: 10 columns, 5 rows | `examples/spanish_decks.yaml` | [live page](https://alejandroibanyez.github.io/Card-frame/examples/frame-spanish-40.html) (three proposals) |
| `tarot-minor.yaml` | Tarot minor arcana: 14 columns, 4 rows | `examples/tarot_decks.yaml` | [live page](https://alejandroibanyez.github.io/Card-frame/examples/frame-tarot-minor.html) |

## Modes

**Default.** Every deck gets exactly one card; the slots that are left stay empty. The best layout is found
with the Hungarian algorithm, so it is exactly optimal for your preferences. In the default frame the script tries
3, 5, 7 and 9 jokers in the fifth row and keeps the best (`--min-jokers` / `--max-jokers`).

**`--fill`.** Every slot is filled. Each deck appears at least once with its best card, and the remaining
slots are shared out as duplicates, as evenly as possible and favoring cards you like. `--dup-penalty` controls
how strongly duplicates are spread out. A deck appears at most once as a joker and once as a back, unless there
are too few decks to cover the last row (in the default frame you need roughly seven or more).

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

## Photos of your cards

In the HTML page each slot is drawn as a card: rank and suit, a joker face, and a card back in the color of the
deck. A band at the bottom shows the deck and how much you like that card; the stripe on the left edge is the
deck's color. These drawings are placeholders for photos of the real cards:

```
python card_frame.py decks.yaml --images photos
```

Without photos (the default) and with photos for some of the decks:

![The default example: every slot drawn as a card](docs/frame-cards.png)

![The same frame with demo photos for four decks](docs/frame-photos.png)

Live pages: [drawn cards](https://alejandroibanyez.github.io/Card-frame/examples/frame.html) and [with photos](https://alejandroibanyez.github.io/Card-frame/examples/frame-with-photos.html).
The images in the second one are drawings made by `tools/make_demo_photos.py` (in `examples/demo-photos/`), only there
to show the effect: four decks have images and the other decks keep their drawn cards.

The script looks for each card at `photos/<deck>/<card>.jpg`, where `<deck>` is the deck's name exactly as in the
decks file. It accepts `.jpg`, `.jpeg`, `.png`, `.webp` and `.svg`. Suit symbols are spelled out in the file name:

| Card | File |
|---|---|
| `A♠` | `photos/Japan/A-spades.jpg` |
| `10♥` | `photos/Japan/10-hearts.jpg` |
| `K♦`, `7♣` | `K-diamonds.jpg`, `7-clubs.jpg` |
| `JOKER`, `BACK` | `photos/Japan/JOKER.jpg`, `photos/Japan/BACK.jpg` |
| `7oros` (a custom frame) | `photos/Spain/7oros.jpg` |

You only need the photos you have: a card without a file keeps its drawing, and so does one whose file cannot be
loaded, so you can add them a few at a time. The script prints how many of the cards in the frame have a photo.
Photos are cropped to fill the card, which is 5:7, so portrait photos of that proportion look best. Addresses in the
page are relative to the HTML file, so keep the page and the photos folder together (committing both is enough to
publish them with GitHub Pages). `--style plain` ignores photos.

## Options

| Option | Default | Description |
|---|---|---|
| `--frame FILE` | French 13x5 | Frame definition (see [Custom frames](#custom-frames)). |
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
| `--min-jokers`, `--max-jokers` | middle half of the row (3, 9) | Joker counts to try; they must have the parity of the number of columns. |
| `--iterations` | 200000 | Annealing iterations for the position optimizer. |
| `--seed` | 0 | Seed for repeatable results. |
| `--html FILE` | frame.html | Where to write the HTML. |
| `--title TEXT` | Card frame | Heading of the HTML page. |
| `--style` | cards | `cards` draws each slot as a card; `plain` uses labeled boxes. |
| `--images DIR` | | Folder with photos of your cards (see [Photos of your cards](#photos-of-your-cards)). |
| `--init` | off | Write a decks file template at DECKS instead of reading one (see [Starting a decks file](#starting-a-decks-file)). |
| `--names TEXT` | | With `--init`: names of the decks, separated by commas. |
| `--from-current FILE` | | With `--init`: fill the decks from the cards hung in this table. |
| `--as` | favorites | With `--init --from-current`: `favorites` or `second_choices`. |
| `--force` | off | With `--init`: replace the file if it already exists. |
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

- The frame is a rectangle: one column per rank, one row per suit, plus at most one row of jokers and backs.
  Irregular layouts (rows of different lengths, several special rows) are not supported.
- `--fill` needs between 1 deck and as many decks as the frame has normal slots (52 in the default frame).
- Preferences are per card and per deck; there is no model of how cards look next to each other beyond
  same-deck and same-color spacing.

## Tests

```
pip install -r requirements-dev.txt
pytest
```

## Rebuilding the examples

The pages in `examples/` (the ones linked above, published with GitHub Pages) and `examples/current_frame.md`
are generated, with fixed seeds, by:

```
python tools/build_examples.py
```

Run it after changing the algorithm or the example decks and frames, and commit the result. The demo images
used by `examples/frame-with-photos.html` come from `python tools/make_demo_photos.py`.

## License

MIT, see [LICENSE](LICENSE).
