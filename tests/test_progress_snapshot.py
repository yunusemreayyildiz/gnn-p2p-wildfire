"""scripts/progress_snapshot.py: parsing of plan documents and snapshot diffs (no git needed)."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import progress_snapshot as ps  # noqa: E402

ROADMAP = """# Roadmap

## Checklist

| # | Task | Phase | Status |
|---|---|---|---|
| 1 | Skeleton | 0 | done: `config.yaml`, `fire_model/` |
| 2 | Spread | 1 | done: `spread.py` + `tests/test_spread.py` (pipe in code: `x|y`) |
| 3 | Hand over | 4 | waiting: decisions in row 13 |
| 4 | Calibrate | 6 | first pass done: `scripts/calibrate_fire_model.py` |
| 5 | Decide fuel | 6 | open (see phase 6) |
| 6 | Hold-out | 6 | not started |
| 7 | Validator | 4 | option A implemented |

## Other table

| Case | Expected |
|---|---|
| Flat | Circle |
"""


@pytest.mark.parametrize("text, status", [
    ("done: x", "done"), ("Done", "done"), ("first pass done: y", "in_progress"), ("in progress", "in_progress"),
    ("started 2026-12-06", "in_progress"), ("waiting: PR", "blocked"), ("blocked by ...", "blocked"),
    ("open (see phase 6)", "open_decision"), ("not started", "not_started"), ("option A implemented", "unknown"),
    ("", "unknown"),
])
def test_classify_status(text, status):
    assert ps.classify_status(text) == status


def test_parse_checklists_finds_only_the_checklist_and_classifies_rows():
    (c,) = ps.parse_checklists(ROADMAP)
    assert c["heading"] == "Checklist"
    assert [it["num"] for it in c["items"]] == [str(i) for i in range(1, 8)]
    assert [it["status"] for it in c["items"]] == ["done", "done", "blocked", "in_progress", "open_decision",
                                                  "not_started", "unknown"]
    assert c["counts"] == {"done": 2, "blocked": 1, "in_progress": 1, "open_decision": 1, "not_started": 1,
                           "unknown": 1}
    row2 = c["items"][1]
    assert row2["status_text"].endswith("(pipe in code: `x|y`)") and row2["phase"] == "1"   # '|' in code kept
    assert row2["paths"] == ["spread.py", "tests/test_spread.py"]


def test_extract_paths_keeps_paths_and_files_only():
    text = "`config.yaml`, `fire_model/`, `--fire-only`, `MAR2021_v0`, `a b.py`, `https://x/y`, `data/x.tif`"
    assert ps.extract_paths(text) == ["config.yaml", "fire_model/", "data/x.tif"]


def test_planned_dirs_and_readme_facts():
    readme = """> **Status:** early development. Next: X.

## Repository layout

```
schemas/schemas.yaml   source of truth

# planned
network_model/         OMNeT++
ml/                    GNN
```

## Open decisions

| Decision | Affects |
|---|---|
| Horizon `H` | Labels |

## Team

| Role | Member |
|---|---|
| Fire | Ada |
| Network | TBD |
"""
    assert ps.planned_dirs_from_readme(readme) == ["network_model/", "ml/"]
    f = ps.readme_facts(readme)
    assert f["status_line"] == "**Status:** early development. Next: X."
    assert f["open_decisions"] == [{"Decision": "Horizon `H`", "Affects": "Labels"}]
    assert f["tbd_count"] == 1 and len(f["team"]) == 2


def test_diff_snapshots_reports_status_branch_tag_and_test_changes():
    def snap(status, branches, tags, tests, base):
        return dict(generated_at="t", base=dict(sha=base), tags=[dict(name=t) for t in tags],
                    branches=[dict(name=b) for b in branches], decisions=[{}] * len(status),
                    checks=dict(pytest=dict(summary=tests)),
                    plans=[dict(path="docs/r.md", checklists=[dict(items=[dict(num=str(i), status=s)
                                                                        for i, s in enumerate(status, 1)])])])
    prev = snap(["done", "blocked"], ["main", "feat/a"], ["v0.1"], "10 passed", "aaa")
    cur = snap(["done", "done", "not_started"], ["main", "feat/b"], ["v0.1", "v0.2"], "12 passed", "bbb")
    d = ps.diff_snapshots(prev, cur)
    assert d["checklist_status_changes"] == [dict(plan="docs/r.md", num="2", before="blocked", after="done")]
    assert d["rows_added"] == ["docs/r.md#3"] and d["rows_removed"] == []
    assert d["branches_added"] == ["feat/b"] and d["branches_removed"] == ["feat/a"] and d["tags_added"] == ["v0.2"]
    assert (d["base_before"], d["base_after"]) == ("aaa", "bbb")
    assert (d["tests_before"], d["tests_after"]) == ("10 passed", "12 passed")
    assert (d["decisions_before"], d["decisions_after"]) == (2, 3)
