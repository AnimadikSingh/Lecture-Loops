"""Command-line interface used locally and by GitHub Actions."""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path

from .agent import dispatch_reminders, ingest, process_updates, run_autonomous_loop, run_autonomous_tick
from .content import SUPPORTED_EXTENSIONS


def slugify_course_id(path: Path) -> str:
    stem = path.stem.lower().replace("_", "-")
    slug = re.sub(r"[^a-z0-9-]+", "-", stem).strip("-")
    return slug or "lecture-course"


def main() -> None:
    parser = argparse.ArgumentParser(description="LectureLoop automation agent")
    commands = parser.add_subparsers(dest="command", required=True)

    ingest_parser = commands.add_parser("ingest", help="create notes, flashcards, and quiz JSON")
    ingest_parser.add_argument("--course", required=True)
    ingest_parser.add_argument("--source", required=True, type=Path)
    ingest_parser.add_argument("--output", required=True, type=Path)
    ingest_parser.add_argument("--store", type=Path, help="student store to update with generated course topics")

    batch_parser = commands.add_parser("ingest-batch", help="ingest multiple lecture files at once")
    batch_parser.add_argument("--sources", nargs="+", required=True, type=Path)
    batch_parser.add_argument("--materials-dir", default=Path("materials"), type=Path)
    batch_parser.add_argument("--store", type=Path, help="student store to update with generated course topics")

    for name, help_text in [
        ("dispatch", "send due Telegram revisions"),
        ("updates", "process Telegram commands"),
        ("autonomous", "run continuous autonomous Telegram agent (long-polling + scheduler)"),
    ]:
        action = commands.add_parser(name, help=help_text)
        action.add_argument("--store", required=True, type=Path)
        action.add_argument("--materials", default=Path("materials"), type=Path)

    args = parser.parse_args()
    if args.command == "ingest":
        materials = ingest(args.source, args.course, args.output, args.store)
        print(f"Generated {len(materials['topics'])} topics, {len(materials['flashcards'])} cards, and {len(materials['quiz'])} questions.")
        return
    if args.command == "ingest-batch":
        total = 0
        for src in args.sources:
            if src.suffix.lower() not in SUPPORTED_EXTENSIONS:
                print(f"Skipping unsupported file: {src}")
                continue
            course_id = slugify_course_id(src)
            output = args.materials_dir / f"{course_id}.json"
            materials = ingest(src, course_id, output, args.store)
            total += 1
            print(f"[{course_id}] Generated {len(materials['topics'])} topics, {len(materials['flashcards'])} cards, {len(materials['quiz'])} questions.")
        print(f"Batch ingested {total} lecture file(s).")
        return
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if args.command == "autonomous":
        run_autonomous_loop(args.store, token, materials_dir=args.materials)
        return
    if args.command == "dispatch":
        result = run_autonomous_tick(args.store, token, materials_dir=args.materials)
        print(f"Autonomous tick: {result['delivered']} reminders, {result['nudged']} nudges, {result['digests']} digests.")
        return
    count = process_updates(args.store, token, materials_dir=args.materials)
    print(f"Processed {count} Telegram action(s).")


if __name__ == "__main__":
    main()

