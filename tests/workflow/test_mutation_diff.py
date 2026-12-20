import subprocess
from pathlib import Path

from scripts.mutation_diff import changed_lines, diff_lines, function_spans, mutants, unresolved

SERVICE = """\
LIMIT = 10


def above(value):
    return value > LIMIT


class Checker:
    def below(self, value):
        return value < LIMIT

    async def equal(self, value):
        def nested():
            return value == LIMIT

        return nested()
"""


def git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=root, check=True, capture_output=True
    )


def write(root: Path, path: str, source: str) -> None:
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(source)


def names(found: list[str]) -> set[str]:
    return {name.partition("__mutmut_")[0] for name in found}


def test_changed_lines_reads_new_side_lines_and_pure_deletions():
    diff = "\n".join(
        [
            "+++ b/app/a.py",
            "@@ -3 +3,2 @@",
            "@@ -9,2 +10,0 @@",
            "+++ b/app/b.py",
            "@@ -0,0 +1 @@",
        ]
    )

    assert changed_lines(diff) == {"app/a.py": {3, 4, 10}, "app/b.py": {1}}


def test_function_spans_name_functions_and_methods_as_mutmut_does():
    assert function_spans(SERVICE) == [
        ("x_above", 4, 5),
        ("xǁCheckerǁbelow", 9, 10),
        ("xǁCheckerǁequal", 12, 16),
    ]


def test_mutants_cover_only_functions_the_branch_changed(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    write(tmp_path, "app/service.py", SERVICE)
    write(tmp_path, "app/gone.py", "def gone(value):\n    return value + 1\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "base")
    git(tmp_path, "checkout", "-q", "-b", "feature")

    committed = SERVICE.replace("return value < LIMIT", "return value <= LIMIT")
    write(tmp_path, "app/service.py", committed)
    git(tmp_path, "commit", "-qam", "change below")
    # Unstaged change inside a nested function, and one outside any function.
    write(tmp_path, "app/service.py", committed.replace("value == LIMIT", "value is LIMIT").replace("10", "11"))
    write(tmp_path, "app/fresh.py", "def fresh(value):\n    return value * 2\n")
    write(tmp_path, "app/domains/users/models.py", "def excluded(value):\n    return value - 1\n")
    (tmp_path / "app/gone.py").unlink()

    found = mutants(tmp_path, diff_lines(tmp_path, "main"))

    assert names(found) == {
        "app.service.xǁCheckerǁbelow",
        "app.service.xǁCheckerǁequal",
        "app.fresh.x_fresh",
    }


def test_unresolved_keeps_every_mutant_not_reported_resolved():
    results = "\n".join(
        [
            "    app.a.x_f__mutmut_1: killed",
            "    app.a.x_f__mutmut_2: survived",
            "    app.a.x_f__mutmut_3: no tests",
            "    app.a.x_f__mutmut_4: caught by type check",
            "    app.b.x_g__mutmut_1: survived",
        ]
    )
    selected = ["app.a.x_f__mutmut_1", "app.a.x_f__mutmut_2", "app.a.x_f__mutmut_3", "app.a.x_f__mutmut_4"]

    assert unresolved(results, [*selected, "app.a.x_f__mutmut_5"]) == [
        "app.a.x_f__mutmut_2",
        "app.a.x_f__mutmut_3",
        "app.a.x_f__mutmut_5",
    ]
