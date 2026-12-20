import subprocess
import tomllib
from pathlib import Path

import pytest

from scripts import workflow
from scripts.environment import ENV_FILE, OWNED_KEYS, UNPROVISIONED, worktree_env, write_env


@pytest.fixture
def isolated_setup(tmp_path, monkeypatch):
    # A simulated fresh checkout must not inherit the real worktree's coordinates.
    for key in (*OWNED_KEYS, UNPROVISIONED):
        monkeypatch.delenv(key, raising=False)
    (tmp_path / ".env").write_text("PRESERVED_SETTING=keep-me\n")
    monkeypatch.setattr(workflow, "ensure_server", lambda _: None)
    monkeypatch.setattr(workflow, "provision", lambda *args, **kwargs: None)
    return tmp_path


def test_failed_migration_can_resume_without_replacing_identity_or_environment(isolated_setup, monkeypatch):
    migrations = []

    def migrate(command, **kwargs):
        migrations.append(command)
        if len(migrations) == 1:
            raise subprocess.CalledProcessError(1, command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(workflow.subprocess, "run", migrate)

    with pytest.raises(subprocess.CalledProcessError):
        workflow.setup(isolated_setup)
    interrupted = worktree_env(isolated_setup)
    assert "WORKTREE_READY" not in interrupted

    workflow.setup(isolated_setup)
    recovered = worktree_env(isolated_setup)
    assert recovered == {**interrupted, "WORKTREE_READY": "1"}
    assert (isolated_setup / ".env").read_text() == "PRESERVED_SETTING=keep-me\n"


def test_cleanup_removes_the_generated_environment_and_is_repeatable(isolated_setup, monkeypatch):
    monkeypatch.setattr(workflow.subprocess, "run", lambda command, **kwargs: subprocess.CompletedProcess(command, 0))
    workflow.setup(isolated_setup)
    assert workflow.cleanup(isolated_setup) == 0
    assert not (isolated_setup / ENV_FILE).exists()
    assert workflow.cleanup(isolated_setup) == 0


def test_status_reports_missing_environment_without_guessing(tmp_path):
    assert workflow.status(tmp_path) == 1


def test_rerun_after_dev_port_change_moves_the_checkout_to_the_new_port(isolated_setup, monkeypatch):
    monkeypatch.setattr(workflow.subprocess, "run", lambda command, **kwargs: subprocess.CompletedProcess(command, 0))
    workflow.setup(isolated_setup)
    # mise exports the previous file's port, as it would before the rerun.
    monkeypatch.setenv("APP_DB_PORT", worktree_env(isolated_setup)["APP_DB_PORT"])
    monkeypatch.setenv("DEV_DB_PORT", "15433")
    workflow.setup(isolated_setup)
    assert worktree_env(isolated_setup)["APP_DB_PORT"] == "15433"


def test_setup_warns_about_a_legacy_env_local(isolated_setup, monkeypatch, capsys):
    monkeypatch.setattr(workflow.subprocess, "run", lambda command, **kwargs: subprocess.CompletedProcess(command, 0))
    (isolated_setup / ".env.local").write_text("APP_DB_HOST=localhost\n")
    workflow.setup(isolated_setup)
    assert "move its overrides to mise.local.toml" in capsys.readouterr().err


def test_verify_env_refuses_an_environment_file_from_another_checkout(isolated_setup):
    write_env(isolated_setup / ENV_FILE, {"WORKTREE_ROOT": str(isolated_setup / "elsewhere")})
    with pytest.raises(ValueError, match="another checkout"):
        workflow.verify_env(isolated_setup)


def test_database_tasks_verify_the_environment_first():
    tasks = tomllib.loads((Path(__file__).resolve().parents[2] / "mise.toml").read_text())["tasks"]
    guarded = ["dev", "migrate", "migrate-create", "migrate-down", "migrate-history", "create-user", "smoke-migrations"]
    for name in guarded:
        assert "verify-env" in tasks[name].get("depends", []), name
