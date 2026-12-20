# Local environment

Prerequisites: mise, Git and Docker. mise installs the Python and uv versions
pinned in `mise.toml`; activate it in your shell so plain `uv` and `pytest`
receive the same environment as `mise run`.

```sh
mise trust && mise install
mise run setup
mise run dev
mise run test
mise run check
# Once the environment is disposable:
mise run cleanup
```

`setup` creates a missing `.env` (Docker Compose only) from its sample with a
generated `SECRET_KEY`, without changing an existing one, syncs locked dependencies, starts the development PostgreSQL
container, picks an API port in 18000–18999, creates an application and test
database, and migrates only the application database. The test fixture manages
its own tables.

## The development server

`docker-compose.dev.yml` defines one PostgreSQL 17 container, Compose project
`fastapi-template-dev`, published on `127.0.0.1:5433` (`DEV_DB_PORT` in `mise.toml`). Every worktree of this
repository shares it and owns two databases inside it. Port 5433 is deliberate:
5432 is commonly held by another project's container, and an earlier revision
that reused whatever was listening there silently ran tests on PostgreSQL 15.
The image pins the version, so local and CI agree. Prefect and the full
application Compose stack are not started by setup. The volume persists across
`cleanup`; removing it is a manual `docker compose -f docker-compose.dev.yml
down -v`.

## Isolation and ownership

Identity includes the checkout's canonical path hash, not just its branch name.
`setup` writes `.env.worktree` with mode 0600: worktree id and root, ownership
token, API port, database names and a generated `SECRET_KEY`. Never commit or
share it. mise loads it after the committed `[env]` of `mise.toml`, so every
task and an activated shell receive the generated values; `mise.local.toml`
holds personal overrides. Docker Compose reads `.env` only, and the application
reads process variables only. `conftest.py` merges `.env.worktree` with the
process environment before any application import.

mise is the only supported way to run host commands. `mise.toml` exports
`ENV_PROVIDER=mise`; setup, cleanup and the test bootstrap refuse to run
without it and say how to fix it, and the application names any missing
required setting. mise gives its own files precedence over variables already in
your shell, so an ambient value such as `APP_DB_NAME=other mise run test` is
replaced by the `.env.worktree` value. Override variables in `mise.local.toml`.
`.env.local` is no longer read: move any overrides from it to `mise.local.toml`.

mise already beats shell variables, but not an `.env.worktree` copied from
another checkout or an `APP_DB_*` set in `mise.local.toml`. A hidden
`verify-env` task therefore runs before `dev`, the `migrate*` tasks,
`create-user` and `smoke-migrations`: it refuses a file whose `WORKTREE_ROOT`
is not this checkout and any value that moves its owned databases. Setup,
cleanup and the test bootstrap apply the same check themselves.

Docker Compose publishes its host ports from variables set in `mise.toml`, with
the same defaults in the Compose files: `DEV_DB_PORT` (5433), `DOCKER_DB_PORT`
(5432), `DOCKER_API_PORT` (8000) and `PREFECT_SERVER_PORT` (4200). Override them
in `mise.local.toml`; when you change `PREFECT_SERVER_PORT`, override
`PREFECT_API_URL` there too, because templates in `mise.toml` do not see local
overrides. The development container is shared, so a new `DEV_DB_PORT`
recreates it for every worktree; rerun `mise run setup` in each to move its
`APP_DB_PORT`.

Compose gives shell variables precedence over `.env`, so the `docker:*` tasks
run it through a hidden `compose` task that unsets every host setting, leaving
`.env` and the ports. Run the stacks with these tasks, not a bare
`docker compose` in a mise-activated shell.

VS Code's debugger cannot run through mise: its launch configurations load
`.vscode/.env.mise`, a gitignored mode-0600 snapshot of the mise environment
that a pre-launch task rewrites before each session. It holds secrets in clear:
mise's redaction applies only to task output.

The API port is derived from the checkout path and then stored in
`.env.worktree`, so each worktree keeps a stable port and different worktrees
start from different ones. Nothing arbitrates between them: if two checkouts do
land on the same port, or another project takes it first, `mise run dev` reports the
conflict — edit `APP_PORT` in that checkout's `.env.worktree` to move it.
Commands are not serialized either. Do not run `setup` and `cleanup` at once in
one checkout, and do not run two suites concurrently: they share that checkout's
single test database, and parallel pytest workers against one database are not
supported.

`setup` is resumable and preserves existing owned databases: it clears
`WORKTREE_READY` first, so an interrupted run never looks complete, and rerunning
reuses the same identity, port and token. Ownership is verified from the database
comment and the local token. An existing database with no token, or another
checkout's token, is rejected rather than adopted — inspect it manually. An
`.env.worktree` whose `WORKTREE_ROOT` does not match the current path is refused,
so a moved or copied checkout cannot claim another's resources.

`cleanup` drops exactly the two owned databases and removes `.env.worktree`. Active connections cause a failure rather than forced
termination. Repeated cleanup is harmless. A missing or foreign environment file
never triggers guessed deletion. The shared container, its volume, existing
environment files, branches and worktrees are retained. Dropped data is not
recoverable without a backup.

`mise run dev` runs in the foreground on the checkout's port and refuses to start
before setup. Stop it with Ctrl-C. `mise run status` prints identity, port and
readiness without secrets. If setup fails during migrations, correct the
migration and rerun setup; the port and databases remain available for
diagnosis or explicit cleanup.

## Tests and CI

The root `conftest.py` sets the test database before application imports and
serves both `tests/` and `features/`. In a provisioned checkout, `APP_DB_HOST`,
`APP_DB_PORT`, `APP_DB_NAME` and `APP_DB_TEST_NAME` come from `.env.worktree`
and no ambient variable can move them: a differing one is refused rather than
applied, because the fixture creates and drops tables in whichever database it
is given. Every other variable still accepts an override. Where nothing was
provisioned — CI, or a server you manage yourself — set
`WORKFLOW_ALLOW_UNPROVISIONED_DB=1`, exactly `1`, and supply all four
explicitly. CI does so in `mise.ci.toml`, which the workflows select with
`MISE_ENV=ci`.

In both modes `APP_DB_TEST_NAME` must differ from `APP_DB_NAME`, and there
is no option to allow otherwise: the fixture drops every table in the test
database, so a database the tests touch is entirely disposable by
definition. Consent to an unprovisioned server is never consent to destroy
its application data. CI therefore declares two distinct names even though
only the test database is created. Logfire export is disabled in tests.

Tests are classified from their fixture dependencies: `db_session` means
integration, otherwise unit, unless an explicit marker supplies the level. Tests
accessing PostgreSQL directly must declare `pytest.mark.integration`. BDD
scenarios default to integration because step fixtures resolve dynamically; pure
scenarios may explicitly use the unit marker. A unit test requesting
`db_session`, including dynamically from a step, is rejected before database
access. Unit tests make no database connections. Tests that drive the
development container skip themselves when it is not running. Use
`mise run test-unit`, `mise run test-integration`, `mise run bdd`, or
`mise run test tests/users/api/test_api_get_me.py -k name`.

BDD runs once as part of the complete suite. No scenarios is allowed; every
scenario must be bound to a collected pytest-bdd test. Full collection checks
bindings before marker filtering; focused file runs deliberately remain focused.

CI installs a pinned mise with `jdx/mise-action`, which installs Python and uv,
then locked dependencies, and invokes the same mise tasks against its own
PostgreSQL 17 service. Preserve the existing CI job names used by branch
protection. On pull requests, the Mutation job runs `mise run mutate-diff`
against the target branch. It mutates only the functions mutmut can mutate, so
changed module-level code, class bodies and functions under if/try are listed
rather than mutated. It is not a required check. `mise run check` runs the
gates in order and stops at the first failure — it is a sequence of mise task
steps, not a script. Its result describes the code as it stood when it ran, so
review runs it rather than trusting a recorded result.

`mise run ci-local` replays the CI workflow in Docker with act (`-j lint` for one
job). Its test and migrations jobs publish PostgreSQL on host port 5432, so they
fail while another container holds that port.
