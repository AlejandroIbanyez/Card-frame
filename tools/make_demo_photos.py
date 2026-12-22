#!/usr/bin/env python3
"""Generate demo "photos" for a few example decks, to show how --images looks.

    python tools/make_demo_photos.py

They are drawings (SVG), not photos: each deck gets a card design inspired by its flag, named
exactly as --images expects (examples/demo-photos/<deck>/<card>.svg). Replace them with real photos
for your own decks. The output is deterministic.
"""
import argparse
import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import card_frame  # noqa: E402

# deck -> (paper, main color, second color, motif)
DECKS = {
    "Japan": ("#fbf6ea", "#b3122c", "#1d1d1d", "sun"),
    "Norway": ("#f3f6ff", "#ba0c2f", "#00205b", "cross"),
    "Italy": ("#fffdf6", "#008c45", "#cd212a", "stripes"),
    "Wales": ("#f2faf2", "#00712d", "#c8102e", "split"),
}
RED, BLACK = "#c8102e", "#1d1d1d"


def motif(kind, main, second):
    if kind == "sun":
        return f'<circle cx="100" cy="140" r="74" fill="{main}" opacity=".16"/>'
    if kind == "cross":
        return (f'<rect x="66" y="16" width="30" height="248" fill="{second}" opacity=".13"/>'
                f'<rect x="16" y="118" width="168" height="30" fill="{second}" opacity=".13"/>'
                f'<rect x="73" y="16" width="16" height="248" fill="{main}" opacity=".13"/>'
                f'<rect x="16" y="125" width="168" height="16" fill="{main}" opacity=".13"/>')
    if kind == "stripes":
        return "".join(f'<rect x="{16 + i * 56}" y="16" width="56" height="248" fill="{c}" opacity=".13"/>'
                       for i, c in enumerate((main, "#ffffff", second)))
    return (f'<rect x="16" y="16" width="168" height="124" fill="{main}" opacity=".14"/>'
            f'<circle cx="100" cy="140" r="26" fill="{second}" opacity=".16"/>')


def card_svg(card, deck, frame):
    paper, main, second, kind = DECKS[deck]
    head = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 280" width="200" height="280" '
            'font-family="Georgia, \'Times New Roman\', serif" text-anchor="middle">')
    if card == card_frame.BACK:
        body = (f'<defs><pattern id="p" width="22" height="22" patternUnits="userSpaceOnUse" '
                f'patternTransform="rotate(45)"><rect width="22" height="22" fill="{main}"/>'
                f'<rect width="11" height="11" fill="{second}" opacity=".55"/></pattern></defs>'
                f'<rect x="4" y="4" width="192" height="272" rx="14" fill="url(#p)" stroke="{second}" stroke-width="3"/>'
                f'<rect x="14" y="14" width="172" height="252" rx="8" fill="none" stroke="{paper}" stroke-width="4"/>'
                f'<circle cx="100" cy="140" r="38" fill="{paper}"/>'
                f'<text x="100" y="156" font-size="44" fill="{main}">{escape(deck[0])}</text>')
        return head + body + "</svg>"
    face = (f'<rect x="4" y="4" width="192" height="272" rx="14" fill="{paper}" stroke="{second}" stroke-width="3"/>'
            + motif(kind, main, second)
            + f'<rect x="12" y="12" width="176" height="256" rx="8" fill="none" stroke="{main}" stroke-width="1.5"/>')
    if card == card_frame.JOKER:
        body = (f'<text x="100" y="168" font-size="112" fill="{main}">★</text>'
                f'<text x="100" y="228" font-size="26" font-weight="bold" fill="{second}">JOKER</text>')
        return head + face + body + "</svg>"
    rank, suit = next((r, s) for s in frame.suits for r in frame.ranks if r + s == card)
    ink = RED if suit in "♥♦" else BLACK
    corner = (f'<text x="30" y="44" font-size="28" font-weight="bold" fill="{ink}">{escape(rank)}</text>'
              f'<text x="30" y="72" font-size="26" fill="{ink}">{escape(suit)}</text>')
    body = (corner + f'<g transform="rotate(180 100 140)">{corner}</g>'
            f'<text x="100" y="176" font-size="104" fill="{ink}">{escape(suit)}</text>')
    return head + face + body + "</svg>"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--output-dir", type=Path, default=ROOT / "examples" / "demo-photos")
    a = ap.parse_args()
    frame = card_frame.FRENCH
    cards = frame.cards() + [card_frame.JOKER, card_frame.BACK]
    for deck in DECKS:
        folder = a.output_dir / deck
        folder.mkdir(parents=True, exist_ok=True)
        for card in cards:
            (folder / f"{card_frame.image_id(card)}.svg").write_text(
                card_svg(card, deck, frame), encoding="utf-8")
    print(f"wrote {len(DECKS) * len(cards)} images in {a.output_dir}")


if __name__ == "__main__":
    main()
