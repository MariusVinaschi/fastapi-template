"""CLI behind the mise setup, cleanup and status tasks. Every other task is plain shell."""

import argparse
import secrets
import subprocess
import sys
from pathlib import Path

from scripts.databases import ensure_server, provision
from scripts.environment import (
    ENV_FILE,
    choose_port,
    database_names,
    dev_db_port,
    identity,
    require_mise,
    runtime_environment,
    worktree_env,
    write_env,
)

ROOT = Path(__file__).resolve().parents[1]


def generated_environment(root: Path) -> dict[str, str]:
    worktree_id = identity(root)
    app_name, test_name = database_names(worktree_id)
    return {
        "WORKTREE_ID": worktree_id,
        "WORKTREE_ROOT": str(root.resolve()),
        "WORKTREE_TOKEN": secrets.token_hex(24),
        "APP_PORT": str(choose_port(root)),
        "APP_DB_HOST": "127.0.0.1",
        "APP_DB_PORT": dev_db_port(),
        "APP_DB_NAME": app_name,
        "APP_DB_TEST_NAME": test_name,
        "SECRET_KEY": secrets.token_urlsafe(32),
        "LOGFIRE_SEND_TO_LOGFIRE": "false",
    }


def database_user(env: dict[str, str]) -> str:
    return env.get("APP_DB_USER", "fastapitemplateuser")


LEGACY_OVERRIDES = ".env.local"


def setup(root: Path) -> int:
    # Environment files are bootstrapped by the env-init task setup depends on.
    if (root / LEGACY_OVERRIDES).exists():
        print(f"Warning: {LEGACY_OVERRIDES} is no longer read; move its overrides to mise.local.toml", file=sys.stderr)
    values = worktree_env(root) or generated_environment(root)
    # The container port may have been reconfigured since the first setup.
    values["APP_DB_PORT"] = dev_db_port()
    # Readiness is cleared first so an interrupted setup cannot look complete.
    values.pop("WORKTREE_READY", None)
    write_env(root / ENV_FILE, values)
    ensure_server(root)
    env = runtime_environment(root, regenerated=True)
    provision(database_user(env), database_names(values["WORKTREE_ID"]), values["WORKTREE_TOKEN"])
    subprocess.run(["uv", "run", "--locked", "alembic", "upgrade", "head"], cwd=root, env=env, check=True)
    write_env(root / ENV_FILE, {**values, "WORKTREE_READY": "1"})
    print(f"Ready: {values['WORKTREE_ID']} — http://127.0.0.1:{values['APP_PORT']}")
    return 0


def cleanup(root: Path) -> int:
    values = worktree_env(root)
    if not values:
        print("No managed environment to clean up")
        return 0
    env = runtime_environment(root)
    names = database_names(values["WORKTREE_ID"])
    provision(database_user(env), names, values["WORKTREE_TOKEN"], drop=True)
    (root / ENV_FILE).unlink()
    print(f"Dropped {names[0]} and {names[1]}; the shared development container is retained")
    return 0


def verify_env(root: Path) -> int:
    """Refuse a foreign .env.worktree, or an override that moves this checkout's databases."""
    runtime_environment(root)
    return 0


def status(root: Path) -> int:
    values = worktree_env(root)
    if not values:
        print("No managed environment — run mise run setup")
        return 1
    ready = values.get("WORKTREE_READY") == "1"
    print(f"id={values['WORKTREE_ID']} port={values['APP_PORT']} ready={ready}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["setup", "cleanup", "status", "verify-env"])
    args = parser.parse_args()
    try:
        require_mise()
        commands = {"setup": setup, "cleanup": cleanup, "status": status, "verify-env": verify_env}
        return commands[args.command](ROOT)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"Workflow error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
