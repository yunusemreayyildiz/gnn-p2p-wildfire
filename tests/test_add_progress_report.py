"""scripts/add_progress_report.py: section validation, ordering, replace and `last` (no git needed)."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import add_progress_report as apr  # noqa: E402


def section(date: str, extra: str = "### Özet\n- bir madde\n") -> str:
    return f"## İlerleme raporu — {date}\n\n**Dönem:** x\n\n{extra}"


def add(path, date, sha="abc1234", replace=False, text=None):
    return apr.add(text if text is not None else section(date), date, sha, replace, path, verify_sha=False)


def test_first_report_creates_file_with_header(tmp_path):
    path = tmp_path / "reports" / "ilerleme-raporu.md"
    assert apr.last(path) is None
    assert add(path, "2026-12-09", "d4cda31") == "added"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# İlerleme raporları\n")
    assert "<!-- progress-report date=2026-12-09 base_sha=d4cda31 -->\n## İlerleme raporu — 2026-12-09" in text
    assert apr.last(path) == {"date": "2026-12-09", "base_sha": "d4cda31"}


def test_sections_are_newest_first_and_kept_intact(tmp_path):
    path = tmp_path / "r.md"
    add(path, "2026-12-09", "aaaaaaa")
    add(path, "2026-12-23", "ccccccc")
    add(path, "2026-12-16", "bbbbbbb")       # out of order: still inserted by date
    text = path.read_text(encoding="utf-8")
    pos = [text.index(f"## İlerleme raporu — {d}") for d in ("2026-12-23", "2026-12-16", "2026-12-09")]
    assert pos == sorted(pos)
    assert text.count("- bir madde") == 3
    assert apr.last(path) == {"date": "2026-12-23", "base_sha": "ccccccc"}
    add(path, "2026-12-30", "ddddddd")
    _, secs = apr.parse_report(path.read_text(encoding="utf-8"))
    assert [s.date for s in secs] == ["2026-12-30", "2026-12-23", "2026-12-16", "2026-12-09"]


def test_same_date_needs_replace(tmp_path):
    path = tmp_path / "r.md"
    add(path, "2026-12-09")
    with pytest.raises(apr.ReportError, match="already exists"):
        add(path, "2026-12-09")
    assert add(path, "2026-12-09", "fffffff", replace=True,
               text=section("2026-12-09", "### Özet\n- yeni\n")) == "replaced"
    text = path.read_text(encoding="utf-8")
    assert "- yeni" in text and "- bir madde" not in text
    assert apr.last(path)["base_sha"] == "fffffff"


def test_replace_without_existing_report_fails(tmp_path):
    with pytest.raises(apr.ReportError, match="no report dated"):
        add(tmp_path / "r.md", "2026-12-09", replace=True)


@pytest.mark.parametrize("text, msg", [
    ("", "empty"),
    ("## İlerleme raporu — 2026-12-10\n", "must start with"),
    ("# İlerleme raporu — 2026-12-09\n", "must start with"),
    (section("2026-12-09", "# Büyük başlık\n"), "only '##' and deeper"),
    (section("2026-12-09", "## İkinci başlık\n"), "only the title"),
    (section("2026-12-09", "<!-- progress-report date=2026-01-01 base_sha=abcdefa -->\n"), "marker"),
])
def test_invalid_sections(tmp_path, text, msg):
    path = tmp_path / "r.md"
    with pytest.raises(apr.ReportError, match=msg):
        add(path, "2026-12-09", text=text)
    assert not path.exists()


def test_headings_in_code_blocks_are_ignored(tmp_path):
    add(tmp_path / "r.md", "2026-12-09", text=section("2026-12-09", "```\n# yorum\n## değil\n```\n"))


@pytest.mark.parametrize("date, sha, msg", [
    ("09.12.2026", "abc1234", "YYYY-MM-DD"),
    ("2026-02-30", "abc1234", "YYYY-MM-DD"),
    ("2026-12-09", "xyz", "hex"),
    ("2026-12-09", "abc12", "hex"),
])
def test_invalid_date_or_sha(tmp_path, date, sha, msg):
    with pytest.raises(apr.ReportError, match=msg):
        apr.add(section(date), date, sha, path=tmp_path / "r.md", verify_sha=False)


def test_crlf_section_is_normalised(tmp_path):
    path = tmp_path / "r.md"
    add(path, "2026-12-09", text=section("2026-12-09").replace("\n", "\r\n"))
    assert b"\r\n" not in path.read_bytes()


def test_cli_last_and_errors(tmp_path, capsys):
    path = tmp_path / "r.md"
    assert apr.main(["--file", str(path), "last"]) == 0
    assert json.loads(capsys.readouterr().out) is None
    draft = tmp_path / "draft.md"
    draft.write_text(section("2026-12-09"), encoding="utf-8")
    assert apr.main(["--file", str(path), "add", str(tmp_path / "missing.md"),
                     "--date", "2026-12-09", "--base-sha", "abc1234"]) == 1
    assert "not found" in capsys.readouterr().err
    assert apr.main(["--file", str(path), "add", str(draft), "--date", "2026-12-09",
                     "--base-sha", "zzzzzzz"]) == 1
    assert "hex" in capsys.readouterr().err
