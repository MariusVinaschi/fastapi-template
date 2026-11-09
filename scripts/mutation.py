"""CLI behind just mutate and just mutate-changed: mutmut against this checkout's test database."""

import argparse
import ast
import fnmatch
import subprocess
import sys
import tomllib
from collections.abc import Iterable
from pathlib import Path

from scripts.environment import UNPROVISIONED, runtime_environment

ROOT = Path(__file__).resolve().parents[1]
MUTMUT = [sys.executable, "-m", "mutmut"]
# Statuses needing no follow-up; every other one is reported.
RESOLVED = frozenset({"killed", "not checked", "skipped", "caught by type check"})


def excluded_patterns(root: Path) -> list[str]:
    config = tomllib.loads((root / "pyproject.toml").read_text())
    return config["tool"]["mutmut"].get("do_not_mutate", [])


def defines_functions(source: str) -> bool:
    """mutmut only mutates function bodies, and a filter matching no mutant aborts the run."""
    return any(isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) for node in ast.walk(ast.parse(source)))


def mutable(path: str, root: Path, excluded: list[str]) -> bool:
    # Package __init__ modules here only re-export.
    if not path.startswith("app/") or not path.endswith(".py") or path.endswith("__init__.py"):
        return False
    if any(fnmatch.fnmatch(path, pattern) for pattern in excluded):
        return False
    file = root / path
    return file.is_file() and defines_functions(file.read_text())


def mutant_filter(path: str) -> str:
    return path.removesuffix(".py").replace("/", ".") + ".*"


def targets(paths: Iterable[str], root: Path, excluded: list[str]) -> list[str]:
    return [mutant_filter(path) for path in sorted(set(paths)) if mutable(path, root, excluded)]


def git(root: Path, *args: str) -> list[str]:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout.splitlines()


def changed_paths(root: Path, base: str) -> list[str]:
    """Committed, staged, unstaged and untracked changes since the branch left base."""
    fork_point = git(root, "merge-base", base, "HEAD")[0]
    return git(root, "diff", "--name-only", "--diff-filter=d", fork_point) + git(
        root, "ls-files", "--others", "--exclude-standard"
    )


def unresolved(results: str, filters: list[str]) -> list[str]:
    """Mutants from `mutmut results` output that match filters and still need attention."""
    names = []
    for line in results.splitlines():
        name, _, status = line.strip().rpartition(": ")
        if status not in RESOLVED and any(fnmatch.fnmatchcase(name, pattern) for pattern in filters):
            names.append(name)
    return names


def mutmut_environment(root: Path) -> dict[str, str]:
    # mutants/ has no .env.worktree, so its conftest gets this checkout's coordinates
    # explicitly. Non-test values: that conftest applies the test overrides itself.
    return runtime_environment(root) | {UNPROVISIONED: "1"}


def report(root: Path, filters: list[str], env: dict[str, str]) -> int:
    results = subprocess.run([*MUTMUT, "results"], cwd=root, env=env, check=True, capture_output=True, text=True).stdout
    names = unresolved(results, filters)
    for name in names:
        subprocess.run([*MUTMUT, "show", name], cwd=root, env=env, check=True)
    if names:
        print(f"\n{len(names)} mutant(s) not killed. For each, make a test fail on it or justify it as equivalent.")
        return 1
    print("\nEvery mutant was killed.")
    return 0


def run(root: Path, filters: list[str]) -> int:
    env = mutmut_environment(root)
    # Serial: integration tests share one test database.
    code = subprocess.run([*MUTMUT, "run", "--max-children", "1", *filters], cwd=root, env=env).returncode
    return code or report(root, filters, env)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    changed = commands.add_parser("changed", help="mutate app/ modules changed since the merge base")
    changed.add_argument("--base", default="main")
    selected = commands.add_parser("run", help="mutate the given mutmut name filters")
    selected.add_argument("filters", nargs="+")
    args = parser.parse_args()
    if args.command == "run":
        return run(ROOT, args.filters)
    filters = targets(changed_paths(ROOT, args.base), ROOT, excluded_patterns(ROOT))
    if not filters:
        print(f"No mutable app/ module changed since {args.base}.")
        return 0
    return run(ROOT, filters)


if __name__ == "__main__":
    sys.exit(main())
