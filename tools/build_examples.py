#!/usr/bin/env python3
"""Rebuild the example outputs in examples/: the HTML pages published with GitHub Pages and the saved table.

    python tools/build_examples.py

Run it after changing the algorithm or the example decks and frames, and commit the result.
The runs use fixed seeds, so the output only changes when something real changed.
"""
import argparse
import contextlib
import io
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import card_frame  # noqa: E402

# (decks file, frame file or None, output name, page title, extra arguments)
RUNS = [
    ("decks.yaml", None, "frame.html", "French deck in a 13x5 frame", ["--fill"]),
    ("decks.yaml", None, "frame-with-photos.html",
     "The same frame with photos (demo images for four decks)",
     ["--fill", "--images", str(ROOT / "examples" / "demo-photos")]),
    ("decks.yaml", "french-no-jokers", "frame-french-no-jokers.html",
     "French deck in a 13x4 frame, no jokers", ["--fill"]),
    ("spanish_decks.yaml", "spanish-40", "frame-spanish-40.html",
     "Spanish 40-card deck, three proposals", ["--fill", "-n", "3"]),
    ("tarot_decks.yaml", "tarot-minor", "frame-tarot-minor.html",
     "Tarot minor arcana in a 14x4 frame", ["--fill"]),
]

# (file, frame file or None, extra arguments): decks files written by --init
TEMPLATES = [
    ("decks_template.yaml", None, ["--names", "Japan, Norway, Portugal"]),
    ("decks_from_current.yaml", None, ["--from-current", "current_frame.md"]),
    ("decks_template_spanish.yaml", "spanish-40", ["--names", "Spain, Mexico"]),
]


def frame_argument(frame_file, folder):
    """The --frame path for a run from `folder`: relative if possible.

    On Windows there is no relative path between two drives (the repository on D:, a temporary
    folder on C:), so the full path is used then.
    """
    try:
        return os.path.relpath(frame_file, folder).replace(os.sep, "/")
    except ValueError:
        return Path(frame_file).as_posix()


def run_in(folder, args):
    """Run the script with `folder` as the working directory, so the paths it writes are relative."""
    here = os.getcwd()
    os.chdir(folder)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            card_frame.main(args)
    finally:
        os.chdir(here)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--output-dir", type=Path, default=ROOT / "examples",
                    help="where to write the files (default: examples/)")
    ap.add_argument("--iterations", type=int, default=None,
                    help="annealing iterations (default: the script's default; lower is faster)")
    a = ap.parse_args()
    a.output_dir.mkdir(parents=True, exist_ok=True)
    extra = ["--iterations", str(a.iterations)] if a.iterations else []

    jobs = [(ROOT / "examples" / decks, frame, a.output_dir / name, title, args)
            for decks, frame, name, title, args in RUNS]
    table = a.output_dir / "current_frame.md"
    with tempfile.TemporaryDirectory() as scratch:
        # The saved table of the default frame, one card per deck (the one --current is demonstrated
        # with). Its HTML page is not an example, so it goes to a scratch folder.
        jobs.append((ROOT / "examples" / "decks.yaml", None, Path(scratch) / "unused.html", None,
                     ["--save", str(table)]))
        for decks, frame, html_path, title, args in jobs:
            cmd = [str(decks), "--quiet", "--seed", "0", "--html", str(html_path)] + extra + args
            if frame:
                cmd += ["--frame", str(ROOT / "examples" / "frames" / f"{frame}.yaml")]
            if title:
                cmd += ["--title", title]
            with contextlib.redirect_stdout(io.StringIO()):
                card_frame.main(cmd)
            print(f"wrote {table if '--save' in args else html_path}")

    # The templates come after the table, because one of them is made from it.
    for name, frame, args in TEMPLATES:
        cmd = [name, "--init", "--force", *args]
        if frame:
            frame_file = ROOT / "examples" / "frames" / f"{frame}.yaml"
            cmd += ["--frame", frame_argument(frame_file, a.output_dir)]
        run_in(a.output_dir, cmd)
        print(f"wrote {a.output_dir / name}")


if __name__ == "__main__":
    main()
