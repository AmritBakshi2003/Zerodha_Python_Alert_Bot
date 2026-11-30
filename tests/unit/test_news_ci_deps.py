"""CI must install every package imported at dashboard app module load."""

from __future__ import annotations

import ast
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[2]


def _extras() -> set[str]:
    with (ROOT / "pyproject.toml").open("rb") as handle:
        project = tomllib.load(handle)["project"]
    extras = project["optional-dependencies"]
    deps = set(project["dependencies"]) | {dep for name in ("dev", "ui") for dep in extras[name]}
    return {dep.split(">=")[0].split("<")[0].lower() for dep in deps}


def _module_level_imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0].lower() for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0].lower())
    return roots


def test_app_imports_are_covered_by_dev_extra() -> None:
    extras = _extras()
    app_root = ROOT / "src" / "kite_alerts"
    for path in [app_root / "ui" / "app.py", app_root / "news" / "worker.py"]:
        imported = _module_level_imports(path)
        external = {
            name
            for name in imported
            if name
            not in {
                "kite_alerts",
                "__future__",
                "typing",
                "pathlib",
                "collections",
                "contextlib",
                "dataclasses",
                "logging",
                "asyncio",
                "os",
                "tempfile",
                "uuid",
                "json",
                "threading",
                "math",
                "re",
                "time",
                "sys",
                "platform",
                "datetime",
                "email",
                "sqlite3",
                "base64",
                "itertools",
            }
        }
        missing = {name for name in external if name not in extras and name != "fastapi"}
        assert not missing, (path.name, missing, sorted(extras))
