#!/usr/bin/env python3
"""Progress snapshot: the facts the progress-auditor agent compares the plan against, as one JSON file.

Read-only on the project: it only reads git objects and the working tree, and (with --run-checks) runs
pytest and gen_schemas.py --check in the current checkout. It never fetches, checks out or writes inside
the repository (except pytest's own cache, which is disabled).

Collected (base = origin/main, or main without a remote):
  base / checkout     ref, SHA, commit date, days since the last commit on the base; dirty working tree
  branches            local and remote branches: ahead/behind the base, age, which other branches contain
                      them (stacked or superseded), top-level dirs they touch; unpushed / diverged locals
  tags                name, SHA, date
  top_level_dirs      on the base, and those that exist only on branches
  planned_dirs        the "# planned" block of the README repository layout, and where each dir exists
  plans               docs/*roadmap*.md: checklist tables (rows with status classified as done, in_progress,
                      blocked, open_decision, not_started or unknown) and the paths each row cites; the ref
                      with the newest version of each document (base_is_newest)
  readme              status line, open decisions and team tables (base version) and the newest ref
  decisions           TODO(decision): markers on the base; decision_mentions = lines that only refer to one
  milestones          docs/milestones.yaml on the base (current week / total weeks when it gives a start)
  activity            commits per author over 14 and 30 days, all refs
  checks              pytest summary, missing modules, gen_schemas.py --check (with --run-checks)
  changes_since_previous  differences to the --previous snapshot (null on a first run)

Usage:
  python scripts/progress_snapshot.py --run-checks --out /tmp/progress_snapshot.json \\
      --previous .claude/agent-memory-local/progress-auditor/last_snapshot.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "progress_snapshot/1"
PATH_EXT = re.compile(r"\.(py|md|ya?ml|csv|json|tif|png|parquet|txt|toml)$")
DATA_EXT = re.compile(r"\.(tif|png|parquet|nc|zip)$")           # outputs, git-ignored under data/
STATUS_RULES = [                      # (prefix of the lower-cased status text, status), first match wins
    ("not started", "not_started"),
    ("done", "done"),
    ("first pass done", "in_progress"),
    ("in progress", "in_progress"),
    ("started", "in_progress"),
    ("partial", "in_progress"),
    ("waiting", "blocked"),
    ("blocked", "blocked"),
    ("open", "open_decision"),
]


# --------------------------------------------------------------------------- git helpers
def git(*args: str, check: bool = True) -> str:
    r = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=ROOT, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip() if r.returncode == 0 else ""


def git_ok(*args: str) -> bool:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True).returncode == 0


def exists_on(ref: str, path: str) -> bool:
    return git_ok("cat-file", "-e", f"{ref}:{path.rstrip('/')}")


def show(ref: str, path: str) -> str | None:
    return git("show", f"{ref}:{path}", check=False) or None


def days_between(iso_date: str, today: dt.date) -> int:
    return (today - dt.date.fromisoformat(iso_date[:10])).days


# --------------------------------------------------------------------------- pure parsing (tested)
def classify_status(text: str) -> str:
    t = text.strip().lower()
    for prefix, status in STATUS_RULES:
        if t.startswith(prefix):
            return status
    return "unknown"


def split_row(line: str) -> list[str]:
    """Cells of a Markdown table row; '|' inside backticks does not split."""
    cells, cur, in_code = [], "", False
    for ch in line.strip().strip("|"):
        if ch == "`":
            in_code = not in_code
        if ch == "|" and not in_code:
            cells.append(cur.strip())
            cur = ""
        else:
            cur += ch
    cells.append(cur.strip())
    return cells


def parse_tables(md: str) -> list[dict]:
    """Markdown tables with the heading they sit under: [{heading, header, rows}]."""
    tables, heading, lines = [], None, md.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
        if line.lstrip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1]):
            header = split_row(line)
            rows, i = [], i + 2
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                rows.append(split_row(lines[i]))
                i += 1
            tables.append(dict(heading=heading, header=header, rows=rows))
            continue
        i += 1
    return tables


def extract_paths(text: str) -> list[str]:
    """Backticked tokens that look like repository paths (contain '/' or a file extension)."""
    out = []
    for tok in re.findall(r"`([^`]+)`", text):
        tok = tok.strip()
        if " " in tok or tok.startswith("-") or tok.startswith("http"):
            continue
        if "/" in tok or PATH_EXT.search(tok):
            out.append(tok)
    return list(dict.fromkeys(out))


def parse_checklists(md: str) -> list[dict]:
    """Checklist tables: a '#' column and a 'Status' column."""
    out = []
    for t in parse_tables(md):
        hdr = [h.lower() for h in t["header"]]
        if "#" not in hdr or "status" not in hdr:
            continue
        col = {name: hdr.index(name) for name in hdr}
        items = []
        for r in t["rows"]:
            get = lambda name: r[col[name]] if name in col and col[name] < len(r) else ""
            status_text = get("status")
            items.append(dict(num=get("#"), task=get("task"), phase=get("phase") or None,
                              status_text=status_text, status=classify_status(status_text),
                              paths=extract_paths(get("task") + " " + status_text)))
        counts: dict[str, int] = {}
        for it in items:
            counts[it["status"]] = counts.get(it["status"], 0) + 1
        out.append(dict(heading=t["heading"], counts=counts, items=items))
    return out


def planned_dirs_from_readme(md: str) -> list[str]:
    """Names listed after a '# planned' line inside the README repository-layout code block."""
    out, on = [], False
    for line in md.splitlines():
        s = line.strip()
        if s.lower() == "# planned":
            on = True
            continue
        if on:
            if not s or s.startswith("```") or s.startswith("#"):
                break
            out.append(s.split()[0])
    return out


def readme_facts(md: str) -> dict:
    status = next((ln.lstrip("> ").strip() for ln in md.splitlines() if ln.lstrip("> ").startswith("**Status:**")), None)
    tables = {t["heading"]: t for t in parse_tables(md)}
    rows = lambda h: [dict(zip(tables[h]["header"], r)) for r in tables[h]["rows"]] if h in tables else []
    return dict(status_line=status, open_decisions=rows("Open decisions"), team=rows("Team"),
                tbd_count=sum(v.strip().upper() == "TBD" for r in rows("Team") for v in r.values()))


def diff_snapshots(prev: dict, cur: dict) -> dict:
    """What changed since the previous snapshot (only fields the report uses)."""
    def items(s):
        return {(p["path"], it["num"]): it["status"] for p in s.get("plans", []) for c in p["checklists"]
                for it in c["items"]}
    pi, ci = items(prev), items(cur)
    status_changes = [dict(plan=k[0], num=k[1], before=pi[k], after=ci[k]) for k in ci if k in pi and pi[k] != ci[k]]
    names = lambda s, key: {b["name"] for b in s.get(key, [])}
    pb, cb = names(prev, "branches"), names(cur, "branches")
    pt, ct = names(prev, "tags"), names(cur, "tags")
    pt_tests = (prev.get("checks") or {}).get("pytest") or {}
    ct_tests = (cur.get("checks") or {}).get("pytest") or {}
    return dict(
        previous_generated_at=prev.get("generated_at"),
        base_before=prev.get("base", {}).get("sha"), base_after=cur.get("base", {}).get("sha"),
        commits_on_base_since=None,                                       # filled in by build()
        checklist_status_changes=status_changes,
        rows_added=sorted(f"{k[0]}#{k[1]}" for k in set(ci) - set(pi)),
        rows_removed=sorted(f"{k[0]}#{k[1]}" for k in set(pi) - set(ci)),
        branches_added=sorted(cb - pb), branches_removed=sorted(pb - cb),
        tags_added=sorted(ct - pt),
        decisions_before=len(prev.get("decisions", [])), decisions_after=len(cur.get("decisions", [])),
        tests_before=pt_tests.get("summary"), tests_after=ct_tests.get("summary"))


# --------------------------------------------------------------------------- collection
def resolve_base(requested: str | None, warnings: list[str]) -> str:
    for ref in ([requested] if requested else ["origin/main", "main"]):
        if git_ok("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"):
            if ref == "main" and not requested:
                warnings.append("no origin/main: base is the local main")
            return ref
    raise SystemExit(f"base ref not found: {requested or 'origin/main or main'}")


def branch_refs(base: str) -> list[str]:
    refs = git("for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/remotes").splitlines()
    return [r for r in refs if r and not r.endswith("/HEAD") and r != "origin" and r != base]


def collect_branches(base: str, today: dt.date) -> tuple[list[dict], dict[str, list[str]]]:
    refs = branch_refs(base)
    sha = {r: git("rev-parse", r) for r in refs}
    base_dirs = set(git("ls-tree", "--name-only", base).splitlines())
    only_on_branches: dict[str, list[str]] = {}
    out = []
    for r in refs:
        ahead = int(git("rev-list", "--count", f"{base}..{r}"))
        behind = int(git("rev-list", "--count", f"{r}..{base}"))
        date = git("log", "-1", "--format=%cs", r)
        touched = sorted({p.split("/")[0] for p in git("diff", "--name-only", f"{base}...{r}").splitlines() if p})
        contained_in = sorted(o for o in refs if o != r and sha[o] != sha[r] and ahead > 0
                              and git_ok("merge-base", "--is-ancestor", r, o))
        b = dict(name=r, sha=sha[r][:7], last_commit=date, age_days=days_between(date, today), ahead=ahead,
                 behind=behind, merged_into_base=ahead == 0, contained_in=contained_in, top_level_touched=touched,
                 remote=r.startswith("origin/"))
        if not b["remote"]:
            up = git("rev-parse", "--abbrev-ref", f"{r}@{{upstream}}", check=False)
            if up:
                behind_up, ahead_up = map(int, git("rev-list", "--left-right", "--count", f"{up}...{r}").split())
                b.update(upstream=up, unpushed_commits=ahead_up, behind_upstream=behind_up,
                         diverged=ahead_up > 0 and behind_up > 0)
            else:
                b.update(upstream=None)
        out.append(b)
        if ahead:
            for d in set(git("ls-tree", "--name-only", r).splitlines()) - base_dirs:
                only_on_branches.setdefault(d, []).append(r)
    return out, {k: sorted(v) for k, v in sorted(only_on_branches.items())}


def newest_ref(path: str, base: str, refs: list[str]) -> tuple[str, str | None]:
    """Ref whose version of `path` has the newest commit touching it (base wins ties)."""
    best, best_t = base, git("log", "-1", "--format=%ct", base, "--", path) or "0"
    for r in refs:
        if exists_on(r, path):
            t = git("log", "-1", "--format=%ct", r, "--", path) or "0"
            if int(t) > int(best_t) and git("rev-parse", f"{r}:{path}") != git("rev-parse", f"{base}:{path}", check=False):
                best, best_t = r, t
    date = dt.datetime.fromtimestamp(int(best_t), dt.timezone.utc).date().isoformat() if best_t != "0" else None
    return best, date


def check_paths(paths: list[str], base: str, refs: list[str], base_files: list[str]) -> list[dict]:
    out = []
    for p in paths:
        if p.startswith("data/") or "<" in p:
            out.append(dict(path=p, kind="data_output" if p.startswith("data/") else "pattern"))
            continue
        resolved = p
        if "/" not in p.rstrip("/"):                       # bare file name: find it on the base
            hits = [f for f in base_files if f.split("/")[-1] == p]
            if not hits and DATA_EXT.search(p):
                out.append(dict(path=p, kind="data_output"))
                continue
            resolved = hits[0] if len(hits) == 1 else p
        on_base = exists_on(base, resolved)
        entry = dict(path=p, resolved=resolved, on_base=on_base)
        if not on_base:
            entry["on_branches"] = [r for r in refs if exists_on(r, resolved)]
        if resolved.endswith(".py") and not resolved.startswith("tests/"):
            test = f"tests/test_{Path(resolved).stem}.py"
            entry["test_file"] = test if exists_on(base, test) else None
        out.append(entry)
    return out


def collect_plans(base: str, refs: list[str]) -> list[dict]:
    names = set()
    for r in [base, *refs]:
        names |= {p for p in git("ls-tree", "-r", "--name-only", r, "docs").splitlines()
                  if re.search(r"roadmap[^/]*\.md$", p, re.I)}
    base_files = git("ls-tree", "-r", "--name-only", base).splitlines()
    out = []
    for path in sorted(names):
        src, date = newest_ref(path, base, refs) if exists_on(base, path) else (
            next(r for r in refs if exists_on(r, path)), None)
        md = show(src, path) or ""
        checklists = parse_checklists(md)
        for c in checklists:
            for it in c["items"]:
                it["path_checks"] = check_paths(it.pop("paths"), base, refs, base_files)
        out.append(dict(path=path, on_base=exists_on(base, path), source_ref=src, base_is_newest=src == base,
                        last_change=date or git("log", "-1", "--format=%cs", src, "--", path),
                        checklists=checklists))
    return out


def collect_milestones(base: str, today: dt.date, warnings: list[str]) -> dict | None:
    text = show(base, "docs/milestones.yaml")
    if text is None:
        warnings.append("no docs/milestones.yaml on the base: no dates, slip cannot be measured")
        return None
    try:
        import yaml
        data = yaml.safe_load(text) or {}
    except Exception as e:                                  # missing PyYAML or invalid YAML
        warnings.append(f"docs/milestones.yaml not parsed: {e}")
        return dict(raw=text)
    res = dict(data=data, current_week=None, total_weeks=data.get("total_weeks"))
    start = data.get("start")
    if start:
        res["current_week"] = days_between(str(start), today) // 7 + 1
    for m in data.get("milestones", []) or []:
        if m.get("due"):
            m["days_left"] = -days_between(str(m["due"]), today)
    return res


def collect_activity(today: dt.date) -> dict:
    out = {}
    for days in (14, 30):
        since = (today - dt.timedelta(days=days)).isoformat()
        counts: dict[str, int] = {}
        for name in git("log", "--all", f"--since={since}", "--format=%an").splitlines():
            counts[name] = counts.get(name, 0) + 1
        out[f"last_{days}_days"] = dict(sorted(counts.items(), key=lambda kv: -kv[1]))
    return out


def run_checks(python: str) -> dict:
    res = dict(checkout=git("rev-parse", "--abbrev-ref", "HEAD"), checkout_sha=git("rev-parse", "--short", "HEAD"))
    try:
        r = subprocess.run([python, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider"], cwd=ROOT,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
        out = r.stdout + r.stderr
        summary = next((ln.strip("= ").strip() for ln in reversed(out.splitlines())
                        if re.search(r"\b(passed|failed|error|no tests ran)\b", ln)), None)
        counts = {k: int(v) for v, k in re.findall(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed)", summary or "")}
        res["pytest"] = dict(exit_code=r.returncode, summary=summary, counts=counts,
                             failed_tests=sorted(set(re.findall(r"^FAILED (\S+)", out, re.M)))[:30])
        res["missing_modules"] = sorted(set(re.findall(r"No module named '([^']+)'", out)))
    except subprocess.TimeoutExpired:
        res["pytest"] = dict(exit_code=None, summary="timeout after 1800 s")
        res["missing_modules"] = []
    r = subprocess.run([python, str(ROOT / "scripts" / "gen_schemas.py"), "--check"], cwd=ROOT,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    res["gen_schemas_check"] = dict(exit_code=r.returncode, output=(r.stdout + r.stderr).strip()[-500:])
    return res


def build(base_ref: str | None, with_checks: bool, python: str, previous: Path | None,
          today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    warnings: list[str] = []
    if git("rev-parse", "--is-shallow-repository") == "true":
        warnings.append("shallow clone: history, ahead/behind and activity counts are incomplete")
    if not git("remote"):
        warnings.append("no git remote: only local refs")
    base = resolve_base(base_ref, warnings)
    base_date = git("log", "-1", "--format=%cs", base)
    branches, only_on_branches = collect_branches(base, today)
    refs = [b["name"] for b in branches]

    readme_md = show(base, "README.md") or ""
    readme_src, readme_date = newest_ref("README.md", base, refs) if readme_md else (None, None)
    planned = planned_dirs_from_readme(readme_md)

    snap = dict(
        schema=SCHEMA, generated_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        today=today.isoformat(), warnings=warnings,
        base=dict(ref=base, sha=git("rev-parse", "--short", base), last_commit=base_date,
                  days_since_last_commit=days_between(base_date, today)),
        checkout=dict(ref=git("rev-parse", "--abbrev-ref", "HEAD"), sha=git("rev-parse", "--short", "HEAD"),
                      dirty_files=len(git("status", "--porcelain").splitlines())),
        tags=[dict(name=n, sha=s, date=d) for n, s, d in
              (ln.split(" ") for ln in git("for-each-ref", "--format=%(refname:short) %(objectname:short) "
                                                           "%(creatordate:short)", "refs/tags").splitlines() if ln)],
        branches=branches,
        unmerged_branches=[b["name"] for b in branches if b["ahead"]],
        top_level_dirs=git("ls-tree", "--name-only", base).splitlines(),
        top_level_dirs_only_on_branches=only_on_branches,
        planned_dirs=[dict(name=d, on_base=exists_on(base, d), on_branches=[r for r in refs if exists_on(r, d)])
                      for d in planned],
        plans=collect_plans(base, refs),
        readme=dict(base_sha=git("rev-parse", "--short", f"{base}:README.md", check=False) or None,
                    newest_ref=readme_src, newest_change=readme_date, base_is_newest=readme_src == base,
                    **readme_facts(readme_md)),
        decisions=[], decision_mentions=[],
        milestones=collect_milestones(base, today, warnings),
        activity=collect_activity(today),
        checks=run_checks(python) if with_checks else None,
        changes_since_previous=None,
    )
    for ln in git("grep", "-n", "TODO(decision)", base, check=False).splitlines():
        _, file, line, text = ln.split(":", 3)
        d = dict(file=file, line=int(line), text=text.strip())
        # a marker is "TODO(decision): <question>"; other lines only refer to one
        snap["decisions" if "TODO(decision):" in text else "decision_mentions"].append(d)
    if previous and previous.exists():
        try:
            prev = json.loads(previous.read_text(encoding="utf-8"))
            ch = diff_snapshots(prev, snap)
            if ch["base_before"] and git_ok("cat-file", "-e", f"{ch['base_before']}^{{commit}}"):
                ch["commits_on_base_since"] = int(git("rev-list", "--count", f"{ch['base_before']}..{base}"))
            snap["changes_since_previous"] = ch
        except (ValueError, KeyError) as e:
            warnings.append(f"previous snapshot {previous} not usable: {e}")
    elif previous:
        warnings.append(f"no previous snapshot at {previous}: first audit")
    return snap


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", help="base ref (default: origin/main, else main)")
    ap.add_argument("--run-checks", action="store_true", help="run pytest and gen_schemas.py --check")
    ap.add_argument("--python", default=sys.executable, help="interpreter for the checks (default: this one)")
    ap.add_argument("--out", type=Path, help="write the JSON here (default: stdout)")
    ap.add_argument("--previous", type=Path, help="previous snapshot, for changes_since_previous")
    a = ap.parse_args()
    snap = build(a.base, a.run_checks, a.python, a.previous)
    text = json.dumps(snap, ensure_ascii=False, indent=2)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text + "\n", encoding="utf-8")
        print(f"snapshot -> {a.out} ({len(snap['warnings'])} warning(s))")
    else:
        print(text)


if __name__ == "__main__":
    main()
