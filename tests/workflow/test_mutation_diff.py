import subprocess
import sys
from pathlib import Path

import mutmut.configuration
import pytest

from scripts import mutation_diff
from scripts.mutation_diff import Selection, changed_lines, diff_lines, function_spans, select, unresolved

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


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A git repository on a feature branch, holding its own mutmut config."""
    write(tmp_path, "pyproject.toml", '[tool.mutmut]\nsource_paths = ["app"]\ndo_not_mutate = ["app/*/models.py"]\n')
    write(tmp_path, "app/service.py", SERVICE)
    write(tmp_path, "app/gone.py", "def gone(value):\n    return value + 1\n")
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "base")
    git(tmp_path, "checkout", "-q", "-b", "feature")
    # mutmut reads and caches its config from the working directory.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(mutmut.configuration, "_config", None)
    return tmp_path


def test_changed_lines_reads_new_side_lines_and_pure_deletions():
    diff = "\n".join(
        [
            "+++ b/app/a.py",
            "@@ -3 +3,2 @@",
            "-old",
            "+++ looks like a header",
            "+@@ looks like a hunk @@",
            "@@ -9,2 +10,0 @@",
            "-gone",
            "-gone too",
            "+++ /dev/null",
            "@@ -1,2 +0,0 @@",
            "-deleted",
            "-deleted too",
            "+++ b/app/b.py",
            "@@ -0,0 +1 @@",
            "+new",
            "\\ No newline at end of file",
        ]
    )

    assert changed_lines(diff) == {"app/a.py": {3, 4, 10}, "app/b.py": {1}}


def test_function_spans_name_functions_and_methods_as_mutmut_does():
    assert function_spans(SERVICE) == [
        ("x_above", 4, 5),
        ("xǁCheckerǁbelow", 9, 10),
        ("xǁCheckerǁequal", 12, 16),
    ]


def test_select_takes_every_mutant_of_changed_functions_only(repo):
    committed = SERVICE.replace("return value < LIMIT", "return value <= LIMIT")
    write(repo, "app/service.py", committed)
    git(repo, "commit", "-qam", "change below")
    # Unstaged: a nested function, a module constant and a comment.
    unstaged = committed.replace("value == LIMIT", "value is LIMIT").replace("10", "11")
    write(repo, "app/service.py", unstaged + "# trailing note\n")
    write(repo, "app/fresh.py", "def fresh(value):\n    return value * 2\n")
    write(repo, "app/users/models.py", "def excluded(value):\n    return value - 1\n")
    (repo / "app/gone.py").unlink()

    selection = select(repo, diff_lines(repo, "main"))

    assert {name.partition("__mutmut_")[0] for name in selection.mutants} == {
        "app.service.xǁCheckerǁbelow",
        "app.service.xǁCheckerǁequal",
        "app.fresh.x_fresh",
    }
    assert len(selection.mutants) == len(set(selection.mutants))
    assert selection.unmutated == {"app/service.py": [1]}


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


class FakeMutmut:
    """Stands in for the mutmut subprocesses: `run` exits with run_code, `results` prints results."""

    def __init__(self, run_code: int = 0, results: str = ""):
        self.run_code, self.results, self.commands = run_code, results, []

    def __call__(self, command, **kwargs):
        subcommand = command[3]
        self.commands.append(subcommand)
        code = self.run_code if subcommand == "run" else 0
        return subprocess.CompletedProcess(command, code, stdout=self.results if subcommand == "results" else "")


@pytest.fixture
def selected(monkeypatch):
    def choose(*mutants: str) -> None:
        monkeypatch.setattr(mutation_diff, "diff_lines", lambda root, base: {})
        monkeypatch.setattr(mutation_diff, "select", lambda root, changes: Selection(list(mutants)))

    return choose


def use(monkeypatch, fake: FakeMutmut) -> FakeMutmut:
    monkeypatch.setattr(mutation_diff.subprocess, "run", fake)
    return fake


def test_run_passes_when_no_function_changed(selected, monkeypatch, tmp_path):
    selected()
    fake = use(monkeypatch, FakeMutmut())

    assert mutation_diff.run(tmp_path, "main") == 0
    assert fake.commands == []


def test_run_fails_and_shows_each_survivor(selected, monkeypatch, tmp_path):
    selected("app.a.x_f__mutmut_1", "app.a.x_f__mutmut_2")
    results = "    app.a.x_f__mutmut_1: killed\n    app.a.x_f__mutmut_2: survived\n"
    fake = use(monkeypatch, FakeMutmut(results=results))

    assert mutation_diff.run(tmp_path, "main") == 1
    assert fake.commands == ["run", "results", "show"]


def test_run_passes_when_every_mutant_is_killed(selected, monkeypatch, tmp_path):
    selected("app.a.x_f__mutmut_1")
    use(monkeypatch, FakeMutmut(results="    app.a.x_f__mutmut_1: killed\n"))

    assert mutation_diff.run(tmp_path, "main") == 0


def test_run_returns_mutmut_failure_without_a_report(selected, monkeypatch, tmp_path):
    selected("app.a.x_f__mutmut_1")
    fake = use(monkeypatch, FakeMutmut(run_code=3))

    assert mutation_diff.run(tmp_path, "main") == 3
    assert fake.commands == ["run"]


def test_main_reports_a_failed_git_command(repo, monkeypatch, capsys):
    monkeypatch.setattr(mutation_diff, "ROOT", repo)
    monkeypatch.setattr(sys, "argv", ["mutation_diff", "no-such-branch"])

    assert mutation_diff.main() == 2
    assert "merge-base" in capsys.readouterr().err


def test_run_rebuilds_the_test_map_before_mutating(selected, monkeypatch, tmp_path):
    selected("app.a.x_f__mutmut_1")
    write(tmp_path, "mutants/mutmut-stats.json", "{}")
    fake = use(monkeypatch, FakeMutmut(results="    app.a.x_f__mutmut_1: killed\n"))
    real = fake.__call__
    seen = []
    monkeypatch.setattr(
        mutation_diff.subprocess,
        "run",
        lambda command, **kwargs: seen.append((tmp_path / mutation_diff.STATS).exists()) or real(command, **kwargs),
    )

    assert mutation_diff.run(tmp_path, "main") == 0
    assert seen[0] is False


def test_main_reports_an_unparsable_changed_file(repo, monkeypatch, capsys):
    write(repo, "app/broken.py", "def broken(:\n")
    monkeypatch.setattr(mutation_diff, "ROOT", repo)
    monkeypatch.setattr(sys, "argv", ["mutation_diff", "main"])

    assert mutation_diff.main() == 2
    assert "app/broken.py" in capsys.readouterr().err


def test_main_reports_an_unreadable_changed_file(repo, monkeypatch, capsys):
    (repo / "app/latin1.py").write_bytes(b"NAME = '\xe9'\n")
    monkeypatch.setattr(mutation_diff, "ROOT", repo)
    monkeypatch.setattr(sys, "argv", ["mutation_diff", "main"])

    assert mutation_diff.main() == 2
    assert "Cannot read a changed file" in capsys.readouterr().err
