#!/usr/bin/env python3
"""Add a dated progress report section to reports/ilerleme-raporu.md (newest first).

The progress-reporter agent writes only through this script, so the report file keeps one shape:

    # İlerleme raporları
    <intro paragraph>

    <!-- progress-report date=2026-12-16 base_sha=abc1234 -->
    ## İlerleme raporu — 2026-12-16
    ...

    <!-- progress-report date=2026-12-09 base_sha=d4cda31 -->
    ## İlerleme raporu — 2026-12-09
    ...

Each section starts with a marker comment holding its date and the `main` commit it describes; `last` reads
the newest marker so the next report knows where its period starts.

Usage:
  python scripts/add_progress_report.py last
      prints {"date": ..., "base_sha": ...} of the newest report as JSON, or null when there is none
  python scripts/add_progress_report.py add SECTION.md --date YYYY-MM-DD --base-sha SHA [--replace]
      inserts SECTION.md in date order; --replace overwrites an existing report with the same date

Exit codes: 0 ok, 1 invalid input (message on stderr), 2 usage error (argparse).
The script never runs git commands that change anything; it only resolves --base-sha with `git rev-parse`.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "reports" / "ilerleme-raporu.md"
HEADER = (
    "# İlerleme raporları\n"
    "\n"
    "`gnn-p2p-wildfire` ilerleme raporları, ekip ve danışman için. En yeni rapor en üstte.\n"
    "Bölümler `scripts/add_progress_report.py` ile eklenir; bu dosyayı elle düzenlemeyin.\n"
)
MARKER = re.compile(r"^<!-- progress-report date=(\d{4}-\d{2}-\d{2}) base_sha=([0-9a-f]{7,40}) -->$", re.M)
SHA = re.compile(r"^[0-9a-f]{7,40}$")
TITLE = "## İlerleme raporu — {date}"


class ReportError(Exception):
    """Invalid input; the message tells the caller what to fix."""


@dataclass
class Section:
    date: str
    base_sha: str
    body: str            # from the "## " title line to the end, without the marker, stripped

    def render(self) -> str:
        return f"<!-- progress-report date={self.date} base_sha={self.base_sha} -->\n{self.body}\n"


# --------------------------------------------------------------------------- parsing
def parse_report(text: str) -> tuple[str, list[Section]]:
    """Split the report file into its header and sections (in file order)."""
    matches = list(MARKER.finditer(text))
    if not matches:
        return (text.strip() + "\n") if text.strip() else HEADER, []
    header = text[:matches[0].start()].strip() + "\n"
    sections = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sections.append(Section(m.group(1), m.group(2), text[m.end():end].strip()))
    return header, sections


def render_report(header: str, sections: list[Section]) -> str:
    return header.rstrip() + "\n\n" + "\n".join(s.render() for s in sections)


def headings_outside_code(text: str) -> list[str]:
    """Markdown heading lines, skipping fenced code blocks."""
    out, fenced = [], False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced and re.match(r"#{1,6}\s", line):
            out.append(line)
    return out


# --------------------------------------------------------------------------- validation
def validate_date(date: str) -> str:
    try:
        return dt.date.fromisoformat(date).isoformat()
    except ValueError:
        raise ReportError(f"--date must be YYYY-MM-DD, got {date!r}") from None


def validate_sha(sha: str, verify: bool = True) -> str:
    sha = sha.strip().lower()
    if not SHA.match(sha):
        raise ReportError(f"--base-sha must be 7-40 hex characters, got {sha!r}")
    if verify:
        r = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}"], cwd=ROOT,
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise ReportError(f"--base-sha {sha} is not a commit in this repository (try `git fetch`)")
    return sha


def validate_body(body: str, date: str) -> str:
    body = body.replace("\r\n", "\n").strip()
    if not body:
        raise ReportError("section file is empty")
    title = TITLE.format(date=date)
    first = body.splitlines()[0].rstrip()
    if first != title:
        raise ReportError(f"section must start with {title!r}, got {first!r}")
    if MARKER.search(body) or "<!-- progress-report" in body:
        raise ReportError("section must not contain a '<!-- progress-report' marker; the script adds it")
    heads = headings_outside_code(body)
    top = [h for h in heads if re.match(r"#\s", h)]
    if top:
        raise ReportError(f"only '##' and deeper headings are allowed, found {top[0]!r}")
    extra = [h for h in heads[1:] if re.match(r"##\s", h)]
    if extra:
        raise ReportError(f"only the title may be a '##' heading; use '###' for {extra[0]!r}")
    return body


# --------------------------------------------------------------------------- commands
def last(path: Path = REPORT) -> dict | None:
    if not path.exists():
        return None
    _, sections = parse_report(path.read_text(encoding="utf-8"))
    if not sections:
        return None
    newest = max(sections, key=lambda s: s.date)
    return {"date": newest.date, "base_sha": newest.base_sha}


def add(section_text: str, date: str, base_sha: str, replace: bool = False, path: Path = REPORT,
        verify_sha: bool = True) -> str:
    """Insert the section and return 'added' or 'replaced'. Raises ReportError on invalid input."""
    date = validate_date(date)
    base_sha = validate_sha(base_sha, verify=verify_sha)
    body = validate_body(section_text, date)

    text = path.read_text(encoding="utf-8") if path.exists() else ""
    header, sections = parse_report(text)
    same = [s for s in sections if s.date == date]
    if same and not replace:
        raise ReportError(f"a report dated {date} already exists; pass --replace to overwrite it")
    if not same and replace:
        raise ReportError(f"--replace given but there is no report dated {date}")
    action = "replaced" if same else "added"

    sections = [s for s in sections if s.date != date] + [Section(date, base_sha, body)]
    sections.sort(key=lambda s: s.date, reverse=True)
    write_atomic(path, render_report(header, sections))
    return action


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--file", type=Path, default=REPORT, help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("last", help="print the newest report's date and base_sha as JSON (null if none)")
    a = sub.add_parser("add", help="add a section file to the report")
    a.add_argument("section", type=Path)
    a.add_argument("--date", required=True)
    a.add_argument("--base-sha", required=True)
    a.add_argument("--replace", action="store_true", help="overwrite the report with the same date")
    args = p.parse_args(argv)

    try:
        if args.cmd == "last":
            print(json.dumps(last(args.file)))
            return 0
        if not args.section.is_file():
            raise ReportError(f"section file not found: {args.section}")
        action = add(args.section.read_text(encoding="utf-8"), args.date, args.base_sha, args.replace,
                     args.file)
        try:
            shown = args.file.resolve().relative_to(ROOT).as_posix()
        except ValueError:
            shown = str(args.file)
        print(f"{action} report {args.date} in {shown}")
        return 0
    except ReportError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
