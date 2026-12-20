"""CLI behind mise run mutate-diff: mutmut on exactly the mutants of app/ functions changed since a base.

Mutant selection asks mutmut itself (its config, mutant generation and naming).
Those are internal APIs, so pyproject.toml pins mutmut to one minor version.
mutmut reads its config from the working directory: the repository root.
"""

import argparse
import ast
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from mutmut.configuration import config
from mutmut.mutation.file_mutation import mutate_file_contents
from mutmut.utils.format_utils import get_mutant_name

ROOT = Path(__file__).resolve().parents[1]
MUTMUT = [sys.executable, "-m", "mutmut"]
# mutmut maps tests to functions once and only adds new tests later; rebuilding
# the map each run keeps a local verdict identical to a fresh CI one.
STATS = Path("mutants/mutmut-stats.json")
HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
# Statuses needing no follow-up; any other one fails the run.
RESOLVED = frozenset({"killed", "skipped", "caught by type check"})


@dataclass
class Selection:
    mutants: list[str] = field(default_factory=list)
    # Changed code mutmut never mutates: module level, class bodies, functions under if/try.
    unmutated: dict[str, list[int]] = field(default_factory=dict)


def hunk_lines(start: int, count: int) -> set[int]:
    # A pure deletion has no new line: it changes the code around the line before it.
    return set(range(start, start + count)) if count else {max(start, 1)}


def changed_lines(diff: str) -> dict[str, set[int]]:
    """New-side line numbers per file from a `git diff -U0` output."""
    changes: dict[str, set[int]] = {}
    path = ""
    body = 0
    for line in diff.splitlines():
        if body:
            # Hunk content can itself start with "+++ " or "@@": skip it by count.
            body -= not line.startswith("\\")
        elif line.startswith("+++ "):
            # A deleted file's new side is /dev/null: nothing to mutate.
            path = line.removeprefix("+++ b/") if line.startswith("+++ b/") else ""
        elif match := HUNK.match(line):
            removed, start, added = int(match[1] or 1), int(match[2]), int(match[3] or 1)
            body = removed + added
            changes.setdefault(path, set()).update(hunk_lines(start, added))
    changes.pop("", None)
    return changes


def git(root: Path, *args: str) -> str:
    command = ["git", "-c", "core.quotepath=off", *args]
    return subprocess.run(command, cwd=root, check=True, capture_output=True, text=True).stdout


def diff_lines(root: Path, base: str) -> dict[str, set[int]]:
    """Committed, staged, unstaged and untracked app/ changes since the branch left base."""
    fork_point = git(root, "merge-base", "--end-of-options", base, "HEAD").strip()
    # Without rename detection, moved code counts as new and is mutated.
    diff = git(root, "diff", "-U0", "--no-color", "--no-ext-diff", "--no-renames", fork_point, "--", "app/")
    changes = changed_lines(diff)
    for path in git(root, "ls-files", "--others", "--exclude-standard", "--", "app/").splitlines():
        changes[path] = set(range(1, len((root / path).read_bytes().splitlines()) + 1))
    return changes


def first_line(node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    return min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)])


def function_spans(source: str, filename: str = "<source>") -> list[tuple[str, int, int]]:
    """mutmut's mangled name and line span of each function it mutates.

    It mutates module-level functions and the methods of module-level classes;
    anything nested is part of its enclosing function.
    """
    spans = []
    for node in ast.parse(source, filename).body:
        if isinstance(node, FUNCTIONS):
            spans.append((f"x_{node.name}", first_line(node), node.end_lineno or node.lineno))
        elif isinstance(node, ast.ClassDef):
            spans += [
                (f"xǁ{node.name}ǁ{item.name}", first_line(item), item.end_lineno or item.lineno)
                for item in node.body
                if isinstance(item, FUNCTIONS)
            ]
    return spans


def code_lines(source: str, lines: set[int]) -> list[int]:
    """Lines holding code, leaving out blank and comment-only ones."""
    text = source.splitlines()
    return sorted(line for line in lines if line <= len(text) and text[line - 1].strip().partition("#")[0])


def select_file(path: str, source: str, lines: set[int], selection: Selection) -> None:
    spans = function_spans(source, path)
    changed = {name for name, start, end in spans if any(start <= line <= end for line in lines)}
    selection.mutants += [
        get_mutant_name(Path(path), name)
        for name in mutate_file_contents(path, source).mutant_names
        if name.partition("__mutmut_")[0] in changed
    ]
    outside = code_lines(source, {line for line in lines if not any(s <= line <= e for _, s, e in spans)})
    if outside:
        selection.unmutated[path] = outside


def select(root: Path, changes: dict[str, set[int]]) -> Selection:
    selection = Selection()
    for path, lines in sorted(changes.items()):
        if config().should_mutate(path) and (root / path).is_file():
            select_file(path, (root / path).read_text(encoding="utf-8"), lines, selection)
    return selection


def unresolved(results: str, names: list[str]) -> list[str]:
    """Mutants among names that `mutmut results --all true` does not report as resolved."""
    status = dict(line.strip().rpartition(": ")[::2] for line in results.splitlines() if ": " in line)
    return [name for name in names if status.get(name) not in RESOLVED]


def report(root: Path, names: list[str]) -> int:
    command = [*MUTMUT, "results", "--all", "true"]
    results = subprocess.run(command, cwd=root, check=True, capture_output=True, text=True).stdout
    missed = unresolved(results, names)
    for name in missed:
        # A failing diff display must not hide the verdict below.
        subprocess.run([*MUTMUT, "show", name], cwd=root)
    if missed:
        print(f"\n{len(missed)} of {len(names)} mutant(s) not killed.")
        return 1
    print(f"\nAll {len(names)} mutant(s) killed.")
    return 0


def run(root: Path, base: str) -> int:
    selection = select(root, diff_lines(root, base))
    for path, lines in selection.unmutated.items():
        print(f"Changed but not mutable by mutmut: {path}:{','.join(map(str, lines))}")
    if not selection.mutants:
        print(f"No mutant in app/ functions changed since {base}.")
        return 0
    print(f"{len(selection.mutants)} mutant(s) in app/ functions changed since {base}.", flush=True)
    # Named mutants are always re-tested, so the map is the only cache to clear.
    (root / STATS).unlink(missing_ok=True)
    # Serial: integration tests share one test database.
    code = subprocess.run([*MUTMUT, "run", "--max-children", "1", *selection.mutants], cwd=root).returncode
    if code:
        print(f"mutmut run failed with exit code {code}; see its output above.")
        return code
    return report(root, selection.mutants)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", default="main", help="branch or commit to diff against")
    base = parser.parse_args().base
    os.chdir(ROOT)
    try:
        return run(ROOT, base)
    except subprocess.CalledProcessError as error:
        print(f"{' '.join(error.cmd)} failed:\n{error.stderr or ''}", file=sys.stderr)
        return 2
    except SyntaxError as error:
        # Only the changed sources are parsed under their app/ path.
        if not str(error.filename).startswith("app/"):
            raise
        print(f"Cannot parse changed file {error.filename}: {error}", file=sys.stderr)
        return 2
    except (OSError, UnicodeDecodeError) as error:
        print(f"Cannot read a changed file: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
