import math
import os
import random
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

import card_frame as cf

ROOT = Path(__file__).resolve().parent.parent
FRAME = cf.FRENCH
ALL_CARDS = FRAME.cards()


def make_decks(n, seed=0, colors=("red", "blue", "green")):
    rng = random.Random(seed)
    decks = {}
    for i in range(n):
        picks = rng.sample(ALL_CARDS + [cf.JOKER, cf.BACK], 9)
        decks[f"Deck{i:02d}"] = {
            "favorites": set(picks[:5]),
            "second": set(picks[5:]),
            "required": None,
            "missing": set(),
            "avoid": set(),
            "tags": [rng.choice(colors)] if colors else [],
        }
    return decks


def solve(decks, fill=False, k=5, spread=20, color=4, iterations=40000, **extra):
    K = cf.build_repulsion(decks, spread, color)
    kw = dict(K=K, iterations=iterations, seed=0, verbose=False, **extra)
    if fill:
        kw.update(max_copies=math.ceil(52 / len(decks)) + 2, dup_penalty=5)
        return cf.solve_fill(decks, FRAME, k, **kw)
    return cf.solve_unique(decks, FRAME, k, **kw)


SPANISH = """
ranks: [1, 2, 3, 4, 5, 6, 7, 10, 11, 12]
suits: [oros, copas, espadas, bastos]
groups:
  FACES: [10, 11, 12]
  ACES: [1]
aliases:
  ranks: {sota: 10, caballo: 11, rey: 12}
"""


def spanish_frame(tmp_path, text=SPANISH):
    path = tmp_path / "spanish.yaml"
    path.write_text(text, encoding="utf-8")
    return cf.load_frame(path)


PLAIN = """
ranks: [A, 2, 3, 4, 5, 6, 7, 8, 9, 10, J, Q, K]
suits: [hearts, clubs, diamonds, spades]
groups: {FACES: [J, Q, K]}
special_row: false
"""


def plain_frame(tmp_path):
    return spanish_frame(tmp_path, PLAIN)


def slot_types(slots):
    return {(r, c): t for r, c, t in slots}


# --------------------------------------------------------------------------- parsing

@pytest.mark.parametrize("raw, expected", [
    ("A♠", "A♠"), ("as", "A♠"), ("10h", "10♥"), ("1D", "A♦"), ("k♣", "K♣"),
    ("joker", "JOKER"), ("back", "BACK"),
])
def test_parse_card(raw, expected):
    assert FRAME.parse_card(raw) == expected


def test_parse_card_rejects_garbage():
    with pytest.raises(ValueError):
        FRAME.parse_card("Z♠")


def test_groups_never_include_joker_or_back():
    cards = FRAME.expand_cards(["ANY", "faces", "ACES"])
    assert len(cards) == 52
    assert cf.JOKER not in cards and cf.BACK not in cards
    assert FRAME.expand_cards(["FACES"]) == {r + s for r in "JQK" for s in FRAME.suits}
    assert FRAME.expand_cards(["ACES"]) == {"A" + s for s in FRAME.suits}


def test_slots_are_symmetric():
    for k in (1, 3, 5, 9, 13):
        row5 = [t for r, _, t in FRAME.build_slots(k) if r == FRAME.rows - 1]
        assert row5.count(cf.JOKER) == k
        assert row5 == row5[::-1]


def test_unknown_yaml_keys_are_reported_with_a_suggestion(tmp_path, capsys):
    f = tmp_path / "d.yaml"
    f.write_text("Japan:\n  favourites: [A♠]\n  colour: red\n  zzz: 1\n", encoding="utf-8")
    cf.load_decks(f, FRAME)
    out = capsys.readouterr().out
    assert "unknown key 'favourites' ignored (did you mean `favorites`?)" in out
    assert "unknown key 'colour' ignored (did you mean `color`?)" in out
    assert "unknown key 'zzz' ignored." in out


# --------------------------------------------------------------------------- custom frames

def test_custom_frame_geometry_and_card_names(tmp_path):
    frame = spanish_frame(tmp_path)
    assert (frame.cols, frame.rows, frame.normal_slots) == (10, 5, 40)
    assert frame.parse_card("7 oros") == "7oros"
    assert frame.parse_card("REY de".replace(" de", "") + "copas") == "12copas"   # alias + any case
    assert frame.parse_card("sota espadas") == "10espadas"
    assert frame.expand_cards(["FACES"]) == {r + s for r in ("10", "11", "12") for s in frame.suits}
    assert len(frame.expand_cards(["ANY"])) == 40
    with pytest.raises(ValueError):
        frame.parse_card("8oros")                    # no 8 in this deck


@pytest.mark.parametrize("text, message", [
    ("ranks: [A, A]\nsuits: [x]", "duplicate"),
    ("ranks: [A]\nsuits: ['a b']", "spaces"),
    ("ranks: [JOKER]\nsuits: [x]", "reserved"),
    ("ranks: [A]\nsuits: []", "at least one"),
    ("ranks: [A]\nsuits: [x]\naliases: {ranks: {one: Z}}", "unknown rank"),
    ("ranks: [A, K]\nsuits: [x]\ngroups: {FACES: [Q]}", "unknown ranks"),
    ("ranks: [1, 11]\nsuits: [1, 11]", "ambiguous"),
])
def test_invalid_frames_are_rejected(tmp_path, text, message):
    path = tmp_path / "f.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(SystemExit) as err:
        cf.load_frame(path)
    assert message in str(err.value)


def test_joker_counts_follow_the_parity_of_the_columns(tmp_path):
    assert cf.FRENCH.joker_counts() == [3, 5, 7, 9]
    assert cf.FRENCH.joker_counts(1, 13) == [1, 3, 5, 7, 9, 11, 13]
    frame = spanish_frame(tmp_path)
    assert frame.joker_counts() == [2, 4, 6, 8]
    assert frame.joker_counts(0, 10) == [0, 2, 4, 6, 8, 10]
    assert frame.joker_counts(5, 5) == []


@pytest.mark.parametrize("k", [2, 4, 8])
def test_even_frames_have_symmetric_rows(tmp_path, k):
    frame = spanish_frame(tmp_path)
    last = [t for r, _, t in frame.build_slots(k) if r == frame.rows - 1]
    assert len(last) == 10 and last.count(cf.JOKER) == k and last == last[::-1]


@pytest.mark.parametrize("fill", [False, True])
def test_solvers_work_on_a_custom_frame(tmp_path, fill):
    frame = spanish_frame(tmp_path)
    rng = random.Random(3)
    decks = {}
    for i in range(9):
        picks = rng.sample(frame.cards() + [cf.JOKER, cf.BACK], 8)
        decks[f"D{i}"] = {"favorites": set(picks[:5]), "second": set(picks[5:]), "required": None,
                          "missing": set(), "avoid": set(), "tags": []}
    K = cf.build_repulsion(decks, 20, 4)
    kw = dict(K=K, iterations=20000, seed=0, verbose=False)
    if fill:
        out = cf.solve_fill(decks, frame, 4, max_copies=math.ceil(40 / 9) + 2, dup_penalty=5, **kw)
    else:
        out = cf.solve_unique(decks, frame, 4, **kw)
    _, slots, result, _, _ = out
    assert set(result.values()) == set(decks)
    assert len(result) == (frame.slot_count if fill else 9)
    assert {(r, c) for r, c, _ in slots} == {(r, c) for r in range(5) for c in range(10)}


def test_saved_tables_roundtrip_on_a_custom_frame(tmp_path):
    frame = spanish_frame(tmp_path)
    decks = {"Spain": {"favorites": set(), "second": set(), "required": None, "missing": set(),
                       "avoid": set(), "tags": []}}
    result = {(0, 0): "Spain", (3, 9): "Spain", (4, 4): "Spain"}
    for orientation in ("vertical", "horizontal"):
        path = tmp_path / f"{orientation}.md"
        cf.save_frame(path, frame, 4, result, orientation)
        current, k = cf.load_current(path, decks, frame)
        assert k == 4 and {pos: n for pos, (n, _) in current.items()} == result


def saved(tmp_path, frame, name="t.md"):
    path = tmp_path / name
    cf.save_frame(path, frame, 4 if frame.cols == 10 else 5, {}, "vertical")
    return path


def test_saved_table_records_which_frame_it_belongs_to(tmp_path):
    path = saved(tmp_path, cf.FRENCH)
    text = path.read_text(encoding="utf-8")
    assert f"frame-id: {cf.FRENCH.fingerprint()}" in text
    assert "frame: 13 columns x 5 rows; ranks A 2 3" in text
    cf.load_current(path, {}, cf.FRENCH)          # same frame: fine


def test_a_table_is_rejected_with_a_different_frame(tmp_path, capsys):
    path = saved(tmp_path, cf.FRENCH)
    for other in (spanish_frame(tmp_path), plain_frame(tmp_path)):
        with pytest.raises(SystemExit) as err:
            cf.load_current(path, {}, other)
        message = str(err.value)
        assert "different frame" in message and "13 columns x 5 rows" in message
        assert other.describe() in message and "--frame" in message


def test_the_frame_id_ignores_label_order_but_not_the_labels(tmp_path):
    frame = spanish_frame(tmp_path)
    reordered = spanish_frame(tmp_path, SPANISH.replace("[oros, copas, espadas, bastos]",
                                                        "[bastos, espadas, copas, oros]"))
    assert reordered.fingerprint() == frame.fingerprint()
    cf.load_current(saved(tmp_path, frame), {}, reordered)
    renamed = spanish_frame(tmp_path, SPANISH.replace("bastos", "garrotes"))
    assert renamed.fingerprint() != frame.fingerprint()
    assert plain_frame(tmp_path).fingerprint() != cf.FRENCH.fingerprint()   # no special row


def test_tables_without_a_frame_id_are_not_checked(tmp_path):
    path = saved(tmp_path, cf.FRENCH)
    text = "\n".join(ln for ln in path.read_text(encoding="utf-8").splitlines()
                     if not ln.startswith(("frame:", "frame-id:")))
    path.write_text(text + "\n", encoding="utf-8")
    cf.load_current(path, {}, cf.FRENCH)          # tables saved by older versions keep working


def test_jokers_line_is_validated_against_the_frame(tmp_path):
    frame = spanish_frame(tmp_path)
    path = tmp_path / "odd.md"
    cf.save_frame(path, frame, 4, {}, "vertical")
    path.write_text(path.read_text(encoding="utf-8").replace("jokers: 4", "jokers: 5"), encoding="utf-8")
    with pytest.raises(SystemExit):
        cf.load_current(path, {}, frame)


# --------------------------------------------------------------------------- frames without a joker row

def test_frame_without_special_row(tmp_path):
    frame = plain_frame(tmp_path)
    assert (frame.cols, frame.rows, frame.slot_count) == (13, 4, 52)
    assert frame.joker_counts() == [0] and frame.joker_counts(3, 9) == [0]
    slots = frame.build_slots(0)
    assert len(slots) == 52 and not {cf.JOKER, cf.BACK} & {t for _, _, t in slots}
    with pytest.raises(ValueError):
        frame.parse_card("JOKER")
    assert frame.row_of("Row 4") is None


def test_special_row_must_be_a_boolean(tmp_path):
    path = tmp_path / "f.yaml"
    path.write_text("ranks: [A]\nsuits: [x]\nspecial_row: maybe\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        cf.load_frame(path)


@pytest.mark.parametrize("fill", [False, True])
def test_solvers_on_a_frame_without_special_row(tmp_path, fill):
    frame = plain_frame(tmp_path)
    decks = {f"D{i}": {"favorites": {"A" + frame.suits[i % 4], "K" + frame.suits[i % 4]},
                       "second": set(), "required": None, "missing": set(), "avoid": set(),
                       "tags": ["red"] if i % 2 else ["blue"]} for i in range(10)}
    K = cf.build_repulsion(decks, 20, 4)
    kw = dict(K=K, iterations=20000, seed=0, verbose=False)
    if fill:
        out = cf.solve_fill(decks, frame, 0, max_copies=math.ceil(52 / 10) + 2, dup_penalty=5, **kw)
    else:
        out = cf.solve_unique(decks, frame, 0, **kw)
    _, slots, result, dups, _ = out
    assert set(result.values()) == set(decks)
    assert len(result) == (52 if fill else 10)
    if fill:
        assert cf.same_deck_neighbors(result) <= 2


@pytest.mark.parametrize("orientation", ["vertical", "horizontal"])
def test_saved_table_without_special_row(tmp_path, orientation):
    frame = plain_frame(tmp_path)
    decks = {"Peru": {"favorites": set(), "second": set(), "required": None, "missing": set(),
                      "avoid": set(), "tags": []}}
    result = {(0, 0): "Peru", (3, 12): "Peru"}
    path = tmp_path / "t.md"
    cf.save_frame(path, frame, 0, result, orientation)
    text = path.read_text(encoding="utf-8")
    assert "jokers:" not in text and "Row" not in text and "(type)" not in text
    current, k = cf.load_current(path, decks, frame)
    assert k is None and {pos: n for pos, (n, _) in current.items()} == result


def test_jokers_and_backs_in_the_decks_file_are_ignored_with_a_warning(tmp_path, capsys):
    frame = plain_frame(tmp_path)
    f = tmp_path / "d.yaml"
    f.write_text("Peru:\n  favorites: [JOKER, Aspades]\n  required: BACK\n  missing: [BACK]\n",
                 encoding="utf-8")
    decks = cf.load_decks(f, frame)
    assert decks["Peru"]["favorites"] == {"Aspades"} and decks["Peru"]["required"] is None
    out = capsys.readouterr().out
    assert out.count("no joker row") == 1 and "Peru" in out   # one warning per run


# --------------------------------------------------------------------------- missing and avoid

def load_one(tmp_path, text):
    f = tmp_path / "d.yaml"
    f.write_text(text, encoding="utf-8")
    return cf.load_decks(f, FRAME)


def test_no_joker_is_shorthand_for_missing_joker(tmp_path):
    decks = load_one(tmp_path, "Japan:\n  no_joker: true\nPeru:\n  missing: [JOKER, 7♣]\n")
    assert cf.JOKER in decks["Japan"]["missing"]
    assert decks["Peru"]["missing"] == {cf.JOKER, "7♣"}


def test_missing_and_avoid_precedence(tmp_path):
    decks = load_one(tmp_path, "Japan:\n  favorites: [FACES, ANY]\n  avoid: [K♠]\n  missing: [Q♥]\n"
                               "  required: A♠\n")
    japan = decks["Japan"]
    assert cf.card_score(japan, "Q♥") == cf.P_IMPOSSIBLE   # missing beats everything
    assert cf.card_score(japan, "A♠") == cf.P_REQUIRED
    assert cf.card_score(japan, "K♠") == cf.P_AVOID        # "faces except K♠"
    assert cf.card_score(japan, "J♠") == cf.P_FAVORITE


def test_required_card_that_is_missing_is_reported(tmp_path, capsys):
    load_one(tmp_path, "Japan:\n  required: A♠\n  missing: [A♠]\n")
    assert "required card A♠" in capsys.readouterr().out


@pytest.mark.parametrize("fill", [False, True])
def test_missing_cards_are_never_placed(fill):
    decks = make_decks(9, colors=())
    decks["Deck02"]["missing"] = {c for c in ALL_CARDS if c.endswith("♠")}
    _, slots, result, _, _ = solve(decks, fill=fill)
    types = slot_types(slots)
    assert not any(n == "Deck02" and types[p].endswith("♠") for p, n in result.items())


def test_avoided_cards_are_a_last_resort():
    decks = make_decks(6, colors=())
    decks["Deck01"].update(favorites=set(), second=set(), avoid=set(ALL_CARDS))
    _, slots, result, _, _ = solve(decks)
    slot = next(p for p, n in result.items() if n == "Deck01")
    assert slot_types(slots)[slot] in (cf.JOKER, cf.BACK)   # neutral beats avoid


# --------------------------------------------------------------------------- default mode

def test_unique_mode_gives_each_deck_one_slot_and_honors_favorites():
    decks = make_decks(8, colors=())
    _, slots, result, dups, _ = solve(decks)
    assert sorted(result.values()) == sorted(decks)
    assert not dups
    types = slot_types(slots)
    for pos, name in result.items():
        assert cf.card_score(decks[name], types[pos]) >= cf.P_FAVORITE


def test_required_card_wins_over_favorites():
    decks = make_decks(6, colors=())
    decks["Deck00"]["required"] = "7♦"
    for name in list(decks)[1:]:
        decks[name]["favorites"].add("7♦")
    _, slots, result, _, _ = solve(decks)
    assert result[next(p for p, t in slot_types(slots).items() if t == "7♦")] == "Deck00"


def test_no_joker_deck_never_gets_a_joker():
    decks = make_decks(7, colors=())
    decks["Deck03"]["missing"].add(cf.JOKER)
    decks["Deck03"]["favorites"].add(cf.JOKER)
    _, slots, result, _, _ = solve(decks, fill=True)
    types = slot_types(slots)
    assert all(not (n == "Deck03" and types[p] == cf.JOKER) for p, n in result.items())


# --------------------------------------------------------------------------- fill mode

def test_fill_mode_fills_every_slot_and_all_decks_appear():
    decks = make_decks(12)
    _, slots, result, dups, _ = solve(decks, fill=True)
    assert len(result) == FRAME.slot_count
    assert set(result.values()) == set(decks)
    assert dups


def test_fill_mode_one_joker_and_one_back_per_deck():
    decks = make_decks(15)
    _, slots, result, _, _ = solve(decks, fill=True)
    types = slot_types(slots)
    for name in decks:
        kinds = [types[p] for p, n in result.items() if n == name]
        assert kinds.count(cf.JOKER) <= 1
        assert kinds.count(cf.BACK) <= 1


def test_fill_mode_spreads_duplicates_evenly():
    decks = make_decks(13)
    _, _, result, _, _ = solve(decks, fill=True)
    counts = [list(result.values()).count(n) for n in decks]
    assert max(counts) - min(counts) <= 2


def test_spreading_reduces_neighbors_of_the_same_deck():
    decks = make_decks(14, colors=())
    _, _, spread_on, _, _ = solve(decks, fill=True, spread=20)
    _, _, spread_off, _, _ = solve(decks, fill=True, spread=0)
    assert cf.same_deck_neighbors(spread_on) < cf.same_deck_neighbors(spread_off)
    assert cf.same_deck_neighbors(spread_on) <= 1


def test_color_weight_reduces_same_color_neighbors():
    decks = make_decks(12, colors=("red", "blue", "green", "gold"))
    _, _, with_color, _, _ = solve(decks, fill=True, color=10)
    _, _, without, _, _ = solve(decks, fill=True, color=0)
    assert cf.same_color_neighbors(with_color, decks) < cf.same_color_neighbors(without, decks)


def test_optimizer_tracks_its_cost_incrementally():
    """The O(1) swap deltas must agree with a from-scratch recomputation."""
    decks = make_decks(10)
    K = cf.build_repulsion(decks, 20, 4)
    _, slots, result, _, _ = solve(decks, fill=True)
    names = list(decks)
    owner = [names.index(result[(r, c)]) for r, c, _ in slots]
    P = np.zeros((len(names) + 1, len(slots)))
    best_owner, tracked = cf.optimize_positions(owner, P, slots, K, 20000, 1, False)
    pos = [(r, c) for r, c, _ in slots]
    total = sum(K[best_owner[x], best_owner[y]]
                / ((pos[x][0] - pos[y][0]) ** 2 + (pos[x][1] - pos[y][1]) ** 2)
                for x in range(len(pos)) for y in range(x + 1, len(pos)))
    assert tracked == pytest.approx(total, rel=1e-9)


def test_optimizer_output_is_a_local_optimum():
    decks = make_decks(11)
    K = cf.build_repulsion(decks, 20, 4)
    _, slots, result, _, _ = solve(decks, fill=True)
    names = list(decks)
    owner = [names.index(result[(r, c)]) for r, c, _ in slots]
    P = np.zeros((len(names) + 1, len(slots)))
    once, cost = cf.optimize_positions(owner, P, slots, K, 5000, 3, False)
    twice, cost_again = cf.optimize_positions(once, P, slots, K, 0, 3, False)
    assert twice == once and cost_again == pytest.approx(cost)


def test_same_seed_gives_the_same_result():
    decks = make_decks(10)
    a = solve(decks, fill=True)[2]
    b = solve(decks, fill=True)[2]
    assert a == b


# --------------------------------------------------------------------------- explanations

def explain(decks, result, slots):
    return cf.explain_misses(slots, result, set(), decks)


def test_explains_who_took_a_better_card():
    decks = make_decks(4, colors=())
    decks["Deck00"]["required"] = "9♠"
    decks["Deck01"].update(favorites={"9♠"}, second=set())
    _, slots, result, _, _ = solve(decks)
    lines = [ln for ln in explain(decks, result, slots) if ln.startswith("Deck01")]
    assert len(lines) == 1
    assert "9♠ (favorite): held by Deck00 (required)" in lines[0]


def test_nothing_to_explain_when_everyone_got_a_favorite():
    decks = make_decks(8, colors=())
    _, slots, result, _, _ = solve(decks)
    assert explain(decks, result, slots) == []


def test_explains_contested_jokers():
    decks = make_decks(6, colors=())
    for d in decks.values():
        d.update(favorites={cf.JOKER}, second=set())
    _, slots, result, _, _ = solve(decks, k=3)
    lines = explain(decks, result, slots)
    assert len(lines) == 3 and all("all joker slots go to" in ln for ln in lines)


def test_explains_a_card_left_free():
    decks = make_decks(1, colors=())
    decks["Deck00"].update(favorites={"6♠"}, second=set())
    slots = FRAME.build_slots(5)
    pos = next(p for p, t in slot_types(slots).items() if t == "5♠")
    lines = explain(decks, {pos: "Deck00"}, slots)
    assert lines and "6♠ (favorite): slot left free" in lines[0]


# --------------------------------------------------------------------------- saved frame

@pytest.mark.parametrize("orientation", ["vertical", "horizontal"])
def test_save_and_load_roundtrip(tmp_path, orientation):
    decks = make_decks(9)
    _, slots, result, _, _ = solve(decks, fill=True)
    path = tmp_path / "frame.md"
    cf.save_frame(path, FRAME, 5, result, orientation)
    current, k = cf.load_current(path, decks, FRAME)
    assert k == 5
    assert {pos: name for pos, (name, _) in current.items()} == result


def test_table_reader_uses_labels_not_positions(tmp_path):
    decks = make_decks(9)
    _, _, result, _, _ = solve(decks, fill=True)
    path = tmp_path / "frame.md"
    cf.save_frame(path, FRAME, 5, result, "vertical")
    lines = path.read_text(encoding="utf-8").splitlines()
    header = next(i for i, ln in enumerate(lines) if ln.startswith("| Card"))
    table = [[c.strip() for c in ln.strip("|").split("|")] for ln in lines[header:] if not ln.startswith("|--")]
    shuffled = [[row[0]] + row[1:5][::-1] + row[5:] for row in table]   # reverse the suit columns
    shuffled[1:] = shuffled[1:][::-1]                                      # and the rank rows
    path.write_text("jokers: 5\n\n" + "\n".join("| " + " | ".join(r) + " |" for r in shuffled),
                    encoding="utf-8")
    current, _ = cf.load_current(path, decks, FRAME)
    assert {pos: name for pos, (name, _) in current.items()} == result


def test_reader_rejects_bad_tables(tmp_path):
    decks = make_decks(3)
    path = tmp_path / "bad.md"
    path.write_text("| Card | ♥ | ♣ |\n|---|---|---|\n| A | x | y |\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        cf.load_current(path, decks, FRAME)


def test_pin_and_empty_markers(tmp_path):
    decks = make_decks(3)
    name = next(iter(decks))
    path = tmp_path / "frame.md"
    cf.save_frame(path, FRAME, 5, {(0, 0): name, (1, 1): name}, "vertical")
    text = path.read_text(encoding="utf-8").replace(name, name + "!", 1)
    path.write_text(text, encoding="utf-8")
    current, _ = cf.load_current(path, decks, FRAME)
    assert current[(0, 0)] == (name, True)
    assert current[(1, 1)] == (name, False)
    assert (2, 2) not in current


# --------------------------------------------------------------------------- keeping the current frame

def test_adding_a_deck_only_changes_the_new_slot():
    decks = make_decks(8, colors=())
    _, slots, result, _, _ = solve(decks)
    current = {pos: (name, False) for pos, name in result.items()}
    decks["Newcomer"] = make_decks(1, seed=99, colors=())["Deck00"]
    _, _, new_result, _, _ = solve(decks, current=current, move_cost=6)
    removed, hung = cf.count_changes(new_result, current)
    assert removed == 0 and hung == 1


def test_move_cost_zero_ignores_the_current_frame_but_high_cost_keeps_it():
    decks = make_decks(10, colors=())
    _, _, result, _, _ = solve(decks, fill=True)
    current = {pos: (name, False) for pos, name in result.items()}
    decks["Newcomer"] = make_decks(1, seed=7, colors=())["Deck00"]
    free = solve(decks, fill=True, current=current, move_cost=0)[2]
    sticky = solve(decks, fill=True, current=current, move_cost=15)[2]
    assert cf.count_changes(sticky, current)[0] < cf.count_changes(free, current)[0]


def test_pinned_slot_is_never_taken():
    decks = make_decks(5, colors=())
    for d in decks.values():
        d["favorites"].add("9♠")
    target = next((r, c) for r, c, t in FRAME.build_slots(5) if t == "9♠")
    current = {target: ("Deck00", True)}
    _, _, result, _, _ = solve(decks, current=current)
    assert result[target] == "Deck00"


@pytest.mark.parametrize("fill", [False, True])
@pytest.mark.parametrize("seed", range(4))
def test_rerunning_with_unchanged_lists_changes_nothing(fill, seed):
    decks = make_decks(18 if fill else 14, seed=seed)
    first = solve(decks, fill=fill, iterations=60000)[2]
    current = {pos: (name, False) for pos, name in first.items()}
    again = solve(decks, fill=fill, iterations=60000, current=current, move_cost=12)[2]
    assert cf.count_changes(again, current) == (0, 0)


def test_adding_decks_keeps_most_of_the_frame():
    decks = make_decks(15, seed=1)
    first = solve(decks, fill=True)[2]
    current = {pos: (name, False) for pos, name in first.items()}
    decks.update({f"New{i}": d for i, d in make_decks(3, seed=51).items()})
    kept = solve(decks, fill=True, current=current, move_cost=6)[2]
    fresh = solve(decks, fill=True)[2]
    assert cf.count_changes(kept, current)[0] * 2 < cf.count_changes(fresh, current)[0]


def test_current_frame_that_no_longer_fits_is_ignored():
    decks = make_decks(6, colors=())
    slots = FRAME.build_slots(5)
    types = slot_types(slots)
    pos = next(p for p, t in types.items() if t == "5♠")
    decks["Deck00"]["missing"].add("5♠")
    assert cf.owner_from_current(decks, slots, {pos: ("Deck00", False)}, fill=False) is None
    assert cf.owner_from_current(decks, slots, {}, fill=False) is None


# --------------------------------------------------------------------------- friendly errors

def run_cli(tmp_path, decks=None, *args, frame=None):
    """Run the script on a decks file written from `decks` (None: leave it missing)."""
    path = tmp_path / "d.yaml"
    cmd = [sys.executable, str(ROOT / "card_frame.py"), str(path), "--quiet", "--iterations", "2000",
           "--html", str(tmp_path / "o.html")]
    if decks is not None:
        path.write_text(decks, encoding="utf-8")
    if frame is not None:
        (tmp_path / "f.yaml").write_text(frame, encoding="utf-8")
        cmd += ["--frame", str(tmp_path / "f.yaml")]
    return subprocess.run(cmd + list(args), capture_output=True, encoding="utf-8", errors="replace")


def assert_clean_failure(run, *phrases):
    assert run.returncode != 0, run.stdout
    assert "Traceback" not in run.stderr, run.stderr
    for phrase in phrases:
        assert phrase in run.stderr, run.stderr


@pytest.mark.parametrize("decks, phrases", [
    (None, ["decks file", "does not exist"]),
    ("", ["no decks found"]),
    ("Japan:\n  favorites: [A♠, K♥\n", ["line"]),
    ("Japan:\n  favorites: [A♠]\nJapan:\n  favorites: [K♥]\n", ["appears twice", "line 3"]),
    ("- Japan\n- Norway\n", ["expected one entry per deck", "a list"]),
    ("Japan: [A♠, K♥]\n", ["deck 'Japan'", "Did you forget `favorites:`?"]),
    ("Japan: red\n", ["deck 'Japan'", "holds text"]),
    ("No:\n  favorites: [A♠]\n", ["put the name in quotes"]),
    ("Japan:\n  favorites: {a: 1}\n", ["deck 'Japan', `favorites:` should be a list"]),
    ("Japan:\n  required: [A♠, K♥]\n", ["`required:` takes a single card"]),
    ("Japan:\n  no_joker: maybe\n", ["`no_joker:` must be true or false"]),
])
def test_deck_file_problems_give_one_clear_message(tmp_path, decks, phrases):
    assert_clean_failure(run_cli(tmp_path, decks), *phrases)


@pytest.mark.parametrize("frame, phrases", [
    ("ranks: A\nsuits: [x]\n", ["`ranks:` must be a list"]),
    ("ranks: [A]\n", ["`suits:` must be a list"]),
    ("ranks: [A]\nsuits: [x]\ngroups: {FACES: J}\n", ["`groups:` must map"]),
    ("ranks: [A]\nsuits: [x]\naliases: {cards: {}}\n", ["`aliases:` only accepts"]),
    ("ranks: [A]\nsuits: [x]\nspecial_row: maybe\n", ["`special_row:` must be true or false"]),
    ("- A\n- B\n", ["expected `ranks:` and `suits:`"]),
    ("ranks: [A, A]\nsuits: [x]\n", ["duplicate rank"]),
])
def test_frame_file_problems_give_one_clear_message(tmp_path, frame, phrases):
    assert_clean_failure(run_cli(tmp_path, "Japan:\n  favorites: [Ax]\n", frame=frame), *phrases)


@pytest.mark.parametrize("args, phrase", [
    (["-n", "0"], "argument -n/--proposals: must be at least 1, not 0"),
    (["-n", "two"], "'two' is not a whole number"),
    (["--iterations", "-5"], "argument --iterations: must be at least 0, not -5"),
    (["--min-jokers", "1.5"], "'1.5' is not a whole number"),
    (["--spread", "-1"], "argument --spread: must be at least 0, not -1"),
    (["--move-cost", "lots"], "'lots' is not a number"),
    (["--max-copies", "0"], "argument --max-copies: must be at least 1, not 0"),
])
def test_bad_numbers_are_rejected_by_the_command_line(tmp_path, args, phrase):
    run = run_cli(tmp_path, "Japan:\n  favorites: [A♠]\n", *args)
    assert run.returncode == 2 and "Traceback" not in run.stderr and phrase in run.stderr


def test_unwritable_output_paths_fail_before_the_work_starts(tmp_path):
    decks = "Japan:\n  favorites: [A♠]\n"
    assert_clean_failure(run_cli(tmp_path, decks, "--html", str(tmp_path / "nope" / "o.html")),
                         "--html: the folder", "does not exist")
    assert_clean_failure(run_cli(tmp_path, decks, "--save", str(tmp_path / "nope" / "f.md")),
                         "--save: the folder", "does not exist")
    assert_clean_failure(run_cli(tmp_path, decks, "--html", str(tmp_path)), "--html:", "is a folder")


def test_the_html_output_can_be_discarded(tmp_path):
    """--html /dev/null (nul on Windows) is a legitimate way to keep only --save; it must not be rejected."""
    saved = tmp_path / "f.md"
    run = run_cli(tmp_path, "Japan:\n  favorites: [A♠]\n", "--html", os.devnull, "--save", str(saved))
    assert run.returncode == 0, run.stderr
    assert saved.exists() and not os.path.exists(tmp_path / "o.html")


# --------------------------------------------------------------------------- --init template

def run_init(tmp_path, *args, name="decks.yaml"):
    cmd = [sys.executable, str(ROOT / "card_frame.py"), str(tmp_path / name), "--init", *args]
    return subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")


def all_frames(tmp_path):
    return {"french": cf.FRENCH, "spanish": spanish_frame(tmp_path), "plain": plain_frame(tmp_path),
            "tarot": cf.load_frame(ROOT / "examples" / "frames" / "tarot-minor.yaml")}


def test_the_examples_in_the_template_are_valid_in_every_frame(tmp_path, capsys):
    for label, frame in all_frames(tmp_path).items():
        path = tmp_path / f"{label}.yaml"
        path.write_text(cf.example_decks(frame), encoding="utf-8")
        decks = cf.load_decks(path, frame)
        assert set(decks) == {"Japan", "Norway"}, label
        assert decks["Japan"]["required"] and decks["Japan"]["tags"] == ["red", "gold"], label
        assert capsys.readouterr().out == "", label          # no warnings: what you copy just works


def test_the_template_uses_the_vocabulary_of_the_frame(tmp_path):
    frames = all_frames(tmp_path)
    spanish = cf.template_text(frames["spanish"], "d.yaml", "f.yaml", [])
    assert "1oros" in spanish and "JOKER" in spanish and "--frame f.yaml" in spanish
    plain = cf.template_text(frames["plain"], "d.yaml", None, [])
    assert "JOKER" not in plain and "BACK" not in plain and "no_joker" not in plain
    assert "COURT" in cf.template_text(frames["tarot"], "d.yaml", None, [])


def test_init_writes_a_blank_template_with_every_name(tmp_path):
    names = "Japan, Norway,  No , Côte d'Ivoire, A: B, Spain # 1, Korea\nPeru"
    run = run_init(tmp_path, "--names", names)
    assert run.returncode == 0, run.stderr
    text = (tmp_path / "decks.yaml").read_text(encoding="utf-8")
    assert "'No':" in text                                     # YAML would read a bare No as false
    decks = cf.load_decks(tmp_path / "decks.yaml", cf.FRENCH)
    assert list(decks) == ["Japan", "Norway", "No", "Côte d'Ivoire", "A: B", "Spain # 1", "Korea", "Peru"]
    assert all(not d["favorites"] and not d["second"] and d["required"] is None for d in decks.values())
    assert "Template written" in run.stdout and "python card_frame.py" in run.stdout
    assert text.count("favorites: []") == 8 and text.count("second_choices: []") == 8
    assert "required: []" not in text and "color: []" not in text   # only the two main fields per deck


def test_init_without_names_gives_two_placeholder_decks(tmp_path):
    assert run_init(tmp_path).returncode == 0
    assert list(cf.load_decks(tmp_path / "decks.yaml", cf.FRENCH)) == ["My first deck", "My second deck"]


def test_init_never_overwrites_without_force(tmp_path):
    target = tmp_path / "decks.yaml"
    target.write_text("Mine:\n  favorites: [A♠]\n", encoding="utf-8")
    run = run_init(tmp_path, "--names", "Japan")
    assert_clean_failure(run, "already exists", "--force")
    assert target.read_text(encoding="utf-8") == "Mine:\n  favorites: [A♠]\n"        # untouched
    assert run_init(tmp_path, "--names", "Japan", "--force").returncode == 0
    assert list(cf.load_decks(target, cf.FRENCH)) == ["Japan"]


def test_init_warns_about_repeated_names_and_checks_the_folder(tmp_path):
    run = run_init(tmp_path, "--names", "Japan, japan, Norway, Norway")
    assert run.returncode == 0 and "'japan' is the same deck as 'Japan'" in run.stdout
    assert list(cf.load_decks(tmp_path / "decks.yaml", cf.FRENCH)) == ["Japan", "Norway"]
    assert_clean_failure(run_init(tmp_path, name="nope/decks.yaml"), "the decks file: the folder", "does not exist")


def hung_table(tmp_path, result, frame=None, k=5, name="hung.md"):
    path = tmp_path / name
    cf.save_frame(path, frame or cf.FRENCH, k, result, "vertical")
    return path


def test_read_hung_keeps_names_as_written_and_the_pins(tmp_path):
    path = hung_table(tmp_path, {(0, 0): "Japan!", (1, 1): "japan", (2, 2): "Norway"})
    hung, k = cf.read_hung(path, cf.FRENCH)
    assert k == 5 and hung == {(0, 0): ("Japan", True), (1, 1): ("japan", False), (2, 2): ("Norway", False)}


def test_init_from_current_fills_favorites_from_the_hung_cards(tmp_path):
    # rows are hearts, clubs, diamonds, spades, then the last row (jokers in columns 4-8 with 5 jokers)
    table = hung_table(tmp_path, {(0, 0): "Japan", (1, 1): "Japan!", (4, 4): "Japan", (3, 12): "japan",
                                  (2, 2): "Norway", (4, 0): "Norway", (4, 12): "Norway"})
    run = run_init(tmp_path, "--from-current", str(table))
    assert run.returncode == 0, run.stderr
    decks = cf.load_decks(tmp_path / "decks.yaml", cf.FRENCH)
    assert list(decks) == ["Japan", "Norway"]                      # first spelling, alphabetical
    assert decks["Japan"]["favorites"] == {"A♥", "2♣", "JOKER", "K♠"}
    assert decks["Norway"]["favorites"] == {"3♦", "BACK"}
    assert decks["Japan"]["second"] == set()
    text = (tmp_path / "decks.yaml").read_text(encoding="utf-8")
    assert "favorites: [A♥, 2♣, K♠, JOKER]" in text               # in frame order: the four suit rows, then the last row
    assert "Japan:  # 4 cards hung" in text and "were filled from the cards hung in" in text
    assert "Norway:  # 3 cards hung" in text                       # two backs hung: listed once, counted twice
    assert "Read 7 cards of 2 decks" in run.stdout and "  Japan" in run.stdout


def test_init_from_current_can_fill_second_choices_instead(tmp_path):
    table = hung_table(tmp_path, {(0, 0): "Japan", (1, 1): "Japan"})
    assert run_init(tmp_path, "--from-current", str(table), "--as", "second_choices").returncode == 0
    deck = cf.load_decks(tmp_path / "decks.yaml", cf.FRENCH)["Japan"]
    assert deck["second"] == {"A♥", "2♣"} and deck["favorites"] == set()


def test_init_from_current_mixes_with_typed_names(tmp_path):
    table = hung_table(tmp_path, {(0, 0): "Japan", (2, 2): "Norway", (3, 3): "Zambia"})
    assert run_init(tmp_path, "--from-current", str(table), "--names", "PERU, JAPAN").returncode == 0
    decks = cf.load_decks(tmp_path / "decks.yaml", cf.FRENCH)
    assert list(decks) == ["PERU", "JAPAN", "Norway", "Zambia"]    # typed first (their spelling), then the rest
    assert decks["JAPAN"]["favorites"] == {"A♥"} and decks["PERU"]["favorites"] == set()


def test_init_from_current_flags_decks_with_a_single_card(tmp_path):
    table = hung_table(tmp_path, {(0, 0): "Japan", (0, 1): "Japan", (2, 2): "Viena"})
    run = run_init(tmp_path, "--from-current", str(table))
    assert "Decks with a single card (a misspelled name?): Viena" in run.stdout


def test_init_from_current_checks_the_frame_and_the_jokers_line(tmp_path):
    table = hung_table(tmp_path, {(4, 4): "Japan"})
    spanish = tmp_path / "s.yaml"
    spanish.write_text(SPANISH, encoding="utf-8")
    assert_clean_failure(run_init(tmp_path, "--from-current", str(table), "--frame", str(spanish)),
                         "different frame")
    text = "\n".join(ln for ln in table.read_text(encoding="utf-8").splitlines() if not ln.startswith("jokers:"))
    table.write_text(text, encoding="utf-8")
    assert_clean_failure(run_init(tmp_path, "--from-current", str(table)), "no `jokers:` line")
    assert_clean_failure(run_init(tmp_path, "--from-current", str(tmp_path / "nope.md")), "does not exist")


def test_a_template_from_the_frame_gives_every_deck_one_of_its_cards(tmp_path):
    """Round trip: hung frame -> template -> the script finds each deck a card from its own list."""
    table = hung_table(tmp_path, {(0, 0): "Japan", (1, 1): "Japan", (2, 2): "Norway", (3, 3): "Peru"})
    assert run_init(tmp_path, "--from-current", str(table)).returncode == 0
    decks = cf.load_decks(tmp_path / "decks.yaml", cf.FRENCH)
    _, slots, result, _, _ = solve(decks)
    types = slot_types(slots)
    for pos, name in result.items():
        assert types[pos] in decks[name]["favorites"]


def test_init_options_need_init(tmp_path):
    cmd = [sys.executable, str(ROOT / "card_frame.py"), str(tmp_path / "d.yaml")]
    for extra in (["--from-current", "x.md"], ["--as", "favorites"]):
        run = subprocess.run(cmd + extra, capture_output=True, encoding="utf-8", errors="replace")
        assert run.returncode == 2 and "only makes sense with --init" in run.stderr
    for extra in (["--names", "Japan"], ["--force"]):
        run = subprocess.run(cmd + extra, capture_output=True, encoding="utf-8", errors="replace")
        assert run.returncode == 2 and "only makes sense with --init" in run.stderr


def test_a_generated_template_works_with_the_script_once_filled_in(tmp_path):
    assert run_init(tmp_path, "--names", "Japan, Norway").returncode == 0
    path = tmp_path / "decks.yaml"
    text = path.read_text(encoding="utf-8").replace("favorites: []", "favorites: [A♠, FACES]", 1)
    path.write_text(text, encoding="utf-8")
    cmd = [sys.executable, str(ROOT / "card_frame.py"), str(path), "--quiet", "--iterations", "1000",
           "--html", str(tmp_path / "o.html")]
    assert subprocess.run(cmd, capture_output=True).returncode == 0


def test_missing_frame_and_current_files_are_reported(tmp_path):
    decks = "Japan:\n  favorites: [A♠]\n"
    assert_clean_failure(run_cli(tmp_path, decks, "--frame", str(tmp_path / "nope.yaml")),
                         "frame file", "does not exist")
    assert_clean_failure(run_cli(tmp_path, decks, "--current", str(tmp_path / "nope.md")),
                         "current-frame file", "does not exist")


@pytest.mark.parametrize("decks, frame, phrases", [
    ("Japan:\n  favorites: [X♠]\n", None,
     ["deck 'Japan', `favorites:` unrecognized card 'X♠'", "for example A♥", "ranks: A 2 3", "suits: ♥ ♣ ♦ ♠",
      "Also valid: ANY, FACES, ACES, JOKER, BACK"]),
    ("Japan:\n  second_choices: [A♠, FACE]\n", None, ["`second_choices:`", "Did you mean FACES?"]),
    ("Japan:\n  avoid: JOCKER\n", None, ["`avoid:`", "Did you mean JOKER?"]),
    ("Japan:\n  required: A of spades\n", None, ["`required:` unrecognized card 'A of spades'"]),
    ("Spain:\n  favorites: [7 oro]\n", SPANISH, ["unrecognized card '7 oro'", "Did you mean 7oros?"]),
    ("Peru:\n  favorites: [8oros]\n", SPANISH, ["for example 1oros", "Also valid: ANY, FACES, ACES, JOKER, BACK"]),
    ("Peru:\n  favorites: [Xhearts]\n", PLAIN, ["Also valid: ANY, FACES"]),
])
def test_an_unreadable_card_says_where_and_what_is_expected(tmp_path, decks, frame, phrases):
    run = run_cli(tmp_path, decks, frame=frame)
    assert_clean_failure(run, *phrases)
    if frame == PLAIN:
        assert "JOKER" not in run.stderr            # a frame without a joker row does not offer it


@pytest.mark.parametrize("text", [
    "Japan:\n  favorites:\n  second_choices:\n  required:\n  missing:\n  avoid:\n  no_joker:\n  color:\n",
    "Japan:\n  favorites: []\n  second_choices: []\n  required: []\n  missing: []\n  avoid: []\n  color: []\n",
    "Japan:\n  favorites: \"\"\n  required: \"\"\n  color: \"\"\n  no_joker: false\n",
    "Japan:\n",
])
def test_a_blank_value_means_not_set(tmp_path, text):
    """So a template can list every option and leave the ones you do not need empty."""
    f = tmp_path / "d.yaml"
    f.write_text(text, encoding="utf-8")
    deck = cf.load_decks(f, FRAME)["Japan"]
    assert deck["favorites"] == deck["second"] == deck["missing"] == deck["avoid"] == set()
    assert deck["required"] is None and deck["tags"] == []


def test_a_blank_special_row_means_the_default(tmp_path):
    path = tmp_path / "f.yaml"
    path.write_text("ranks: [A, K]\nsuits: [x, y]\nspecial_row:\n", encoding="utf-8")
    assert cf.load_frame(path).special_row is True


def test_filled_values_are_still_checked(tmp_path):
    for text in ("Japan:\n  required: [A♠]\n", "Japan:\n  no_joker: maybe\n"):
        (tmp_path / "d.yaml").write_text(text, encoding="utf-8")
        with pytest.raises(SystemExit):
            cf.load_decks(tmp_path / "d.yaml", FRAME)


def test_a_single_card_or_a_comma_separated_line_is_a_list(tmp_path):
    f = tmp_path / "d.yaml"
    f.write_text("A:\n  favorites: A♠\nB:\n  favorites: A♠, K♥\nC:\n  favorites: [A♠, K♥]\n", encoding="utf-8")
    decks = cf.load_decks(f, FRAME)
    assert decks["A"]["favorites"] == {"A♠"}
    assert decks["B"]["favorites"] == decks["C"]["favorites"] == {"A♠", "K♥"}


# --------------------------------------------------------------------------- command line

EXAMPLES = [
    ("decks.yaml", None),
    ("decks.yaml", "french-13x5"),
    ("decks.yaml", "french-no-jokers"),
    ("spanish_decks.yaml", "spanish-40"),
    ("tarot_decks.yaml", "tarot-minor"),
]


@pytest.mark.parametrize("fill", [False, True])
@pytest.mark.parametrize("decks, frame", EXAMPLES)
def test_bundled_examples_run(tmp_path, decks, frame, fill):
    cmd = [sys.executable, str(ROOT / "card_frame.py"), str(ROOT / "examples" / decks),
           "--quiet", "--iterations", "3000", "--html", str(tmp_path / "o.html")]
    if frame:
        cmd += ["--frame", str(ROOT / "examples" / "frames" / f"{frame}.yaml")]
    if fill:
        cmd.append("--fill")
    run = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    assert run.returncode == 0, run.stderr
    assert (tmp_path / "o.html").exists()
    assert "Empty slots: 0" in run.stdout or not fill


def test_command_line_refuses_a_current_table_from_another_frame(tmp_path):
    out = tmp_path / "french.md"
    base = [sys.executable, str(ROOT / "card_frame.py"), str(ROOT / "examples" / "decks.yaml"),
            "--quiet", "--iterations", "2000", "--html", str(tmp_path / "o.html")]
    assert subprocess.run(base + ["--save", str(out)], capture_output=True).returncode == 0
    wrong = subprocess.run(base + ["--frame", str(ROOT / "examples" / "frames" / "french-no-jokers.yaml"),
                                   "--current", str(out)], capture_output=True, encoding="utf-8", errors="replace")
    assert wrong.returncode != 0 and "different frame" in (wrong.stdout + wrong.stderr)
    right = subprocess.run(base + ["--current", str(out)], capture_output=True, encoding="utf-8", errors="replace")
    assert right.returncode == 0, right.stderr


def test_command_line_with_a_custom_frame(tmp_path):
    (tmp_path / "frame.yaml").write_text(SPANISH, encoding="utf-8")
    (tmp_path / "decks.yaml").write_text(
        "Spain:\n  favorites: [7 oros, rey copas, JOKER]\nPeru:\n  favorites: [FACES]\n"
        "Chile:\n  favorites: [ACES]\n  required: 3espadas\nCuba:\n  second_choices: [ANY]\n",
        encoding="utf-8")
    base = [sys.executable, str(ROOT / "card_frame.py"), str(tmp_path / "decks.yaml"),
            "--frame", str(tmp_path / "frame.yaml"), "--quiet", "--html", str(tmp_path / "o.html"),
            "--iterations", "5000"]
    run = subprocess.run(base + ["--fill", "--save", str(tmp_path / "f.md")], capture_output=True, encoding="utf-8", errors="replace")
    assert run.returncode == 0, run.stderr
    assert "Frame " in run.stdout and "Chile" in run.stdout
    again = subprocess.run(base + ["--fill", "--current", str(tmp_path / "f.md")],
                           capture_output=True, encoding="utf-8", errors="replace")
    assert again.returncode == 0, again.stderr + again.stdout
    assert "Current frame: 50 cards hung" in again.stdout


def test_command_line_without_joker_row(tmp_path):
    (tmp_path / "frame.yaml").write_text(PLAIN, encoding="utf-8")
    (tmp_path / "decks.yaml").write_text(
        "Peru:\n  favorites: [Ahearts, JOKER]\nChile:\n  favorites: [FACES]\nCuba:\n  required: 5clubs\n",
        encoding="utf-8")
    cmd = [sys.executable, str(ROOT / "card_frame.py"), str(tmp_path / "decks.yaml"),
           "--frame", str(tmp_path / "frame.yaml"), "--fill", "--iterations", "5000",
           "--max-jokers", "5", "--quiet", "--html", str(tmp_path / "o.html"),
           "--save", str(tmp_path / "f.md")]
    run = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    assert run.returncode == 0, run.stderr
    assert "no joker row" in run.stdout and "Jokers in row" not in run.stdout
    assert "jokers" not in (tmp_path / "f.md").read_text(encoding="utf-8")


def test_the_examples_build_script_writes_every_page(tmp_path):
    cmd = [sys.executable, str(ROOT / "tools" / "build_examples.py"),
           "--output-dir", str(tmp_path), "--iterations", "2000"]
    run = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    assert run.returncode == 0, run.stderr
    names = {p.name for p in tmp_path.iterdir()}
    assert names == {"frame.html", "frame-with-photos.html", "frame-french-no-jokers.html",
                     "frame-spanish-40.html", "frame-tarot-minor.html", "current_frame.md",
                     "decks_template.yaml", "decks_from_current.yaml", "decks_template_spanish.yaml"}
    from_frame = cf.load_decks(tmp_path / "decks_from_current.yaml", cf.FRENCH)
    assert len(from_frame) == 15 and all(d["favorites"] for d in from_frame.values())
    assert '<img class="photo"' in (tmp_path / "frame-with-photos.html").read_text(encoding="utf-8")
    page = (tmp_path / "frame-spanish-40.html").read_text(encoding="utf-8")
    assert page.count("<h2>Proposal") == 3 and "<h1>Spanish 40-card deck" in page


def page_for(tmp_path, *extra, frame=None, decks="decks.yaml"):
    out = tmp_path / "page.html"
    cmd = [sys.executable, str(ROOT / "card_frame.py"), str(ROOT / "examples" / decks),
           "--quiet", "--iterations", "2000", "--html", str(out), *extra]
    if frame:
        cmd += ["--frame", str(ROOT / "examples" / "frames" / f"{frame}.yaml")]
    run = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    assert run.returncode == 0, run.stderr
    return out.read_text(encoding="utf-8"), run.stdout


def test_card_style_draws_a_card_in_every_slot(tmp_path):
    page, _ = page_for(tmp_path, "--fill")
    assert page.count('<div class="t') == 65
    assert 'class="face red"' in page and 'class="face black"' in page
    assert 'class="face joker"' in page and 'class="face back"' in page
    assert "Japan: A♠" in page                       # tooltip: deck and card


def test_card_style_gives_other_suits_a_name_and_a_color(tmp_path):
    page, _ = page_for(tmp_path, frame="spanish-40", decks="spanish_decks.yaml")
    assert '<span class="mid">oros</span>' in page and 'class="face red"' not in page


def test_card_style_marks_duplicates_empty_slots_and_changes(tmp_path):
    page, _ = page_for(tmp_path, "--fill")
    assert 'class="t dup"' in page and "<i>(dup)</i>" in page
    empty, _ = page_for(tmp_path)                    # one card per deck leaves empty slots
    assert 'class="t empty"' in empty
    saved = tmp_path / "frame.md"
    page_for(tmp_path, "--save", str(saved))
    lines = saved.read_text(encoding="utf-8").splitlines()
    row = next(i for i, ln in enumerate(lines) if ln.startswith("|") and "Japan" in ln)
    lines[row] = lines[row].replace("Japan", "Norway", 1)          # a card that is now elsewhere
    saved.write_text("\n".join(lines) + "\n", encoding="utf-8")
    changed, _ = page_for(tmp_path, "--current", str(saved))
    assert 'class="t chg"' in changed and "was: " in changed


PIXEL = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
                      "0000000d49444154789c6360f8cfc0f01f0005000101a5f645400000000049454e44ae426082")


@pytest.mark.parametrize("card, expected", [
    ("A♠", "A-spades"), ("10♥", "10-hearts"), ("K♦", "K-diamonds"), ("7♣", "7-clubs"),
    ("JOKER", "JOKER"), ("BACK", "BACK"), ("7oros", "7oros"), ("Queencups", "Queencups"),
])
def test_image_id(card, expected):
    assert cf.image_id(card) == expected


def test_photo_library_addresses_are_relative_to_the_page(tmp_path):
    photos = tmp_path / "photos"
    (photos / "Países Bajos").mkdir(parents=True)
    (photos / "Países Bajos" / "7-hearts.jpg").write_bytes(PIXEL)
    (photos / "Japan").mkdir()
    (photos / "Japan" / "BACK.webp").write_bytes(PIXEL)
    page = tmp_path / "out" / "page.html"
    page.parent.mkdir()
    library = cf.PhotoLibrary(photos, page)
    assert library("Países Bajos", "7♥") == "../photos/Pa%C3%ADses%20Bajos/7-hearts.jpg"
    assert library("Japan", "BACK") == "../photos/Japan/BACK.webp"
    assert library("Japan", "A♠") is None and library("Nowhere", "7♥") is None
    assert library("../photos", "A♠") is None                     # a deck name is not a path
    assert library.summary().startswith("Photos: 2 of 5 cards")


def test_photos_replace_the_placeholder_and_missing_ones_keep_it(tmp_path):
    (tmp_path / "photos" / "Japan").mkdir(parents=True)
    (tmp_path / "photos" / "Japan" / "A-spades.png").write_bytes(PIXEL)
    page, out = page_for(tmp_path, "--images", str(tmp_path / "photos"))
    assert page.count('<img class="photo"') == 1
    assert 'src="photos/Japan/A-spades.png"' in page and 'onerror="this.remove()"' in page
    assert "Photos: 1 of 15 cards" in out
    assert page.count('<div class="face') == 65                  # every slot still has its placeholder


def test_images_option_errors_and_plain_style(tmp_path):
    cmd = [sys.executable, str(ROOT / "card_frame.py"), str(ROOT / "examples" / "decks.yaml"),
           "--quiet", "--iterations", "2000", "--html", str(tmp_path / "o.html")]
    missing = subprocess.run(cmd + ["--images", str(tmp_path / "nope")], capture_output=True,
                             encoding="utf-8", errors="replace")
    assert missing.returncode != 0 and "is not a folder" in missing.stderr
    (tmp_path / "photos").mkdir()
    plain = subprocess.run(cmd + ["--images", str(tmp_path / "photos"), "--style", "plain"],
                           capture_output=True, encoding="utf-8", errors="replace")
    assert plain.returncode == 0 and "--images ignored" in plain.stdout


def test_plain_style_keeps_the_labeled_boxes(tmp_path):
    page, _ = page_for(tmp_path, "--style", "plain")
    assert page.count('<div class="c"') == 65 and '<div class="t' not in page


def load_tool(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_examples_script_copes_with_a_folder_on_another_drive(tmp_path, monkeypatch):
    """Windows cannot express one drive relative to another (repository on D:, temp folder on C:)."""
    build = load_tool("build_examples")
    frame_file = ROOT / "examples" / "frames" / "spanish-40.yaml"
    assert build.frame_argument(frame_file, ROOT / "examples") == "frames/spanish-40.yaml"

    def other_drive(path, start):
        raise ValueError("path is on mount 'D:', start on mount 'C:'")

    monkeypatch.setattr(os.path, "relpath", other_drive)
    assert build.frame_argument(frame_file, tmp_path) == frame_file.as_posix()


def test_demo_photos_are_well_formed_and_named_as_images_expects(tmp_path):
    import xml.etree.ElementTree as ET
    cmd = [sys.executable, str(ROOT / "tools" / "make_demo_photos.py"), "--output-dir", str(tmp_path)]
    assert subprocess.run(cmd, capture_output=True).returncode == 0
    expected = {cf.image_id(c) for c in cf.FRENCH.cards() + [cf.JOKER, cf.BACK]}
    for folder in (tmp_path, ROOT / "examples" / "demo-photos"):    # freshly made and committed
        decks = sorted(p.name for p in folder.iterdir())
        assert decks == ["Italy", "Japan", "Norway", "Wales"]
        for deck in decks:
            assert {p.stem for p in (folder / deck).glob("*.svg")} == expected
    for svg in tmp_path.glob("*/*.svg"):
        ET.parse(svg)


def test_html_title_and_narrow_screens(tmp_path):
    out = tmp_path / "o.html"
    cmd = [sys.executable, str(ROOT / "card_frame.py"), str(ROOT / "examples" / "decks.yaml"),
           "--quiet", "--iterations", "2000", "--html", str(out), "--title", "Trip <cards> & more"]
    assert subprocess.run(cmd, capture_output=True).returncode == 0
    page = out.read_text(encoding="utf-8")
    assert "<title>Trip &lt;cards&gt; &amp; more</title>" in page and "<h1>Trip &lt;cards&gt; &amp; more</h1>" in page
    assert 'name="viewport"' in page and 'class="wrap"' in page and 'style="--cols:13"' in page


def test_output_survives_a_legacy_code_page(tmp_path):
    """Redirected stdout on Windows defaults to cp1252, which cannot encode the suit symbols."""
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    cmd = [sys.executable, str(ROOT / "card_frame.py"), str(ROOT / "examples" / "decks.yaml"),
           "--quiet", "--iterations", "2000", "--html", str(tmp_path / "o.html")]
    run = subprocess.run(cmd, capture_output=True, env=env)
    assert run.returncode == 0, run.stderr.decode("utf-8", "replace")[-300:]
    assert "♠".encode("utf-8") in run.stdout


def test_command_line_end_to_end(tmp_path):
    out = tmp_path / "frame.html"
    saved = tmp_path / "frame.md"
    cmd = [sys.executable, str(ROOT / "card_frame.py"), str(ROOT / "examples" / "decks.yaml"),
           "--fill", "--quiet", "--iterations", "20000", "--html", str(out), "--save", str(saved)]
    run = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    assert run.returncode == 0, run.stderr
    assert out.exists() and "Card frame" in out.read_text(encoding="utf-8")
    again = subprocess.run(cmd[:2] + [cmd[2], "--fill", "--quiet", "--iterations", "20000",
                                      "--html", str(out), "--current", str(saved)],
                           capture_output=True, encoding="utf-8", errors="replace")
    assert again.returncode == 0, again.stderr
    assert "Current frame: 65 cards hung" in again.stdout
