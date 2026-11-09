from pathlib import Path

from scripts.mutation import ROOT, excluded_patterns, targets, unresolved

FUNCTION = "def check(value):\n    return value > 0\n"


def write(root: Path, path: str, source: str) -> str:
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(source)
    return path


def test_targets_map_changed_app_modules_to_mutant_filters(tmp_path):
    service = write(tmp_path, "app/domains/users/service.py", FUNCTION)

    assert targets([service, service], tmp_path, []) == ["app.domains.users.service.*"]


def test_targets_skip_files_mutmut_would_not_mutate(tmp_path):
    paths = [
        write(tmp_path, "tests/test_service.py", FUNCTION),
        write(tmp_path, "app/domains/users/__init__.py", FUNCTION),
        write(tmp_path, "app/domains/users/models.py", FUNCTION),
        write(tmp_path, "app/domains/users/exceptions.py", "class UserError(Exception):\n    pass\n"),
        write(tmp_path, "app/README.md", "notes"),
        "app/domains/users/deleted.py",
    ]

    assert targets(paths, tmp_path, ["app/domains/*/models.py"]) == []


def test_unresolved_keeps_unkilled_mutants_inside_the_filters():
    results = "\n".join(
        [
            "    app.domains.users.service.x_check__mutmut_1: killed",
            "    app.domains.users.service.x_check__mutmut_2: survived",
            "    app.domains.users.service.x_check__mutmut_3: no tests",
            "    app.domains.users.service.x_check__mutmut_4: timeout",
            "    app.domains.users.service.x_check__mutmut_5: caught by type check",
            "    app.domains.sessions.service.x_rotate__mutmut_1: not checked",
            "    app.domains.sessions.service.x_rotate__mutmut_2: survived",
        ]
    )

    assert unresolved(results, ["app.domains.users.service.*"]) == [
        "app.domains.users.service.x_check__mutmut_2",
        "app.domains.users.service.x_check__mutmut_3",
        "app.domains.users.service.x_check__mutmut_4",
    ]


def test_repository_exclusions_are_read_from_mutmut_config():
    assert "app/domains/*/models.py" in excluded_patterns(ROOT)
