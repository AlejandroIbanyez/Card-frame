#!/usr/bin/env python3
"""Choose which card of each country's deck goes in each slot of a display frame.

    python card_frame.py decks.yaml                      # one card per deck, extra slots stay empty
    python card_frame.py decks.yaml --fill -n 5          # fill every slot, 5 alternative layouts
    python card_frame.py decks.yaml --current frame.md   # keep what is already hung where possible
    python card_frame.py decks.yaml --frame spanish.yaml # another deck or another frame shape

By default the frame is a French deck: 13 columns (ace to king), one row per suit and a
last row with jokers in the middle and card backs on the sides. `--frame` describes any
other number of rows and columns, with or without that last row. See README.md.
"""
import argparse
import concurrent.futures
import difflib
import hashlib
import html
import math
import os
import random
import re
import sys
import time
import urllib.parse
from pathlib import Path

import numpy as np
import yaml
from scipy.optimize import linear_sum_assignment

JOKER, BACK = "JOKER", "BACK"

# Scores. A card's value for a deck is the highest one that applies.
P_REQUIRED = 1000
P_FAVORITE = 10
P_SECOND = 3
P_NEUTRAL = 0
P_AVOID = -10          # usable, but only as a last resort
P_IMPOSSIBLE = -10**6  # the deck does not have this card
P_FIRST = 10**5        # fill mode: makes sure every deck appears at least once
P_EXTRA = 500          # fill mode: penalty for a second joker or back of the same deck
P_PINNED = 10**4       # bonus for keeping a slot pinned with "!" in the current frame

TAG_COLORS = {
    "red": "#d9423a", "blue": "#2f6fd6", "green": "#2e9e4f", "yellow": "#e8c21a",
    "orange": "#f08a1c", "purple": "#8a4fc7", "violet": "#8a4fc7", "pink": "#ec7fb2",
    "black": "#222222", "dark": "#333333", "white": "#ffffff", "light": "#eeeeee",
    "gray": "#888888", "grey": "#888888", "brown": "#8b5a2b", "gold": "#c9a227",
    "teal": "#1fb5ad", "beige": "#d8c3a0", "cream": "#f1e6c8",
}

DECK_KEYS = {"favorites", "second_choices", "required", "missing", "avoid", "no_joker", "color"}
EMPTY_CELLS = {"", "-", "~", "·", ".", "null"}
FRAME_KEYS = {"ranks", "suits", "groups", "aliases", "special_row"}
RESERVED = {JOKER, BACK, "ANY"}


# --------------------------------------------------------------------------- cards and decks

class Frame:
    """Geometry and vocabulary of a frame: which cards it holds and where they go.

    One column per rank and one row per suit. Unless special_row is False, a last row
    holds jokers (centered) and card backs (on the sides).
    """

    def __init__(self, ranks, suits, groups=None, suit_aliases=None, rank_aliases=None,
                 special_row=True):
        self.special_row = bool(special_row)
        self.ranks = [str(r) for r in ranks]
        self.suits = [str(s) for s in suits]
        self._suit_lookup = self._lookup("suit", self.suits, suit_aliases)
        self._rank_lookup = self._lookup("rank", self.ranks, rank_aliases)
        self.groups = {}
        for name, members in (groups or {}).items():
            name = str(name)
            if re.search(r"\s", name) or name.upper() in RESERVED:
                raise ValueError(f"invalid group name {name!r}")
            unknown = [str(m) for m in members if str(m).upper() not in self._rank_lookup]
            if unknown:
                raise ValueError(f"group {name}: unknown ranks {', '.join(unknown)}")
            self.groups[name.upper()] = [self._rank_lookup[str(m).upper()] for m in members]
        self._check()

    def _lookup(self, kind, labels, aliases):
        seen = set()
        for label in labels:
            if not label or re.search(r"\s", label):
                raise ValueError(f"{kind} {label!r} must not be empty or contain spaces")
            if label.upper() in RESERVED:
                raise ValueError(f"{kind} {label!r} is a reserved word")
            if label.upper() in seen:
                raise ValueError(f"duplicate {kind} {label!r}")
            seen.add(label.upper())
        table = {label.upper(): label for label in labels}
        for alias, label in (aliases or {}).items():
            if str(label) not in labels:
                raise ValueError(f"alias {alias!r} points to an unknown {kind} {str(label)!r}")
            table[str(alias).upper()] = str(label)
        return table

    def _check(self):
        if not self.ranks or not self.suits:
            raise ValueError("a frame needs at least one rank and one suit")
        cards = self.cards()
        for card in cards:
            parsed = self.parse_card(card)
            if parsed != card:
                raise ValueError(f"ambiguous labels: {card!r} would be read as {parsed!r}")
        if len(set(cards)) != len(cards):
            dup = next(c for c in cards if cards.count(c) > 1)
            raise ValueError(f"ambiguous labels: {dup!r} can be built from two rank/suit pairs")

    @property
    def cols(self):
        return len(self.ranks)

    @property
    def rows(self):
        return len(self.suits) + (1 if self.special_row else 0)

    @property
    def normal_slots(self):
        return len(self.ranks) * len(self.suits)

    @property
    def slot_count(self):
        return self.rows * self.cols

    @property
    def joker_target(self):
        """Joker count to prefer when layouts tie (5 in the 13-column frame)."""
        return round(self.cols * 5 / 13)

    def joker_counts(self, low=None, high=None):
        """Joker counts that sit symmetrically between the backs, within [low, high].

        The default range is the middle half of the row (3 to 9 with 13 columns).
        Without a special row there is only one option: none.
        """
        if not self.special_row:
            return [0]
        low = round(self.cols * 0.25) if low is None else low
        high = round(self.cols * 0.75) if high is None else high
        return [k for k in range(max(low, 0), min(high, self.cols) + 1)
                if (self.cols - k) % 2 == 0]

    def cards(self):
        return [rank + suit for suit in self.suits for rank in self.ranks]

    def fingerprint(self):
        """Short id of what a saved table depends on: the rank and suit labels and the special row.

        The order does not matter, because tables are read by label.
        """
        key = "|".join([",".join(sorted(self.ranks)), ",".join(sorted(self.suits)),
                        str(self.special_row)])
        return hashlib.sha1(key.encode("utf-8")).hexdigest()[:8]

    def describe(self):
        return (f"{self.cols} columns x {self.rows} rows; ranks {' '.join(self.ranks)}; "
                f"suits {' '.join(self.suits)}{'; joker row' if self.special_row else ''}")

    def col_of(self, label):
        """Column of a rank label (or alias), or None."""
        rank = self._rank_lookup.get(label.strip().upper())
        return self.ranks.index(rank) if rank is not None else None

    def row_of(self, label):
        """Row of a suit label (or alias) or of the last row ('Row N'), or None."""
        t = label.strip().upper()
        if t in self._suit_lookup:
            return self.suits.index(self._suit_lookup[t])
        if self.special_row and re.fullmatch(rf"ROW\s*{self.rows}", t):
            return self.rows - 1
        return None

    def parse_card(self, raw):
        """Normalize 'ah', '10H', 'K♠', 'joker'... to 'A♥', '10♥', 'K♠', 'JOKER'."""
        key = re.sub(r"\s+", "", str(raw)).upper()
        if key in (JOKER, BACK):
            if not self.special_row:
                raise ValueError("this frame has no jokers or backs")
            return key
        for suit_key in sorted(self._suit_lookup, key=len, reverse=True):
            if key.endswith(suit_key):
                rank = self._rank_lookup.get(key[:-len(suit_key)])
                if rank is not None:
                    return rank + self._suit_lookup[suit_key]
        raise ValueError(self._unrecognized(raw, key))

    def vocabulary(self):
        """Names that can stand where a card can, besides the cards themselves."""
        return ["ANY", *self.groups] + ([JOKER, BACK] if self.special_row else [])

    def _unrecognized(self, raw, key):
        """The message for a card that cannot be read, with a suggestion when one is close."""
        names = {w.upper(): w for w in self.vocabulary()}
        names.update({c.upper(): c for c in self.cards()})
        close = difflib.get_close_matches(key, list(names), n=1, cutoff=0.75)
        guess = f" Did you mean {names[close[0]]}?" if close else ""
        extra = ", ".join(self.vocabulary())
        return (f"unrecognized card {str(raw)!r}.{guess} Write a card as rank + suit, for example "
                f"{self.ranks[0]}{self.suits[0]} (ranks: {' '.join(self.ranks)}; suits: {' '.join(self.suits)}). "
                f"Also valid: {extra}.")

    def expand_cards(self, items):
        """Turn a list from the YAML into a set of cards, expanding ANY and the named groups."""
        out = set()
        for x in items or []:
            key = str(x).strip().upper()
            if key == "ANY":
                out.update(self.cards())
            elif key in self.groups:
                out.update(r + s for r in self.groups[key] for s in self.suits)
            else:
                out.add(self.parse_card(x))
        return out

    def build_slots(self, k):
        """All slots as (row, col, card type), with k jokers centered in the last row."""
        slots = [(r, c, rank + suit)
                 for r, suit in enumerate(self.suits) for c, rank in enumerate(self.ranks)]
        if self.special_row:
            side = (self.cols - k) // 2
            slots += [(self.rows - 1, c, JOKER if side <= c < side + k else BACK)
                      for c in range(self.cols)]
        return slots


# A French deck in a 13x5 frame. `suits` lists the suit of each row, top to bottom.
FRENCH = Frame(
    ranks=["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"],
    suits=["♥", "♣", "♦", "♠"],
    groups={"FACES": ["J", "Q", "K"], "ACES": ["A"]},
    suit_aliases={"S": "♠", "H": "♥", "D": "♦", "C": "♣"},
    rank_aliases={"1": "A"},
)


class UniqueKeyLoader(yaml.SafeLoader):
    """A YAML loader that rejects repeated keys, which PyYAML would silently overwrite."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                if key in seen:
                    raise yaml.constructor.ConstructorError(
                        None, None, f"the key {key!r} appears twice (the second one would hide the first)",
                        key_node.start_mark)
                seen.add(key)
            except TypeError:  # unhashable key: the base class reports it
                pass
        return super().construct_mapping(node, deep)


def read_yaml(path, what, expected):
    """Load a YAML mapping, turning file and syntax problems into one clear message."""
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.load(f, Loader=UniqueKeyLoader)
    except FileNotFoundError:
        sys.exit(f"The {what} file {path} does not exist.")
    except (OSError, UnicodeDecodeError) as err:
        sys.exit(f"Cannot read the {what} file {path}: {err}")
    except yaml.MarkedYAMLError as err:
        mark = err.problem_mark or err.context_mark
        sys.exit(f"{path}{f', line {mark.line + 1}' if mark else ''}: {err.problem or 'invalid YAML'}.")
    except yaml.YAMLError as err:
        sys.exit(f"{path}: invalid YAML ({err}).")
    if data is None:
        return {}
    if not isinstance(data, dict):
        sys.exit(f"{path}: expected {expected}, but the file holds {kind_of(data)}.")
    return data


def unknown_keys(where, keys, valid):
    """Warn about each key that is not recognized, suggesting the closest valid one."""
    for key in sorted(map(str, keys)):
        close = difflib.get_close_matches(key, sorted(valid), n=1, cutoff=0.6)
        hint = f" (did you mean `{close[0]}`?)" if close else ""
        print(f"WARNING: {where}: unknown key '{key}' ignored{hint}.")


def kind_of(value):
    return {dict: "a mapping", list: "a list", str: "text", bool: "true/false", int: "a number",
            float: "a number", type(None): "nothing"}.get(type(value), type(value).__name__)


def as_list(value, path, where):
    """A list of items. A lone value, or several separated by commas, is accepted too."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, str):
        return [x.strip() for x in value.split(",") if x.strip()]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return [value]
    sys.exit(f"{path}: {where} should be a list (like [A♠, K♥]), but it holds {kind_of(value)}.")


def load_frame(path):
    """Read a frame definition: ranks (columns), suits (rows), optional groups and aliases."""
    data = read_yaml(path, "frame", "`ranks:` and `suits:`")
    unknown_keys(path, set(data) - FRAME_KEYS, FRAME_KEYS)
    for key in ("ranks", "suits"):
        if not isinstance(data.get(key), list) or not data[key]:
            sys.exit(f"{path}: `{key}:` must be a list with at least one item, like [A, 2, 3].")
    groups, aliases = data.get("groups") or {}, data.get("aliases") or {}
    if not isinstance(groups, dict) or not all(isinstance(v, list) for v in groups.values()):
        sys.exit(f"{path}: `groups:` must map each group name to a list of ranks, like FACES: [J, Q, K].")
    if not isinstance(aliases, dict) or not all(isinstance(v, dict) for v in aliases.values()):
        sys.exit(f"{path}: `aliases:` must have `suits:` and/or `ranks:`, each mapping a spelling to a label.")
    if set(aliases) - {"suits", "ranks"}:
        sys.exit(f"{path}: `aliases:` only accepts `suits:` and `ranks:`.")
    special_row = data.get("special_row")
    if special_row is None:
        special_row = True
    if not isinstance(special_row, bool):
        sys.exit(f"{path}: `special_row:` must be true or false.")
    try:
        return Frame(data["ranks"], data["suits"], groups, aliases.get("suits"), aliases.get("ranks"),
                     special_row)
    except ValueError as err:
        sys.exit(f"{path}: {err}")


def parse_tags(value):
    if value is None:
        return []
    items = value if isinstance(value, (list, tuple)) else [value]
    return [str(t).strip().lower() for t in items if str(t).strip()]


def _without_specials(frame, name, items, ignored):
    """A frame without a joker row cannot hold JOKER or BACK: drop them and remember the deck."""
    if frame.special_row or not items:
        return items
    kept = [x for x in items if str(x).strip().upper() not in (JOKER, BACK)]
    if len(kept) != len(items):
        ignored.add(name)
    return kept


def load_decks(path, frame):
    data = read_yaml(path, "decks", "one entry per deck (`Japan:` followed by its settings)")
    if not data:
        sys.exit(f"{path}: no decks found.")
    decks, ignored = {}, set()
    for name, d in data.items():
        if not isinstance(name, str):
            sys.exit(f"{path}: a deck name was read as {name!r}. YAML turns words like No, Yes, On and Off "
                     "into true/false, and bare numbers into numbers: put the name in quotes.")
        if d is None:
            d = {}
        if not isinstance(d, dict):
            hint = " Did you forget `favorites:`?" if isinstance(d, list) else ""
            sys.exit(f"{path}: deck '{name}' should have settings like `favorites: [A♠, K♥]`, "
                     f"but holds {kind_of(d)}.{hint}")
        unknown_keys(name, set(d) - DECK_KEYS, DECK_KEYS)
        lists = {key: as_list(d.get(key), path, f"deck '{name}', `{key}:`")
                 for key in ("favorites", "second_choices", "missing", "avoid")}
        required = d.get("required")
        if required in (None, "", [], {}):  # a blank value means "not set"
            required = None
        elif isinstance(required, (list, dict)):
            sys.exit(f"{path}: deck '{name}', `required:` takes a single card, not {kind_of(required)}.")
        no_joker = d.get("no_joker")
        if no_joker is None:
            no_joker = False
        if not isinstance(no_joker, bool):
            sys.exit(f"{path}: deck '{name}', `no_joker:` must be true or false.")
        if required and not frame.special_row and str(required).strip().upper() in (JOKER, BACK):
            ignored.add(str(name))
            required = None
        def cards(key):
            try:
                return frame.expand_cards(_without_specials(frame, name, lists[key], ignored))
            except ValueError as err:
                sys.exit(f"{path}: deck '{name}', `{key}:` {err}")

        try:
            required_card = frame.parse_card(required) if required else None
        except ValueError as err:
            sys.exit(f"{path}: deck '{name}', `required:` {err}")
        deck = {
            "favorites": cards("favorites"),
            "second": cards("second_choices"),
            "required": required_card,
            "missing": cards("missing") | ({JOKER} if no_joker else set()),
            "avoid": cards("avoid"),
            "tags": parse_tags(d.get("color")),
        }
        wanted = deck["favorites"] | deck["second"] | {deck["required"]}
        for card in sorted(wanted & deck["missing"] & {JOKER, BACK}):
            print(f"WARNING: {name} lists {card} but it is marked as missing.")
        if deck["required"] in deck["missing"] | deck["avoid"]:
            print(f"WARNING: {name}: the required card {deck['required']} is also missing/avoided.")
        decks[name] = deck
    if ignored:
        print("WARNING: JOKER/BACK ignored because this frame has no joker row, in: "
              f"{', '.join(sorted(map(str, ignored)))}.")
    return decks


def card_score(deck, card):
    """Value of a card for a deck. Precedence: missing > required > avoid > favorite > second."""
    if card in deck["missing"]:
        return P_IMPOSSIBLE
    if card == deck["required"]:
        return P_REQUIRED
    if card in deck["avoid"]:
        return P_AVOID
    if card in deck["favorites"]:
        return P_FAVORITE
    if card in deck["second"]:
        return P_SECOND
    return P_NEUTRAL


def category(deck, card):
    if card == deck["required"]:
        return "required"
    if card in deck["avoid"]:
        return "avoid"
    if card in deck["favorites"]:
        return "favorite"
    if card in deck["second"]:
        return "second"
    return "neutral"


def build_repulsion(decks, spread, color_weight):
    """Penalty matrix for decks that end up close together in the frame.

    K[a][a] penalizes two cards of the same deck; K[a][b] penalizes decks that share
    colors (Jaccard similarity of their tags). The last row/column stands for an empty
    slot and stays at zero.
    """
    tags = [set(d["tags"]) for d in decks.values()]
    n = len(tags)
    K = np.zeros((n + 1, n + 1))
    for a in range(n):
        K[a, a] = spread + (color_weight if tags[a] else 0.0)
        for b in range(a + 1, n):
            if tags[a] and tags[b]:
                K[a, b] = K[b, a] = color_weight * len(tags[a] & tags[b]) / len(tags[a] | tags[b])
    return K


# --------------------------------------------------------------------------- metrics

def _neighbor_pairs(result):
    """Pairs of occupied slots that touch, diagonals included."""
    for (r, c), a in result.items():
        for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
            b = result.get((r + dr, c + dc))
            if b is not None:
                yield a, b


def same_deck_neighbors(result):
    return sum(1 for a, b in _neighbor_pairs(result) if a == b)


def same_color_neighbors(result, decks):
    return sum(1 for a, b in _neighbor_pairs(result)
               if a != b and set(decks[a]["tags"]) & set(decks[b]["tags"]))


def mark_duplicates(result, slots, decks):
    """The card a deck likes best is its main one; its other cards are duplicates."""
    card_at = {(r, c): t for r, c, t in slots}
    positions = {}
    for pos, name in result.items():
        positions.setdefault(name, []).append(pos)
    dups = set()
    for name, plist in positions.items():
        def key(p):
            return (card_score(decks[name], card_at[p]), card_at[p] not in (JOKER, BACK))
        main = max(plist, key=key)
        dups.update(p for p in plist if p != main)
    return dups


def summary(result, decks, slots, spread, has_color, fill, current=None):
    card_at = {(r, c): t for r, c, t in slots}
    prefs = sum(card_score(decks[name], card_at[pos]) for pos, name in result.items())
    parts = [f"preferences {prefs:.0f}"]
    if has_color or fill:
        parts.append(f"spread {spread:.1f}")
    if fill:
        parts.append(f"same-deck neighbors {same_deck_neighbors(result)}")
    if has_color:
        parts.append(f"same-color neighbors {same_color_neighbors(result, decks)}")
    if current:
        remove, hang = count_changes(result, current)
        parts.append(f"remove {remove}, hang {hang}")
    return " [" + ", ".join(parts) + "]"


# --------------------------------------------------------------------------- current frame

def _read_table(text, path, frame):
    """Parse the Markdown-style table into cells[rows][cols].

    Columns and rows are identified by their labels, not by position, so they can be
    reordered freely. Both orientations are accepted (one row per rank, or one per suit).
    """
    table = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [x.strip() for x in line.strip("|").split("|")]
        if all(re.fullmatch(r":?-{3,}:?", x) for x in cells):  # separator line
            continue
        table.append(cells)
    if len(table) < 2:
        sys.exit(f"{path}: no frame table found.")
    header, rows = table[0], table[1:]
    cells = [[None] * frame.cols for _ in range(frame.rows)]
    expected = f"{' '.join(frame.suits)} and 'Row {frame.rows}'"

    if any(frame.row_of(h) is not None for h in header[1:]):  # vertical: columns are suits
        col_row = {j: frame.row_of(h) for j, h in enumerate(header[1:], 1)
                   if frame.row_of(h) is not None}
        if sorted(col_row.values()) != list(range(frame.rows)):
            sys.exit(f"{path}: the header must have {expected}, once each.")
        seen = set()
        for row in rows:
            c = frame.col_of(row[0])
            if c is None:  # e.g. the '(type)' line
                continue
            if c in seen:
                sys.exit(f"{path}: rank '{row[0]}' appears twice.")
            seen.add(c)
            for j, r in col_row.items():
                if j < len(row):
                    cells[r][c] = row[j]
        if len(seen) != frame.cols:
            missing = [frame.ranks[c] for c in range(frame.cols) if c not in seen]
            sys.exit(f"{path}: missing table rows: {', '.join(missing)}.")
        return cells

    if any(frame.col_of(h) is not None for h in header[1:]):  # horizontal: columns are ranks
        col_of = {j: frame.col_of(h) for j, h in enumerate(header[1:], 1)
                  if frame.col_of(h) is not None}
        if sorted(col_of.values()) != list(range(frame.cols)):
            sys.exit(f"{path}: the header must have the ranks {' '.join(frame.ranks)}, once each.")
        seen = set()
        for row in rows:
            r = frame.row_of(row[0])
            if r is None:
                continue
            if r in seen:
                sys.exit(f"{path}: row '{row[0]}' appears twice.")
            seen.add(r)
            for j, c in col_of.items():
                if j < len(row):
                    cells[r][c] = row[j]
        if len(seen) != frame.rows:
            sys.exit(f"{path}: missing table rows; expected {expected}.")
        return cells

    sys.exit(f"{path}: unrecognized header (expected the suits {' '.join(frame.suits)} "
             f"or the ranks {' '.join(frame.ranks)}).")


def check_frame_id(text, path, frame):
    """A saved table only makes sense with the frame it was saved from."""
    saved_id = re.search(r"^\s*frame-id\s*:\s*([0-9a-f]{8})\s*$", text, re.M)
    if not saved_id or saved_id.group(1) == frame.fingerprint():
        return
    saved = re.search(r"^\s*frame\s*:\s*(.+?)\s*$", text, re.M)
    sys.exit(f"{path} was saved with a different frame"
             f"{f' ({saved.group(1)})' if saved else ''},\n"
             f"but the frame in use is: {frame.describe()}.\n"
             "Pass the --frame it was saved with. (Tables without a `frame-id` line are not checked.)")


def read_hung(path, frame):
    """Read the table of the frame as it is hung now, without checking the names against any decks.

    Returns ({(row, col): (name as written, pinned)}, number of jokers or None).
    """
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        sys.exit(f"The current-frame file {path} does not exist.")
    except (OSError, UnicodeDecodeError) as err:
        sys.exit(f"Cannot read the current-frame file {path}: {err}")
    check_frame_id(text, path, frame)
    cells = _read_table(text, path, frame)
    m = re.search(r"^\s*jokers\s*:\s*(\d+)", text, re.M)
    k = int(m.group(1)) if m and frame.special_row else None
    if k is not None and k not in frame.joker_counts(0, frame.cols):
        sys.exit(f"{path}: 'jokers' must be a number up to {frame.cols} with the same parity as "
                 f"the number of columns, so the backs are balanced on both sides.")
    hung = {}
    for r, row in enumerate(cells):
        for c, cell in enumerate(row):
            written = "" if cell is None else str(cell).strip()
            if written in EMPTY_CELLS:
                continue
            pinned = written.endswith("!")
            if pinned:
                written = written[:-1].strip()
            if written:
                hung[(r, c)] = (written, pinned)
    return hung, k


def load_current(path, decks, frame):
    """Read the frame as it is hung now, keeping the cells whose name is one of `decks`.

    Returns ({(row, col): (deck, pinned)}, number of jokers or None).
    """
    hung, k = read_hung(path, frame)
    by_lower = {name.lower(): name for name in decks}
    current, unknown = {}, set()
    for pos, (written, pinned) in hung.items():
        name = by_lower.get(written.lower())
        if name is None:
            unknown.add(written)
        else:
            current[pos] = (name, pinned)
    if unknown:
        print("WARNING: the current frame has names that are not in the decks file "
              f"(treated as empty slots): {', '.join(sorted(unknown))}")
    return current, k


def save_frame(path, frame, k, result, orientation="vertical"):
    """Write the frame as an aligned, labeled table that --current can read back."""
    side = (frame.cols - k) // 2
    types = [JOKER if side <= c < side + k else BACK for c in range(frame.cols)]
    last = frame.rows - 1
    special = frame.special_row

    def cell(r, c):
        return result.get((r, c)) or "·"

    if orientation == "horizontal":
        header = ["Suit"] + frame.ranks
        rows = [[frame.suits[r]] + [cell(r, c) for c in range(frame.cols)]
                for r in range(len(frame.suits))]
        if special:
            rows.append([f"Row {frame.rows}"] + [cell(last, c) for c in range(frame.cols)])
            rows.append(["(type)"] + types)
    else:
        header = ["Card"] + frame.suits + ([f"Row {frame.rows}", "(type)"] if special else [])
        rows = [[frame.ranks[c]] + [cell(r, c) for r in range(len(frame.suits))]
                + ([cell(last, c), types[c]] if special else []) for c in range(frame.cols)]
    widths = [max(len(x) for x in col) for col in zip(header, *rows)]

    def line(cells):
        return "| " + " | ".join(x.ljust(w) for x, w in zip(cells, widths)) + " |"

    separator = "|" + "|".join("-" * (w + 2) for w in widths) + "|"
    lines = ["Frame saved by card_frame.py",
             "Use it with:  python card_frame.py decks.yaml --current <this file>",
             "If what is hung differs, edit the names: · = empty slot; "
             "a trailing ! (Japan!) pins that slot.",
             "",
             f"frame: {frame.describe()}",
             f"frame-id: {frame.fingerprint()}"]
    if special:
        lines.append(f"jokers: {k}")
    lines += ["", line(header), separator] + [line(r) for r in rows]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Frame saved to {path}")


def keep_bonus(decks, slots, current, move_cost):
    """B[deck, slot]: bonus for leaving a card where it is already hung."""
    index = {name: i for i, name in enumerate(decks)}
    B = np.zeros((len(decks), len(slots)))
    for x, (r, c, _) in enumerate(slots):
        if current and (r, c) in current:
            name, pinned = current[(r, c)]
            B[index[name], x] = P_PINNED if pinned else move_cost
    return B


def count_changes(result, current):
    """(cards to take down, cards to hang) compared with the current frame."""
    remove = sum(1 for pos, (name, _) in current.items() if result.get(pos) != name)
    hang = sum(1 for pos, name in result.items()
               if pos not in current or current[pos][0] != name)
    return remove, hang


def print_changes(slots, result, current):
    changes = [(r, c, t, current.get((r, c), (None,))[0], result.get((r, c)))
               for r, c, t in slots if current.get((r, c), (None,))[0] != result.get((r, c))]
    print(f"\nChanges from the current frame ({len(changes)} slots):")
    if not changes:
        print("  none: the current frame is already optimal for these lists.")
    for r, c, card, before, after in changes:
        print(f"  row {r + 1}, col {c + 1} ({card}): {before or '(empty)'} -> {after or '(empty)'}")


# --------------------------------------------------------------------------- position optimizer

class _Layout:
    """A layout with O(1) swap evaluation.

    owner[x] is the deck at slot x (the last index means "empty"). E[d, w] is what deck d
    would "feel" at slot w from everything currently hung, so a swap is scored from E alone
    and E is only updated when a swap is applied.
    """

    def __init__(self, owner, P, K, D0, is_joker, is_back):
        self.P, self.K, self.D0 = P, K, D0
        self.is_joker, self.is_back = is_joker, is_back
        self.owner = list(owner)
        slots = range(len(self.owner))
        self.E = K[:, self.owner] @ D0
        self.pref = float(sum(P[self.owner[x], x] for x in slots))
        self.cost = 0.5 * float(sum(self.E[self.owner[x], x] for x in slots))
        n1 = P.shape[0]
        self.jokers, self.backs = [0] * n1, [0] * n1
        for x, d in enumerate(self.owner):
            self.jokers[d] += is_joker[x]
            self.backs[d] += is_back[x]
        # Never give a deck more jokers/backs than it already has (and at least one).
        self.joker_cap = [max(1, v) for v in self.jokers]
        self.back_cap = [max(1, v) for v in self.backs]
        self.joker_cap[-1] = self.back_cap[-1] = 10**9

    def delta(self, x, y):
        """(d_pref, d_cost, dj, db) if slots x and y swapped occupants, or None if not allowed."""
        owner, P, K, E = self.owner, self.P, self.K, self.E
        A, B = owner[x], owner[y]
        if A == B:
            return None
        pref_Ay, pref_Bx = P[A, y], P[B, x]
        if pref_Ay <= P_IMPOSSIBLE / 2 or pref_Bx <= P_IMPOSSIBLE / 2:
            return None
        dj = self.is_joker[y] - self.is_joker[x]
        db = self.is_back[y] - self.is_back[x]
        if dj and (self.jokers[A] + dj > self.joker_cap[A] or self.jokers[B] - dj > self.joker_cap[B]):
            return None
        if db and (self.backs[A] + db > self.back_cap[A] or self.backs[B] - db > self.back_cap[B]):
            return None
        d_pref = pref_Ay + pref_Bx - P[A, x] - P[B, y]
        dxy = self.D0[x, y]
        kab = K[A, B] * dxy
        d_cost = (E[A, y] - K[A, A] * dxy) + (E[B, x] - K[B, B] * dxy) \
            - (E[A, x] - kab) - (E[B, y] - kab)
        return d_pref, d_cost, dj, db

    def swap(self, x, y, d_pref, d_cost, dj, db):
        A, B = self.owner[x], self.owner[y]
        self.owner[x], self.owner[y] = B, A
        self.E += np.outer(self.K[:, B] - self.K[:, A], self.D0[x] - self.D0[y])
        self.jokers[A] += dj
        self.jokers[B] -= dj
        self.backs[A] += db
        self.backs[B] -= db
        self.pref += d_pref
        self.cost += d_cost


def optimize_positions(owner, P, slots, K, iterations, seed, verbose, t_start=None):
    """Move decks between slots to keep same-deck and same-color cards apart.

    Simulated annealing over swaps of two slots' occupants, followed by a greedy pass that
    applies every swap that still helps, so the result is a local optimum: running it again
    on its own output changes nothing. `t_start` is the initial temperature; a low value
    refines the given layout instead of reshuffling it. Returns (owner, spread cost).
    """
    S = len(slots)
    pos = np.array([(r, c) for r, c, _ in slots], dtype=float)
    d2 = ((pos[:, None, :] - pos[None, :, :]) ** 2).sum(-1)
    np.fill_diagonal(d2, 1.0)
    D0 = 1.0 / d2
    np.fill_diagonal(D0, 0.0)
    is_joker = [int(t == JOKER) for _, _, t in slots]
    is_back = [int(t == BACK) for _, _, t in slots]

    state = _Layout(owner, P, K, D0, is_joker, is_back)
    if K.max() <= 0:
        return state.owner, state.cost

    if iterations > 0:
        rng = random.Random(seed)
        t_hi = t_start if t_start is not None else max(float(K.max()), 1.0)
        t_lo = min(0.05, t_hi)
        alpha = (t_lo / t_hi) ** (1.0 / iterations)
        temp = t_hi
        best_value, best_owner = state.pref - state.cost, list(state.owner)
        quarter = iterations // 4
        for it in range(1, iterations + 1):
            temp *= alpha
            if verbose and quarter and it % quarter == 0:
                print(f"{100 * it // iterations}%", end=" ", flush=True)
            x, y = rng.randrange(S), rng.randrange(S)
            d = state.delta(x, y)
            if d is None:
                continue
            gain = d[0] - d[1]
            if gain < 0 and (gain < -30 * temp or rng.random() >= math.exp(gain / temp)):
                continue
            state.swap(x, y, *d)
            value = state.pref - state.cost
            if value > best_value + 1e-9:
                best_value, best_owner = value, list(state.owner)
        state = _Layout(best_owner, P, K, D0, is_joker, is_back)

    improved = True
    while improved:
        improved = False
        for x in range(S):
            for y in range(x + 1, S):
                d = state.delta(x, y)
                if d is not None and d[0] - d[1] > 1e-9:
                    state.swap(x, y, *d)
                    improved = True
    return state.owner, state.cost


def owner_from_current(decks, slots, current, fill):
    """The current frame as an owner list, or None if it no longer fits these decks.

    It fits when every hung card is still usable and the frame is complete: in fill mode every
    slot is occupied and every deck appears; otherwise every deck appears exactly once.
    """
    if not current:
        return None
    names = list(decks)
    index = {name: i for i, name in enumerate(names)}
    n = len(names)
    owner = [n] * len(slots)
    for x, (r, c, card) in enumerate(slots):
        if (r, c) in current:
            name = current[(r, c)][0]
            if card_score(decks[name], card) <= P_IMPOSSIBLE / 2:
                return None
            owner[x] = index[name]
    placed = [d for d in owner if d < n]
    if len(set(placed)) < n or (fill and len(placed) < len(owner)) or (not fill and len(placed) > n):
        return None
    return owner


def preference_total(owner, P):
    return float(sum(P[d, x] for x, d in enumerate(owner)))


def duplicate_cost(owner, slots, n, dup_penalty):
    """Fill-mode cost of repeats: the j-th extra normal card of a deck costs dup_penalty * j,
    and a second joker or back costs P_EXTRA."""
    normal, jokers, backs = [0] * n, [0] * n, [0] * n
    for x, d in enumerate(owner):
        if d < n:
            kind = slots[x][2]
            if kind == JOKER:
                jokers[d] += 1
            elif kind == BACK:
                backs[d] += 1
            else:
                normal[d] += 1
    extras = sum(max(0, v - 1) for v in jokers + backs)
    return sum(dup_penalty * c * (c - 1) / 2 for c in normal) + P_EXTRA * extras


def refine(starts, P, slots, K, iterations, seed, verbose, t_start, penalty):
    """Optimize positions from each start and keep the best. Earlier starts win ties.

    penalty(owner) is the part of the objective the optimizer does not move (e.g. duplicates).
    Returns (objective, owner, spread cost).
    """
    best = None
    for start in starts:
        owner, spread = optimize_positions(start, P, slots, K, iterations, seed, verbose, t_start)
        value = preference_total(owner, P) - spread - penalty(owner)
        if best is None or value > best[0] + 1e-9:
            best = (value, owner, spread)
    return best


# --------------------------------------------------------------------------- solvers
# Both return (objective, slots, result, duplicates, info) or None if no layout fits.
#   result:     {(row, col): deck name}
#   duplicates: set of (row, col) holding a deck's extra cards

def solve_unique(decks, frame, k, K, iterations, seed, verbose=True, current=None,
                 move_cost=0.0, **_):
    """One card per deck: an exact assignment problem (Hungarian algorithm)."""
    names = list(decks)
    n = len(names)
    slots = frame.build_slots(k)
    S = len(slots)
    base = np.array([[card_score(decks[nm], t) for _, _, t in slots] for nm in names], dtype=float)
    base = np.where(base > P_IMPOSSIBLE / 2, base + keep_bonus(decks, slots, current, move_cost), base)
    # Tiny noise only breaks ties, so each seed yields a different but equally good layout.
    noisy = base + np.random.default_rng(seed).uniform(0, 0.01, base.shape)
    rows, cols = linear_sum_assignment(noisy, maximize=True)
    if (base[rows, cols] <= P_IMPOSSIBLE / 2).any():
        return None
    total = base[rows, cols].sum()
    owner = [n] * S
    for i, j in zip(rows, cols):
        owner[j] = i

    spread, has_color = 0.0, any(d["tags"] for d in decks.values())
    if has_color:
        P = np.vstack([base, np.zeros((1, S))])
        warm = owner_from_current(decks, slots, current, fill=False)
        starts = ([warm] if warm else []) + [owner]
        total, owner, spread = refine(starts, P, slots, K, iterations, seed, verbose,
                                      max(move_cost, 1.0) if current else None, lambda o: 0.0)
    result = {(slots[x][0], slots[x][1]): names[owner[x]] for x in range(S) if owner[x] < n}
    info = (summary(result, decks, slots, spread, has_color, False, current)
            if has_color or current else "")
    return total, slots, result, set(), info


def solve_fill(decks, frame, k, K, max_copies, dup_penalty, iterations, seed, verbose=True,
               current=None, move_cost=0.0, **_):
    """Fill every slot.

    Each deck becomes a set of interchangeable "copies": normal-card copies (the first
    is mandatory, each further one costs more, which spreads duplicates evenly), plus one
    joker and one back. A second joker/back exists only as a last resort (P_EXTRA).
    """
    names = list(decks)
    n = len(names)
    slots = frame.build_slots(k)
    S = len(slots)
    copies = []
    for i in range(n):
        copies += [(i, "N", j) for j in range(max_copies)]
        if frame.special_row:
            copies += [(i, "J", 0), (i, "J", 1), (i, "B", 0), (i, "B", 1)]
    B = keep_bonus(decks, slots, current, move_cost)
    value = np.full((S, len(copies)), float(P_IMPOSSIBLE))
    for si, (_, _, card) in enumerate(slots):
        is_joker, is_back = card == JOKER, card == BACK
        for ci, (i, kind, j) in enumerate(copies):
            deck = decks[names[i]]
            score = card_score(deck, card)
            if score <= P_IMPOSSIBLE / 2:
                continue
            if kind == "N":
                if is_joker or is_back:
                    continue
                if j > 0 and score == P_REQUIRED:
                    score = P_FAVORITE
                value[si, ci] = score - dup_penalty * j + (P_FIRST if j == 0 else 0) + B[i, si]
            elif (kind == "J" and is_joker) or (kind == "B" and is_back):
                if j > 0:
                    score = P_FAVORITE if score == P_REQUIRED else score
                    score -= P_EXTRA
                value[si, ci] = score + B[i, si]
    noisy = value + np.random.default_rng(seed).uniform(0, 0.01, value.shape)
    rows, cs = linear_sum_assignment(noisy, maximize=True)
    if (value[rows, cs] <= P_IMPOSSIBLE / 2).any():
        return None
    if len({copies[c][0] for c in cs if copies[c][1] == "N" and copies[c][2] == 0}) < n:
        return None

    owner = [n] * S
    for slot_i, copy_i in zip(rows, cs):
        owner[slot_i] = copies[copy_i][0]
    prefs = np.array([[card_score(decks[nm], t) for _, _, t in slots] for nm in names], dtype=float)
    prefs = np.where(prefs > P_IMPOSSIBLE / 2, prefs + B, prefs)
    P = np.vstack([prefs, np.zeros((1, S))])
    # The assignment only decides how many cards each deck gets; when a frame is already hung,
    # also start from it, so an unchanged setup stays exactly as it is.
    warm = owner_from_current(decks, slots, current, fill=True)
    starts = ([warm] if warm else []) + [owner]
    total, owner, spread = refine(
        starts, P, slots, K, iterations, seed, verbose, max(move_cost, 1.0) if current else None,
        lambda o: duplicate_cost(o, slots, n, dup_penalty))
    result = {(slots[x][0], slots[x][1]): names[owner[x]] for x in range(S)}
    dups = mark_duplicates(result, slots, decks)
    has_color = any(d["tags"] for d in decks.values())
    info = summary(result, decks, slots, spread, has_color, True, current)
    return total, slots, result, dups, info


def search_layouts(decks, frame, solver, ks, verbose=True, **kw):
    """Try every joker count in ks and return (objective, k, slots, result, dups, info) of the best."""
    best = None
    t0 = time.time()
    for i, k in enumerate(ks, 1):
        t1 = time.time()
        if verbose:
            what = (f"Trying {k} jokers and {(frame.cols - k) // 2} backs on each side"
                    if frame.special_row else "Laying out the frame")
            print(f"[{i}/{len(ks)}] {what}...", end=" ", flush=True)
        out = solver(decks, frame, k, verbose=verbose, **kw)
        if out is None:
            if verbose:
                print("impossible (a deck does not fit).")
            continue
        total, slots, result, dups, info = out
        key = (total, -abs(k - frame.joker_target))  # ties: prefer a typical joker count
        is_best = best is None or key > best[0]
        if is_best:
            best = (key, total, k, slots, result, dups, info)
        if verbose:
            print(f"score {total:.0f}{info} ({time.time() - t1:.1f}s)"
                  f"{'  <- best so far' if is_best else ''}")
    if best is None:
        sys.exit("No layout fits all the decks with these parameters.")
    if verbose:
        print(f"Done in {time.time() - t0:.1f}s."
              + (f" Best option: {best[2]} jokers." if frame.special_row else ""))
    return best[1:]


def _run_job(args):
    decks, frame, fill, ks, kw = args
    solver = solve_fill if fill else solve_unique
    return search_layouts(decks, frame, solver, ks, verbose=False, **kw)


def generate_proposals(decks, frame, fill, ks, kw, count, seed, verbose=True):
    """Generate up to `count` distinct layouts, one per seed, in parallel."""
    if count == 1:
        solver = solve_fill if fill else solve_unique
        return [search_layouts(decks, frame, solver, ks, verbose=verbose, **dict(kw, seed=seed))]
    proposals, seen = [], set()
    next_seed = seed
    for _ in range(3):  # a few rounds to replace duplicates
        missing = count - len(proposals)
        if missing <= 0:
            break
        seeds = list(range(next_seed, next_seed + missing))
        next_seed += missing
        jobs = [(decks, frame, fill, ks, dict(kw, seed=s)) for s in seeds]
        t0 = time.time()
        results = []
        try:
            with concurrent.futures.ProcessPoolExecutor() as pool:
                futures = {pool.submit(_run_job, job): s for job, s in zip(jobs, seeds)}
                for fut in concurrent.futures.as_completed(futures):
                    results.append(fut.result())
                    if verbose:
                        print(f"  proposal with seed {futures[fut]} ready "
                              f"({len(results)}/{missing}, {time.time() - t0:.1f}s)", flush=True)
        except (OSError, concurrent.futures.process.BrokenProcessPool):
            results = []
            for job, s in zip(jobs, seeds):
                results.append(_run_job(job))
                if verbose:
                    print(f"  proposal with seed {s} ready ({time.time() - t0:.1f}s)", flush=True)
        for res in results:
            key = frozenset(res[3].items())
            if key not in seen:
                seen.add(key)
                proposals.append(res)
    if len(proposals) < count and verbose:
        print(f"Note: only {len(proposals)} distinct proposals found "
              "(your preferences leave little room for variation).")
    return proposals


# --------------------------------------------------------------------------- decks file template

def yaml_name(name):
    """A deck name as a YAML key, quoted when YAML would misread it (No, a: b, x # y)."""
    return yaml.safe_dump(name, allow_unicode=True, width=10**6, default_flow_style=True).splitlines()[0]


def clean_names(text):
    """Deck names from a comma- or line-separated text, without blanks or repeats (case-insensitive)."""
    names, seen = [], {}
    for raw in re.split(r"[,\n]", text or ""):
        name = " ".join(raw.split())
        if not name:
            continue
        if name.lower() in seen:
            if seen[name.lower()] != name:
                print(f"WARNING: '{name}' is the same deck as '{seen[name.lower()]}' and is listed once.")
            continue
        seen[name.lower()] = name
        names.append(name)
    return names


def example_decks(frame):
    """Two documented example decks, as YAML text, using only cards that exist in this frame."""
    ranks, suits = frame.ranks, frame.suits
    a = ranks[0] + suits[0]
    b = ranks[-1] + suits[-1]
    c = ranks[len(ranks) // 2] + suits[len(suits) // 2]
    d = ranks[-1] + suits[0]
    e = ranks[min(1, len(ranks) - 1)] + suits[-1]
    group = next(iter(frame.groups), "ANY")
    rows = [
        ("Japan:", ""),
        (f"  favorites: [{b}, {c}]", "cards you love: the deck gets one of these when it can"),
        (f"  second_choices: [{group}]", "acceptable alternatives (a group stands for all its cards)"),
        (f"  required: {a}", "this card MUST be the one used for the deck"),
        (f"  missing: [{d}]", "cards the deck does not have, or that cannot be used"),
        (f"  avoid: [{e}]", "cards you would rather not see: used only as a last resort"),
    ]
    if frame.special_row:
        rows.append(("  no_joker: true", "shorthand for `missing: [JOKER]`"))
    rows += [
        ("  color: [red, gold]", "dominant tone(s): similar decks are kept apart in the frame"),
        ("", ""),
        ("Norway:", ""),
        (f"  favorites: [{group}]", "a whole group..."),
        (f"  avoid: [{b}]", "...except this card: `avoid` wins over `favorites`"),
    ]
    if group != "ANY":
        rows.append(("  second_choices: [ANY]", "anything else is acceptable"))
    width = max(len(text) for text, _ in rows) + 2
    return "\n".join(f"{text.ljust(width)}# {note}" if note else text for text, note in rows)


def cards_hung(frame, hung, k, path):
    """The cards each deck has in a hung frame, as {key: (name, [cards in frame order], cards hung)}.

    Names are matched ignoring case; the first spelling in frame order is kept. A card that is hung
    twice (a deck with two backs) is listed once but counted twice.
    """
    if frame.special_row and k is None and any(r == frame.rows - 1 for r, _ in hung):
        sys.exit(f"{path}: the last row has cards but the table has no `jokers:` line, "
                 "so jokers cannot be told from backs.")
    slots = frame.build_slots(k or 0)
    card_at = {(r, c): t for r, c, t in slots}
    order = {(r, c): i for i, (r, c, _) in enumerate(slots)}
    decks = {}
    for pos in sorted(hung, key=order.get):
        written = hung[pos][0]
        entry = decks.setdefault(written.lower(), [written, [], 0])
        entry[2] += 1
        if card_at[pos] not in entry[1]:
            entry[1].append(card_at[pos])
    return {key: tuple(entry) for key, entry in decks.items()}


def template_text(frame, decks_path, frame_path, entries, notes=()):
    """The decks file to write. `entries` is a list of (name, favorites, second_choices, note)."""
    vocabulary = ", ".join(frame.vocabulary())
    run = f"python card_frame.py {decks_path}" + (f" --frame {frame_path}" if frame_path else "")
    lines = [
        "# Decks file for card_frame.py: one entry per deck (a country or a collection).",
        "# Fill in `favorites` and `second_choices` for each deck; every other setting is optional.",
        f"# Run it with:  {run}",
        *[f"# {note}" for note in notes],
        "#",
        f"# Cards are written rank + suit, for example {frame.ranks[0]}{frame.suits[0]} "
        f"(ranks: {' '.join(frame.ranks)}; suits: {' '.join(frame.suits)}).",
        f"# Also valid: {vocabulary}.",
        "#",
        "# Two examples with every option (copy what you need and remove the leading \"# \"):",
        "#",
    ]
    lines += [f"# {line}" if line else "#" for line in example_decks(frame).splitlines()]
    lines.append("")
    for name, favorites, second, note in entries:
        lines.append(f"{yaml_name(name)}:" + (f"  # {note}" if note else ""))
        lines.append(f"  favorites: [{', '.join(favorites)}]")
        lines.append(f"  second_choices: [{', '.join(second)}]")
        lines.append("")
    return "\n".join(lines)


def init_template(a):
    """Write a decks file to fill in, instead of reading one."""
    frame = load_frame(a.frame) if a.frame else FRENCH
    check_output_file("the decks file", a.decks)
    if Path(a.decks).exists() and not a.force:
        sys.exit(f"{a.decks} already exists, so it was not overwritten. Use --force to replace it.")
    decks = {name.lower(): (name, []) for name in clean_names(a.names)}  # typed names keep spelling and order
    typed = list(decks)
    counts, notes, fill_as = {}, [], a.fill_as or "favorites"
    if a.from_current:
        hung, k = read_hung(a.from_current, frame)
        for key, (name, cards, count) in cards_hung(frame, hung, k, a.from_current).items():
            decks[key] = (decks[key][0] if key in decks else name, cards)
            counts[key] = count
        typed += sorted(key for key in decks if key not in typed)  # the others, alphabetically
        other = "second_choices" if fill_as == "favorites" else "favorites"
        notes = [f"`{fill_as}` were filled from the cards hung in {a.from_current}: "
                 f"move the ones you only hung for looks to `{other}`."]
    if not decks:
        decks = {name.lower(): (name, []) for name in ("My first deck", "My second deck")}
    entries = []
    for key in typed or list(decks):
        name, cards = decks[key]
        note = f"{counts[key]} card{'s' if counts[key] != 1 else ''} hung" if key in counts else ""
        entries.append((name, cards, [], note) if fill_as == "favorites" else (name, [], cards, note))
    with open(a.decks, "w", encoding="utf-8") as f:
        f.write(template_text(frame, a.decks, a.frame, entries, notes))
    load_decks(a.decks, frame)  # the file must be one the script itself can read
    run = f"python card_frame.py {a.decks}" + (f" --frame {a.frame}" if a.frame else "")
    if a.from_current:
        found = sorted(((decks[key][0], count) for key, count in counts.items()), key=lambda i: i[0].lower())
        print(f"Read {sum(n for _, n in found)} cards of {len(found)} decks from {a.from_current}:")
        for name, count in found:
            print(f"  {name:<24}{count} card{'s' if count != 1 else ''}")
        single = [name for name, count in found if count == 1]
        if single and len(found) > 1:
            print(f"Decks with a single card (a misspelled name?): {', '.join(single)}")
    print(f"Template written to {a.decks} with {len(entries)} deck{'s' if len(entries) != 1 else ''}.")
    print("Fill in favorites and second_choices for each deck (the examples at the top show every option), then run:")
    print(f"  {run}")


# --------------------------------------------------------------------------- output

CATEGORY_COLORS = {
    "required": "#f4c542",
    "favorite": "#7ccf8c",
    "second": "#9cc4ee",
    "neutral": "#e0e0e0",
    "avoid": "#f2a5a5",
}

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".svg")
SUIT_FILE_NAMES = {"♥": "hearts", "♦": "diamonds", "♣": "clubs", "♠": "spades"}

SUIT_SYMBOLS = {"♥": "♥", "♦": "♦", "♣": "♣", "♠": "♠",
                "hearts": "♥", "diamonds": "♦", "clubs": "♣", "spades": "♠"}


def _holder_text(card, holders, decks):
    who = holders.get(card, [])
    if not who:
        return "slot left free"
    if card in (JOKER, BACK):
        names = sorted({name for name, _ in who})
        shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
        return f"all {card.lower()} slots go to {shown}"
    name, is_dup = who[0]
    return f"held by {name} ({'dup, ' if is_dup else ''}{category(decks[name], card)})"


def explain_misses(slots, result, dups, decks):
    """For each deck that got less than the best it rated, say who holds the better cards."""
    card_at = {(r, c): t for r, c, t in slots}
    holders, mine = {}, {}
    for pos, name in result.items():
        holders.setdefault(card_at[pos], []).append((name, pos in dups))
        mine.setdefault(name, []).append(card_at[pos])
    order = {card: i for i, card in enumerate(dict.fromkeys(card_at[(r, c)] for r, c, _ in slots))}
    lines = []
    for name in sorted(decks):
        deck = decks[name]
        if name not in mine:
            continue
        main = max(mine[name], key=lambda c: (card_score(deck, c), c not in (JOKER, BACK)))
        top = card_score(deck, main)
        better = sorted((c for c in order if card_score(deck, c) > top),
                        key=lambda c: (-card_score(deck, c), order[c]))
        if not better:
            continue
        wanted = "; ".join(f"{c} ({category(deck, c)}): {_holder_text(c, holders, decks)}"
                           for c in better[:3])
        more = f"; and {len(better) - 3} more" if len(better) > 3 else ""
        lines.append(f"{name}: has {main} ({category(deck, main)}), wanted {wanted}{more}")
    return lines


def print_report(frame, k, slots, result, dups, decks, current=None):
    card_at = {(r, c): t for r, c, t in slots}
    if frame.special_row:
        print(f"\nJokers in row {frame.rows}: {k} ({(frame.cols - k) // 2} backs on each side)\n")
    else:
        print()
    width = min(12, 150 // frame.cols)
    for r in range(frame.rows):
        line = []
        for c in range(frame.cols):
            name = result.get((r, c))
            if name and (r, c) in dups:
                text = name[:width - 2] + "*"
            else:
                text = name[:width - 1] if name else "·"
            line.append(text.ljust(width))
        print(" ".join(line))
    if dups:
        print("\n(* = duplicate card)")
    print()

    positions = {name: [] for name in decks}
    for pos, name in result.items():
        positions[name].append(pos)
    print(f"{'Deck':<20}Cards")
    for name in sorted(decks):
        plist = sorted(positions[name], key=lambda p: (p in dups, p))
        parts = [f"{card_at[p]} ({'dup, ' if p in dups else ''}{category(decks[name], card_at[p])})"
                 for p in plist]
        required = decks[name]["required"]
        warning = ""
        if required and required not in [card_at[p] for p in plist]:
            warning = f"   !! REQUIRED CARD NOT GIVEN ({required}) !!"
        print(f"{name:<20}{', '.join(parts)}{warning}")
    misses = explain_misses(slots, result, dups, decks)
    print("\nMissed preferences:" if misses else "\nEvery deck got its top-rated card.")
    for line in misses:
        print(f"  {line}")
    print(f"\nEmpty slots: {len(slots) - len(result)}")
    if current:
        print_changes(slots, result, current)


def tag_css(tag):
    if tag in TAG_COLORS:
        return TAG_COLORS[tag]
    hue = sum(ord(ch) * 31 ** i for i, ch in enumerate(tag)) % 360  # stable, unlike hash()
    return f"hsl({hue},60%,50%)"


def image_id(card):
    """File name (without extension) of a card's photo: A♠ -> A-spades, 7oros -> 7oros."""
    for symbol, name in SUIT_FILE_NAMES.items():
        if card.endswith(symbol):
            return f"{card[:-1]}-{name}"
    return card


class PhotoLibrary:
    """Photos of the cards, found as <folder>/<deck>/<card id>.jpg (or .png, .webp, ...).

    Gives the address of a photo relative to the HTML page, so the page and the folder
    can be moved or published together.
    """

    def __init__(self, folder, html_path):
        self.folder = Path(folder)
        self.base = Path(html_path).resolve().parent
        self.looked, self.found = set(), set()

    def __call__(self, deck, card):
        key = (deck, card)
        self.looked.add(key)
        if Path(deck).name != deck or deck in (".", ".."):  # a deck name is not a path
            return None
        for ext in IMAGE_EXTENSIONS:
            path = self.folder / deck / (image_id(card) + ext)
            if path.is_file():
                self.found.add(key)
                return self._address(path.resolve())
        return None

    def _address(self, path):
        try:
            relative = os.path.relpath(path, self.base)
        except ValueError:  # another drive on Windows
            return path.as_uri()
        return urllib.parse.quote(relative.replace(os.sep, "/"))

    def summary(self):
        return f"Photos: {len(self.found)} of {len(self.looked)} cards have an image in {self.folder}."


def suit_symbol(suit):
    """The ♥ ♦ ♣ ♠ symbol for a suit label (the symbol itself or its English name), else None."""
    return SUIT_SYMBOLS.get(suit.lower())


def card_face(card, rank, suit):
    """A placeholder drawing of a card: rank in the corner, suit in the middle."""
    if card == JOKER:
        return '<div class="face joker"><span class="mid">★<br>JOKER</span></div>'
    if card == BACK:
        return '<div class="face back"></div>'
    symbol = suit_symbol(suit)
    if symbol:
        tone = "red" if symbol in "♥♦" else "black"
        return (f'<div class="face {tone}"><span class="rk">{html.escape(rank)}<br>{symbol}</span>'
                f'<span class="mid big">{symbol}</span></div>')
    # Other suits get their name and a stable color of their own.
    return (f'<div class="face" style="color:{tag_css(suit.lower())}">'
            f'<span class="rk">{html.escape(rank)}</span><span class="mid">{html.escape(suit)}</span></div>')


def _plain_cell(card, name, is_dup, changed, before, decks):
    stripe = ""
    if name:
        color = CATEGORY_COLORS[category(decks[name], card)]
        body = f"<b>{html.escape(name)}</b>" + (" <i>(dup)</i>" if is_dup else "")
        if changed:
            body += f'<small class="was">was: {html.escape(before or "empty")}</small>'
        border = "1px dashed #555" if is_dup else "1px solid #888"
        opacity = "0.8" if is_dup else "1"
        tags = decks[name]["tags"]
        if tags:
            stripe = f"border-left:7px solid {tag_css(tags[0])};"
    else:
        color, body, border, opacity = "#fff", "&nbsp;", "2px dashed #bbb", "1"
        if changed:
            body = f'<small class="was">remove: {html.escape(before)}</small>'
    outline = "outline:3px solid #e8590c;outline-offset:-1px;" if changed else ""
    return (f'<div class="c" style="background:{color};border:{border};{stripe}{outline}'
            f'opacity:{opacity}"><small>{html.escape(card)}</small>{body}</div>')


def _card_cell(card, parts, name, is_dup, changed, before, decks, photos=None):
    face = card_face(card, *parts.get(card, ("", "")))
    classes = ["t"] + (["dup"] if is_dup else []) + (["chg"] if changed else [])
    tip, bar, band = html.escape(card), "", ""
    if name:
        deck = decks[name]
        tags = deck["tags"]
        if tags:
            bar = f'<i class="tag" style="background:{tag_css(tags[0])}"></i>'
            if card == BACK:
                face = face.replace('class="face back"', f'class="face back" style="--back:{tag_css(tags[0])}"')
        photo = photos(name, card) if photos else None
        if photo:
            face += (f'<img class="photo" src="{html.escape(photo)}" loading="lazy" '
                     f'alt="{html.escape(name)}: {html.escape(card)}" onerror="this.remove()">')
        label = html.escape(name) + (" <i>(dup)</i>" if is_dup else "")
        if changed:
            label += f'<small>was: {html.escape(before or "empty")}</small>'
        color = CATEGORY_COLORS[category(deck, card)]
        band = f'<span class="name" style="background:{color}">{label}</span>'
        tip = f"{html.escape(name)}: {tip}"
    else:
        classes.append("empty")
        if changed:
            band = f'<span class="name gone">remove: {html.escape(before)}</span>'
    return f'<div class="{" ".join(classes)}" title="{tip}">{face}{bar}{band}</div>'


def grid_html(frame, slots, result, dups, decks, current=None, style="cards", photos=None):
    card_at = {(r, c): t for r, c, t in slots}
    parts = {rank + suit: (rank, suit) for suit in frame.suits for rank in frame.ranks}
    cells = []
    for r in range(frame.rows):
        for c in range(frame.cols):
            card = card_at[(r, c)]
            name = result.get((r, c))
            before = current.get((r, c), (None,))[0] if current else None
            changed = current is not None and before != name
            if style == "plain":
                cells.append(_plain_cell(card, name, (r, c) in dups, changed, before, decks))
            else:
                cells.append(_card_cell(card, parts, name, (r, c) in dups, changed, before, decks, photos))
    return (f'<div class="wrap"><div class="g" style="--cols:{frame.cols}">'
            f'{"".join(cells)}</div></div>')


def write_html(path, frame, proposals, decks, current=None, title="Card frame", style="cards",
               images=None):
    legend = "".join(f'<span style="background:{v};padding:2px 8px;margin-right:6px">{k}</span>'
                     for k, v in CATEGORY_COLORS.items())
    if any(p[4] for p in proposals):
        legend += ('<span style="border:1px dashed #555;padding:2px 8px;'
                   'margin-right:6px">duplicate</span>')
    if current:
        legend += ('<span style="outline:3px solid #e8590c;outline-offset:-1px;padding:2px 8px;'
                   'margin-right:6px">changed from current frame</span>')
    legend += '<span style="border:2px dashed #bbb;padding:2px 8px">empty slot</span>'
    tags = sorted({t for d in decks.values() for t in d["tags"]})
    tag_legend = ""
    if tags:
        tag_legend = "<p>Deck color (left stripe): " + "".join(
            f'<span style="border-left:7px solid {tag_css(t)};padding:2px 8px;'
            f'margin-right:6px;background:#f4f4f4">{html.escape(t)}</span>' for t in tags) + "</p>"
    photos = PhotoLibrary(images, path) if images else None
    sections = []
    for i, (objective, k, slots, result, dups, info) in enumerate(proposals, 1):
        best = " (best score)" if i == 1 and len(proposals) > 1 else ""
        jokers = f" &mdash; {k} jokers in row {frame.rows}" if frame.special_row else ""
        sections.append(
            f"<h2>Proposal {i}{best}{jokers}</h2>"
            f'<p class="m">score {objective:.0f}{html.escape(info)}</p>'
            + grid_html(frame, slots, result, dups, decks, current, style, photos))
    title = html.escape(title)
    page = f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>
<style>
body{{font-family:sans-serif;margin:20px}}
.wrap{{overflow-x:auto}}
.g{{display:grid;grid-template-columns:repeat({frame.cols},1fr);gap:4px;max-width:1300px;
min-width:calc(var(--cols) * 80px)}}
.c{{min-height:60px;padding:4px;font-size:12px;display:flex;flex-direction:column;
justify-content:space-between;border-radius:4px;box-sizing:border-box}}
small{{color:#555}} .was{{color:#b34700}} .m{{color:#555;margin:0 0 8px}} h2{{margin:28px 0 4px}}
.t{{position:relative;aspect-ratio:5/7;border:1px solid #8a8a8a;border-radius:6px;overflow:hidden;
background:#fff;box-sizing:border-box}}
.t.dup{{border-style:dashed;border-color:#555}}
.t.empty{{border:2px dashed #bbb;background:transparent}}
.t.empty .face{{opacity:.35}}
.t.chg{{outline:3px solid #e8590c;outline-offset:-1px}}
.face{{position:absolute;inset:0;background:#fff;color:#222;font-family:Georgia,serif}}
.face.red{{color:#c0392b}}
.rk{{position:absolute;top:4px;left:9px;font:700 13px/1.1 Georgia,serif;text-align:center}}
.mid{{position:absolute;left:50%;top:42%;transform:translate(-50%,-50%);text-align:center;font-size:12px;
font-weight:700;line-height:1.1;max-width:88%}}
.mid.big{{font-size:38px;font-weight:400}}
.face.joker{{background:linear-gradient(135deg,#fff,#efe6ff);color:#6a3fb5}}
.face.back{{background-color:var(--back,#46608c);box-shadow:inset 0 0 0 4px #fff;
background-image:repeating-linear-gradient(45deg,rgba(255,255,255,.28) 0 4px,transparent 4px 9px)}}
.photo{{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}}
.tag{{position:absolute;left:0;top:0;bottom:0;width:5px;z-index:2}}
.name{{position:absolute;left:0;right:0;bottom:0;z-index:3;padding:2px 3px 2px 8px;font:600 10.5px/1.25 sans-serif;
color:#222;max-height:2.7em;overflow:hidden;overflow-wrap:break-word}}
.name small{{display:block;color:#7a3300;font-weight:400}}
.name.gone{{background:#ffe3d1}}
</style>
<h1>{title}</h1>
<p>{legend}</p>
{tag_legend}
{''.join(sections)}"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"HTML saved to {path} ({len(proposals)} proposal{'s' if len(proposals) != 1 else ''})")
    if photos:
        print(photos.summary())


# --------------------------------------------------------------------------- command line

def _number(kind, minimum, convert):
    """An argparse type: a number of the given kind that is at least `minimum`."""
    def parse(text):
        try:
            value = convert(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{text!r} is not {kind}") from None
        if value < minimum:
            raise argparse.ArgumentTypeError(f"must be at least {minimum}, not {text}")
        return value
    return parse


positive_int = _number("a whole number", 1, int)
count = _number("a whole number", 0, int)
weight = _number("a number", 0, float)


def check_output_file(option, path):
    """Fail now, not after the whole run, if the output cannot be written."""
    if os.path.normcase(str(path)) == os.path.normcase(os.devnull):
        return  # discarding the output is allowed (/dev/null, or nul on Windows)
    target = Path(path).resolve()
    if target.is_dir():
        sys.exit(f"{option}: {path} is a folder, not a file.")
    if not target.parent.is_dir():
        sys.exit(f"{option}: the folder {target.parent} does not exist.")


def build_parser():
    ap = argparse.ArgumentParser(
        description="Choose which card of each country's deck goes in each slot of a display frame.")
    ap.add_argument("decks", help="YAML file with the decks and your preferences "
                                  "(with --init: the file to create)")
    ap.add_argument("--frame", help="YAML file describing the frame (default: a French deck in 13x5)")
    ap.add_argument("--html", default="frame.html", help="output HTML file (default: frame.html)")
    ap.add_argument("--title", default="Card frame", help="heading of the HTML page (default: Card frame)")
    ap.add_argument("--images", metavar="DIR",
                    help="folder with photos of the cards, as DIR/<deck>/<card>.jpg (see the README)")
    ap.add_argument("--style", choices=["cards", "plain"], default="cards",
                    help="HTML look: slots drawn as cards (default) or as plain labeled boxes")
    ap.add_argument("--fill", action="store_true",
                    help="fill every slot, using extra cards of each deck as duplicates")
    ap.add_argument("-n", "--proposals", type=positive_int, default=1,
                    help="number of distinct layouts to generate (default: 1)")
    ap.add_argument("--current", help="table with the frame as it is hung now")
    ap.add_argument("--move-cost", type=weight, default=6,
                    help="cost of moving or replacing a card already hung (default: 6)")
    ap.add_argument("--change-jokers", action="store_true",
                    help="with --current, let the number of jokers change")
    ap.add_argument("--save", help="save the result as a table that --current can read")
    ap.add_argument("--orientation", choices=["vertical", "horizontal"], default="vertical",
                    help="table layout for --save: a row per rank (default) or per suit")
    ap.add_argument("--dup-penalty", type=weight, default=5,
                    help="cost of each repeat of the same deck in --fill (default: 5)")
    ap.add_argument("--spread", type=weight, default=20,
                    help="weight of keeping cards of the same deck apart (default: 20; 0 = off)")
    ap.add_argument("--color-weight", type=weight, default=4,
                    help="weight of keeping decks of the same color apart (default: 4; 0 = off)")
    ap.add_argument("--iterations", type=count, default=200000,
                    help="annealing iterations per joker count (default: 200000)")
    ap.add_argument("--seed", type=int, default=0, help="random seed (default: 0)")
    ap.add_argument("--max-copies", type=positive_int, default=None,
                    help="most cards of one deck in --fill (default: automatic)")
    ap.add_argument("--min-jokers", type=count, default=None,
                    help="fewest jokers to try (default: a quarter of the columns)")
    ap.add_argument("--max-jokers", type=count, default=None,
                    help="most jokers to try (default: three quarters of the columns)")
    ap.add_argument("--init", action="store_true",
                    help="write a decks file to fill in at DECKS instead of reading one")
    ap.add_argument("--names", help="with --init: names of the decks, separated by commas")
    ap.add_argument("--from-current", metavar="FILE",
                    help="with --init: fill the decks in from the cards hung in this table")
    ap.add_argument("--as", dest="fill_as", choices=["favorites", "second_choices"],
                    help="with --init --from-current: the list the hung cards go to (default: favorites)")
    ap.add_argument("--force", action="store_true", help="with --init: replace the file if it exists")
    ap.add_argument("--quiet", action="store_true", help="no progress messages")
    return ap


def use_utf8_output():
    """Card symbols crash print() when stdout is redirected under a legacy code page (Windows)."""
    for stream in (sys.stdout, sys.stderr):
        if (getattr(stream, "encoding", None) or "").lower().replace("-", "") != "utf8":
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, ValueError):
                pass


def main(argv=None):
    use_utf8_output()
    parser = build_parser()
    a = parser.parse_args(argv)
    if a.init:
        return init_template(a)
    for option, flag in (("names", "--names"), ("force", "--force"),
                         ("from_current", "--from-current"), ("fill_as", "--as")):
        if getattr(a, option):
            parser.error(f"{flag} only makes sense with --init")
    if a.images and not Path(a.images).is_dir():
        sys.exit(f"--images: {a.images} is not a folder.")
    check_output_file("--html", a.html)
    if a.save:
        check_output_file("--save", a.save)
    print(f"Reading {a.decks}...")
    frame = load_frame(a.frame) if a.frame else FRENCH
    if a.frame:
        print(f"Frame {a.frame}: {len(frame.ranks)} ranks x {len(frame.suits)} suits "
              f"({frame.cols} columns, {frame.rows} rows"
              f"{'' if frame.special_row else ', no joker row'}).")
    decks = load_decks(a.decks, frame)
    n, total_slots = len(decks), frame.slot_count
    if n > total_slots:
        sys.exit(f"There are {n} decks and only {total_slots} slots.")
    with_color = sum(1 for d in decks.values() if d["tags"])
    kw = dict(K=build_repulsion(decks, a.spread, a.color_weight), iterations=a.iterations)

    if a.fill:
        if n > frame.normal_slots:
            sys.exit(f"Fill mode needs at most {frame.normal_slots} decks "
                     "(almost no slot is left to fill otherwise).")
        print(f"{n} decks loaded. Fill mode: the other {total_slots - n} slots get duplicates.")
        max_copies = a.max_copies or math.ceil(frame.normal_slots / n) + 2
        if n * max_copies < frame.normal_slots:
            sys.exit("--max-copies is too low to fill the frame.")
        kw.update(max_copies=max_copies, dup_penalty=a.dup_penalty)
    else:
        print(f"{n} decks loaded, {total_slots - n} slots will stay empty.")
    if with_color:
        print(f"{with_color} decks have a color: tones will be balanced.")
    elif a.color_weight > 0:
        print("(No `color` fields in the YAML: tones are not balanced.)")

    ks = frame.joker_counts(a.min_jokers, a.max_jokers)
    if not frame.special_row and (a.min_jokers is not None or a.max_jokers is not None):
        print("(--min-jokers / --max-jokers ignored: this frame has no joker row.)")
    if not ks:
        sys.exit(f"No joker count fits: with {frame.cols} columns the count must have the same "
                 "parity as the number of columns and lie between --min-jokers and --max-jokers.")
    current = {}
    if a.current:
        current, current_k = load_current(a.current, decks, frame)
        if current_k and not a.change_jokers:
            ks = [current_k]
        hung = {name for name, _ in current.values()}
        new = [name for name in decks if name not in hung]
        pinned = sum(1 for _, p in current.values() if p)
        print(f"Current frame: {len(current)} cards hung"
              f"{f', {pinned} pinned' if pinned else ''}"
              f"{f' ({current_k} jokers)' if current_k else ''}.")
        print(f"New decks (no card hung yet): {', '.join(new) if new else 'none'}")
    kw.update(current=current or None, move_cost=a.move_cost)

    claimed = {}
    for name, deck in decks.items():
        card = deck["required"]
        if card and card not in (JOKER, BACK):
            if card in claimed:
                print(f"WARNING: {name} and {claimed[card]} both require {card}; "
                      "only one can get it.")
            claimed[card] = name

    proposals = generate_proposals(decks, frame, a.fill, ks, kw,
                                   max(1, a.proposals), a.seed, verbose=not a.quiet)
    proposals.sort(key=lambda p: p[0], reverse=True)
    if len(proposals) > 1:
        print("\nProposals (best score first):")
        for i, (objective, k, _, _, _, info) in enumerate(proposals, 1):
            print(f"  {i}. score {objective:.0f}{f', {k} jokers' if frame.special_row else ''}{info}")
        print("\nDetails of proposal 1:")
    _, k, slots, result, dups, _ = proposals[0]
    print_report(frame, k, slots, result, dups, decks, current or None)
    images = a.images
    if images and a.style == "plain":
        print("(--images ignored: photos are only shown with --style cards.)")
        images = None
    write_html(a.html, frame, proposals, decks, current or None, a.title, a.style, images)
    if a.save:
        base, ext = os.path.splitext(a.save)
        for i, (_, kk, _, res, _, _) in enumerate(proposals, 1):
            path = a.save if len(proposals) == 1 else f"{base}_{i}{ext or '.md'}"
            save_frame(path, frame, kk, res, a.orientation)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        sys.exit(130)
