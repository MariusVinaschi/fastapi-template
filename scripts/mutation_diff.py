"""CLI behind just mutate-diff: mutmut on exactly the mutants of app/ functions changed since a base."""

import argparse
import ast
import re
import subprocess
import sys
from pathlib import Path

from mutmut.configuration import config
from mutmut.mutation.file_mutation import mutate_file_contents
from mutmut.utils.format_utils import get_mutant_name

ROOT = Path(__file__).resolve().parents[1]
MUTMUT = [sys.executable, "-m", "mutmut"]
HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
# Statuses needing no follow-up; any other one fails the run.
RESOLVED = frozenset({"killed", "skipped", "caught by type check"})


def hunk_lines(start: int, count: int) -> set[int]:
    # A pure deletion has no new line: it changes the code around the line before it.
    return set(range(start, start + count)) if count else {max(start, 1)}


def changed_lines(diff: str) -> dict[str, set[int]]:
    """New-side line numbers per file from a `git diff -U0` output."""
    changes: dict[str, set[int]] = {}
    path = ""
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line.removeprefix("+++ b/")
        elif match := HUNK.match(line):
            changes.setdefault(path, set()).update(hunk_lines(int(match[1]), int(match[2] or 1)))
    return changes


def git(root: Path, *args: str) -> str:
    command = ["git", "-c", "core.quotepath=off", *args]
    return subprocess.run(command, cwd=root, check=True, capture_output=True, text=True).stdout


def diff_lines(root: Path, base: str) -> dict[str, set[int]]:
    """Committed, staged, unstaged and untracked app/ changes since the branch left base."""
    fork_point = git(root, "merge-base", base, "HEAD").strip()
    changes = changed_lines(git(root, "diff", "-U0", "--no-color", "--no-ext-diff", fork_point, "--", "app/"))
    for path in git(root, "ls-files", "--others", "--exclude-standard", "--", "app/").splitlines():
        changes[path] = set(range(1, len((root / path).read_bytes().splitlines()) + 1))
    return changes


def first_line(node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    return min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)])


def function_spans(source: str) -> list[tuple[str, int, int]]:
    """mutmut's mangled name and line span of each function it mutates.

    It mutates module-level functions and the methods of module-level classes;
    anything nested is part of its enclosing function.
    """
    spans = []
    for node in ast.parse(source).body:
        if isinstance(node, FUNCTIONS):
            spans.append((f"x_{node.name}", first_line(node), node.end_lineno or node.lineno))
        elif isinstance(node, ast.ClassDef):
            spans += [
                (f"xǁ{node.name}ǁ{item.name}", first_line(item), item.end_lineno or item.lineno)
                for item in node.body
                if isinstance(item, FUNCTIONS)
            ]
    return spans


def file_mutants(path: str, source: str, lines: set[int]) -> list[str]:
    changed = {name for name, start, end in function_spans(source) if any(start <= line <= end for line in lines)}
    return [
        get_mutant_name(Path(path), name)
        for name in mutate_file_contents(path, source).mutant_names
        if name.partition("__mutmut_")[0] in changed
    ]


def mutants(root: Path, changes: dict[str, set[int]]) -> list[str]:
    names = []
    for path, lines in sorted(changes.items()):
        if config().should_mutate(path) and (root / path).is_file():
            names += file_mutants(path, (root / path).read_text(), lines)
    return names


def unresolved(results: str, names: list[str]) -> list[str]:
    """Mutants among names that `mutmut results --all true` does not report as resolved."""
    status = dict(line.strip().rpartition(": ")[::2] for line in results.splitlines() if ": " in line)
    return [name for name in names if status.get(name) not in RESOLVED]


def mutmut_output(root: Path, *args: str) -> str:
    return subprocess.run([*MUTMUT, *args], cwd=root, check=True, capture_output=True, text=True).stdout


def report(root: Path, names: list[str]) -> int:
    results = mutmut_output(root, "results", "--all", "true")
    missed = unresolved(results, names)
    for name in missed:
        subprocess.run([*MUTMUT, "show", name], cwd=root, check=True)
    if missed:
        print(f"\n{len(missed)} of {len(names)} mutant(s) not killed.")
        return 1
    print(f"\nAll {len(names)} mutant(s) killed.")
    return 0


def run(root: Path, base: str) -> int:
    names = mutants(root, diff_lines(root, base))
    if not names:
        print(f"No mutant in app/ functions changed since {base}.")
        return 0
    print(f"{len(names)} mutant(s) in app/ functions changed since {base}.", flush=True)
    # Serial: integration tests share one test database.
    code = subprocess.run([*MUTMUT, "run", "--max-children", "1", *names], cwd=root).returncode
    if code:
        print(f"mutmut run failed with exit code {code}; see its output above.")
        return code
    return report(root, names)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", default="main", help="branch or commit to diff against")
    return run(ROOT, parser.parse_args().base)


if __name__ == "__main__":
    sys.exit(main())
