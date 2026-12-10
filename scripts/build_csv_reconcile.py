#!/usr/bin/env python3
"""Build standalone CSV Reconciler HTML and refresh the R&D shared CSV parser."""

import argparse
import html
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "scripts" / "csv_reconcile"
FREE = ROOT / "outputs" / "csv-reconcile" / "index.html"
RD = ROOT / "outputs" / "rd-personnel-participation-calculator" / "index.html"
START = "    /* SHARED CSV RECORDS START */\n"
END = "    /* SHARED CSV RECORDS END */"
PRO_BLOCKS = {"MODES", "SAVED_RULES", "BATCH_SUMMARY", "EXPORT"}


def load(path):
    return path.read_text(encoding="utf-8")


def render(shared, pro_kit=None):
    chunks = [shared, load(SOURCE / "reconcile.js")]
    blocks = dict.fromkeys(PRO_BLOCKS, "")
    edition = "Free"
    description = "Compare two CSV files by record key. Review missing rows, duplicates, and amount differences without uploading your files."
    if pro_kit:
        source = pro_kit / "source"
        matches = re.findall(r"<!-- (\w+) -->\n(.*?)\n<!-- END -->", load(source / "pro.blocks.html"), flags=re.DOTALL)
        if len(matches) != len(PRO_BLOCKS) or {name for name, _ in matches} != PRO_BLOCKS:
            raise ValueError("The Pro edition needs four named HTML blocks.")
        blocks.update(matches)
        chunks.append(load(source / "pro.js"))
        edition = "Pro"
        description = "Review multiple CSV pairs, reuse comparison rules, and export every exception from an offline workspace."
    chunks.append(load(SOURCE / "app.js"))
    script = "\n".join(chunks).strip()
    if "</script" in script.lower():
        raise ValueError("An inline JavaScript source contains a closing script tag.")
    replacements = {
        **blocks,
        "EDITION": edition,
        "TITLE": html.escape(f"Compare CSV Files Offline | CSV Reconciler {edition}"),
        "DESCRIPTION": html.escape(description),
        "EXPORT_ATTRIBUTE": "" if pro_kit else " hidden",
        "SCRIPTS": script,
    }
    template = load(SOURCE / "index.template.html")
    if not pro_kit:
        template = re.sub(r"(?m)^[ \t]*__(?:MODES|SAVED_RULES|BATCH_SUMMARY)__\n", "", template)
    return re.sub(r"__([A-Z_]+)__", lambda match: replacements[match[1]], template)


def refresh_rd(shared):
    before, after_start = load(RD).split(START)
    _, after = after_start.split(END)
    indent = "\n".join("    " + line if line else "" for line in shared.strip().splitlines())
    return before + START + indent + "\n" + END + after


def update(path, content, check):
    if path.exists() and load(path) == content:
        return
    if check:
        raise ValueError(f"Generated output is out of date: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check generated files without writing to disk.")
    parser.add_argument("--pro-kit", type=Path, help="Local Pro source and destination outside the website checkout.")
    args = parser.parse_args()
    kit = args.pro_kit.resolve() if args.pro_kit else None
    if kit and (kit == ROOT or ROOT in kit.parents or (kit / "pro").resolve().is_relative_to(ROOT)):
        parser.error("Keep the Pro kit outside the website checkout.")

    shared = load(SOURCE / "csv_records.js")
    targets = {FREE: render(shared), RD: refresh_rd(shared)}
    if kit:
        targets[kit / "pro" / "CSV-Reconciler-Pro.html"] = render(shared, kit)
    for path, content in targets.items():
        update(path, content, args.check)
    print("Checked" if args.check else "Built", "standalone CSV Reconciler", "Free and Pro" if kit else "Free", "and the R&D CSV parser.")


if __name__ == "__main__":
    main()
