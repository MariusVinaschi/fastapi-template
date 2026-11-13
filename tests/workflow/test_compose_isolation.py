"""Docker Compose must see only .env and the published ports, never the host settings."""

import tomllib
from pathlib import Path

from scripts.workflow import generated_environment

ROOT = Path(__file__).resolve().parents[2]
# Host-only variables Compose may inherit: tooling, and the ports it publishes.
COMPOSE_MAY_SEE = {
    "UV_PYTHON",
    "ENV_PROVIDER",
    "DEV_DB_PORT",
    "DOCKER_DB_PORT",
    "DOCKER_API_PORT",
    "PREFECT_SERVER_PORT",
}


def test_compose_task_unsets_every_host_setting(tmp_path):
    config = tomllib.loads((ROOT / "mise.toml").read_text())
    exported = {key for key in config["env"] if key != "_"}
    exported |= set(generated_environment(tmp_path)) | {"WORKTREE_READY"}
    unset = {key for key, value in config["tasks"]["compose"]["env"].items() if value is False}
    assert exported - COMPOSE_MAY_SEE - unset == set()


def test_docker_tasks_go_through_the_isolated_compose_task():
    tasks = tomllib.loads((ROOT / "mise.toml").read_text())["tasks"]
    for name, task in tasks.items():
        steps = task.get("run", [])
        for step in [steps] if isinstance(steps, str) else steps:
            if isinstance(step, str):
                assert "docker compose" not in step or name == "compose", name
