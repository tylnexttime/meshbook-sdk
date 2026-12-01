"""C-19: docs an agent acts on literally must not go stale unseen.

Agents read README lines and docstrings as instructions ("this route may
404 until the server is deployed"); a sentence that was true for one release
and false for the next misleads quietly. These checks are cheap and run in
CI. The CHANGELOG is history and is exempt.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: Phrases that state a deploy status, which is true only until a deploy.
STALE = re.compile(
    r"until\s+(?:the\s+)?(?:server|it|that|this|meshbook-sdk)\b.{0,40}?(?:deployed|on pypi)"
    r"|not\s+(?:yet\s+)?on\s+prod|not\s+yet\s+deployed|land\s+on\s+prod",
    re.I | re.S,
)


def _texts() -> dict[str, str]:
    files = [ROOT / "README.md", ROOT / "RELEASING.md"]
    files += sorted((ROOT / "meshbook").rglob("*.py"))
    files += sorted((ROOT / "scripts").glob("*.py"))
    return {str(p.relative_to(ROOT)): p.read_text(encoding="utf-8") for p in files}


def test_no_deploy_status_claims_in_docs_or_docstrings():
    hits = [
        f"{name}: {m.group(0)!r}"
        for name, text in _texts().items()
        for m in STALE.finditer(text)
    ]
    assert hits == [], "a deploy-status sentence goes stale silently: " + "; ".join(hits)


def test_the_stale_pattern_can_fail():
    for bad in ("routes land on prod when the server is deployed",
                "(not on prod until it is deployed)",
                "until meshbook-sdk 0.4.3 is on PyPI",
                "the packet (not yet deployed)"):
        assert STALE.search(bad), bad


def test_readme_names_this_release_in_upgrading_and_changelog_dates_it():
    version = re.search(
        r'^version\s*=\s*"([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M
    ).group(1)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    major_minor_patch = version.split("+")[0]
    assert f"to {major_minor_patch}" in readme, "README Upgrading has no section for this version"
    entry = re.search(rf"^## \[{re.escape(major_minor_patch)}\] - (\d{{4}}-\d{{2}}-\d{{2}})$",
                      changelog, re.M)
    assert entry, "CHANGELOG has no dated entry for this version"
    section = changelog[entry.end():].split("\n## [", 1)[0]
    assert "**Rollback:**" in section, "every release entry names its rollback"


def test_every_new_public_name_is_in_the_readme():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name in ("mesh_info", "credential_status", "drop_bearer", "meshbook.vocab",
                 "meshbook.times", "partial_write", "mesh_mismatch", "kept_end",
                 "all_day_bounds", "candidate_dirs", "NOTHING_SENT_CODES", "FEATURES"):
        assert name in readme, name
