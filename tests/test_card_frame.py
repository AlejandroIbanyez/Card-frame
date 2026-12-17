import math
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


def test_unknown_yaml_keys_are_reported(tmp_path, capsys):
    f = tmp_path / "d.yaml"
    f.write_text("Japan:\n  favourites: [A♠]\n", encoding="utf-8")
    cf.load_decks(f, FRAME)
    assert "unknown keys" in capsys.readouterr().out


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


# --------------------------------------------------------------------------- command line

def test_command_line_end_to_end(tmp_path):
    out = tmp_path / "frame.html"
    saved = tmp_path / "frame.md"
    cmd = [sys.executable, str(ROOT / "card_frame.py"), str(ROOT / "examples" / "decks.yaml"),
           "--fill", "--quiet", "--iterations", "20000", "--html", str(out), "--save", str(saved)]
    run = subprocess.run(cmd, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert out.exists() and "Card frame" in out.read_text(encoding="utf-8")
    again = subprocess.run(cmd[:2] + [cmd[2], "--fill", "--quiet", "--iterations", "20000",
                                      "--html", str(out), "--current", str(saved)],
                           capture_output=True, text=True)
    assert again.returncode == 0, again.stderr
    assert "Current frame: 65 cards hung" in again.stdout
