"""Which version of a meshbook package is RUNNING (critique C-18).

``importlib.metadata`` answers with what was INSTALLED, which for an
editable install is the version at install time: a family bench that ran
``pip install -e`` at 0.4.2 and then pulled 0.4.3 ran 0.4.3 code that called
itself 0.4.2, so meshbook-cli's preflight refused it (exit 3,
``MESHBOOK_SDK_MISSING``) and every request's User-Agent carried the wrong
number. The running code's own ``pyproject.toml`` is the truth when the
package is imported from a source checkout, so it is read first.

:func:`running_version` is public so meshbook-cli and meshbook-mcp resolve
their own versions by the same rule instead of three copies of it.
Stdlib only; never raises.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

#: Returned when neither a checkout nor installed metadata names a version.
UNKNOWN = "0.0.0+unknown"

_NAME = re.compile(r'^\s*name\s*=\s*["\']([^"\']+)["\']', re.M)
_VERSION = re.compile(r'^\s*version\s*=\s*["\']([^"\']+)["\']', re.M)


def _project_table(text: str) -> dict[str, str]:
    """``[project]`` name and version from a pyproject.toml's text."""
    if sys.version_info >= (3, 11):
        import tomllib

        try:
            project = tomllib.loads(text).get("project") or {}
        except tomllib.TOMLDecodeError:
            return {}
        return {k: str(project[k]) for k in ("name", "version") if k in project}
    # 3.10: no tomllib. Read the [project] table's own lines only.
    m = re.search(r"^\[project\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
    if not m:
        return {}
    body = m.group(1)
    out: dict[str, str] = {}
    for key, rx in (("name", _NAME), ("version", _VERSION)):
        hit = rx.search(body)
        if hit:
            out[key] = hit.group(1)
    return out


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def running_version(dist: str, package_file: str | os.PathLike[str] | None) -> tuple[str, str]:
    """``(version, source)`` of the code at *package_file* (a module's
    ``__file__``) that belongs to distribution *dist*.

    ``source`` is ``"checkout"`` when a ``pyproject.toml`` beside the
    package directory names *dist* (a source checkout or an editable
    install: the code that is running), ``"metadata"`` for an ordinary
    install, ``"unknown"`` when neither answers (version :data:`UNKNOWN`).
    """
    if package_file is not None:
        try:
            pkg_dir = Path(package_file).resolve().parent
            pyproject = pkg_dir.parent / "pyproject.toml"
            if pyproject.is_file():
                table = _project_table(pyproject.read_text(encoding="utf-8"))
                if _normal(table.get("name", "")) == _normal(dist) and table.get("version"):
                    return table["version"], "checkout"
        except (OSError, ValueError, UnicodeDecodeError):
            pass
    try:
        from importlib.metadata import PackageNotFoundError
        from importlib.metadata import version as _pkg_version

        try:
            return _pkg_version(dist), "metadata"
        except PackageNotFoundError:
            pass
    except Exception:  # pragma: no cover - exotic runtimes
        pass
    return UNKNOWN, "unknown"


__all__ = ["UNKNOWN", "running_version"]
