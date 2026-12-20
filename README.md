# FastAPI Template — Domain-Driven Design

[![CI](https://github.com/mariusvinaschi/fastapi-template/actions/workflows/ci.yml/badge.svg)](https://github.com/mariusvinaschi/fastapi-template/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/mariusvinaschi/fastapi-template?include_prereleases&label=version)](https://github.com/mariusvinaschi/fastapi-template/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.13+](https://img.shields.io/badge/python-3.13%2B-blue.svg)](https://www.python.org/downloads/)
[![Docker](https://img.shields.io/badge/docker-ready-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)

A production-ready FastAPI template built around **Domain-Driven Design (DDD)** principles. It provides a clean, composable architecture with built-in authentication, authorization, async workers, observability, and a full CI/CD pipeline, ready to be cloned and extended.

---

## Table of Contents

- [Stack](#stack)
- [Features](#features)
- [Architecture](#architecture)
  - [Domain-First Design](#domain-first-design)
  - [Layer Separation](#layer-separation)
  - [Two-Layer Authorization](#two-layer-authorization)
  - [Multi-Stage Dockerfile](#multi-stage-dockerfile)
- [Quick Start](#quick-start)
  - [Prerequisites](#prerequisites)
  - [Local Setup](#local-setup)
  - [Docker Setup](#docker-setup)
  - [Prefect Workers](#prefect-workers)
- [Authentication](#authentication)
- [API Reference](#api-reference)
- [Environment Variables](#environment-variables)
- [Commands](#commands)
- [Tests](#tests)
- [Observability](#observability)
- [CI/CD](#cicd)
- [Versioning & Releases](#versioning--releases)
- [Adding a New Domain](#adding-a-new-domain)
- [License](#license)
- [Author](#author)

---

## Stack

| Layer | Technology |
|---|---|
| API framework | [FastAPI](https://fastapi.tiangolo.com/) |
| ORM | [SQLAlchemy](https://www.sqlalchemy.org/) (async) |
| Database | PostgreSQL 17 |
| Migrations | [Alembic](https://alembic.sqlalchemy.org/) |
| Auth | [AuthX](https://authx.yezz.me/) (JWT access + refresh) + API Key (HMAC-SHA256) |
| Workers | [Prefect](https://www.prefect.io/) |
| Observability | [Pydantic Logfire](https://pydantic.dev/logfire) (OpenTelemetry) |
| Package manager | [uv](https://docs.astral.sh/uv/) |
| Linter / Formatter | [Ruff](https://docs.astral.sh/ruff/) |
| Type checker | [ty](https://github.com/astral-sh/ty) |
| Tools, environment & tasks | [mise](https://mise.jdx.dev/) |
| CI/CD | GitHub Actions |

---

## Features

- **DDD architecture** — business logic in `app/domains/` with zero framework dependencies
- **Composable CRUD mixins** — `List`, `Read`, `Create`, `Update`, `Delete`, `Bulk*` at repository and service levels
- **Two-layer authorization** — permission checks (service, deny-by-default) + query-level data scoping (repository)
- **Request-scoped Unit of Work** — repositories `flush()`, the transaction commits once per request (`get_session`) or per flow (`get_prefect_db_session`)
- **Rate limiting** — [SlowAPI](https://github.com/laurentS/slowapi) middleware wired in, `@limiter.limit(...)` ready on any route (already applied to `/auth/login` and `/auth/refresh`)
- **Password + JWT authentication** — [AuthX](https://authx.yezz.me/) issues short-lived access tokens and long-lived refresh tokens; passwords hashed in `app/domains/users/password.py`
- **Refresh-token rotation & reuse detection** — refresh tokens are persisted per session (`sessions` domain), rotated on every refresh, and a whole token family is revoked if a reused token is detected
- **Configurable token transport** — Bearer headers, HttpOnly cookies (with automatic CSRF protection), or both, via `AUTH_TOKEN_LOCATION`
- **API Key authentication** — `X-API-Key` header, hashed with HMAC-SHA256 for deterministic lookup; takes precedence over JWT when present
- **Async database** — SQLAlchemy async engine with `asyncpg`
- **Prefect workers** — async task execution with a Docker work pool
- **Multi-stage Dockerfile** — one file produces three independent images: `api`, `worker`, `migrations`
- **Full observability** — Logfire with FastAPI and SQLAlchemy instrumentation (cloud or self-hosted OTLP)
- **Automated versioning** — Release Candidates on every merge, stable releases on demand
- **Pre-commit hooks** — Ruff (format + check) and Conventional Commits enforced via [prek](https://prek.j178.dev/)

---

## Architecture

### Domain-First Design

Business logic lives exclusively in `app/domains/` and has **zero dependencies** on FastAPI, Prefect, or any framework. FastAPI and Prefect are adapters that consume the domain — never the other way around.

```
app/domains/
├── base/                   # Shared abstractions
│   ├── authorization.py    # AuthorizationContext, ScopeStrategy
│   ├── exceptions.py
│   ├── factory.py          # Test factory base class
│   ├── filters.py
│   ├── models.py           # Base ORM model + UUID/Timestamp/CreatedBy mixins
│   ├── repository.py       # Composable CRUD repository mixins
│   ├── schemas.py          # Base Pydantic schemas
│   └── service.py          # Composable service mixins
├── users/                  # User domain (example implementation)
│   ├── authorization.py
│   ├── exceptions.py
│   ├── factory.py
│   ├── filters.py
│   ├── models.py           # User, APIKey ORM models
│   ├── password.py         # Password hashing / verification
│   ├── repository.py       # UserRepository, APIKeyRepository
│   ├── schemas.py          # UserRead, UserCreate, UserLogin, TokenPair, APIKeyGenerated…
│   └── service.py          # UserService (authenticate), APIKeyService
└── sessions/               # Refresh-token sessions (rotation + reuse detection)
    ├── authorization.py
    ├── exceptions.py       # InvalidRefreshTokenError, RefreshTokenReuseError
    ├── factory.py
    ├── models.py           # Session ORM model (refresh-token family)
    ├── repository.py
    ├── schemas.py
    └── service.py
```

### Layer Separation

```
app/
├── api/            # HTTP delivery layer (FastAPI routes, dependencies, exceptions)
├── domains/        # Pure business logic (framework-agnostic)
├── workers/        # Async processing (Prefect flows and tasks)
└── infrastructure/ # Cross-cutting concerns (DB, config, observability, middleware)
```

```mermaid
graph LR
    subgraph delivery [Delivery]
        API["API (FastAPI)"]
        Worker["Worker (Prefect)"]
    end
    subgraph domain [Domain]
        Service["Service Layer"]
        Repository["Repository Layer"]
    end
    subgraph infra [Infrastructure]
        DB[(PostgreSQL)]
        Config["Config / Observability"]
    end

    API --> Service
    Worker --> Service
    Service --> Repository
    Repository --> DB
```

### Two-Layer Authorization

This template implements **defense-in-depth authorization** that separates *what actions are allowed* from *what data is visible*.

```
API Route
  └─► Service  (for_user / for_system)
        ├─► Permission Check  — CAN the user perform this action?
        │     ├── _check_general_permissions(action)
        │     └── _check_instance_permissions(action, instance)
        └─► Repository
              └─► Scope Filter  — WHAT data can the user see?
                    └── _apply_user_scope(query)
                          ├── context is None → unfiltered  (system)
                          └── context exists → scope_strategy.apply_scope(query, ctx)
```

**Key components:**

**`AuthorizationContext`** — abstract interface carrying `user_id`, `user_email`, `user_role`.

**`AuthorizationScopeStrategy`** — defines *how* to filter SQL queries per domain:

```python
class APIKeyScopeStrategy(AuthorizationScopeStrategy):
    def apply_scope(self, query: Select, context: AuthorizationContext) -> Select:
        return query.where(self.model.user_id == context.user_id)
```

**Factory methods** make the authorization mode explicit in code:

```python
# All API endpoints — operates with user context
service = UserService.for_user(session, authorization_context)

# Background jobs, webhooks, admin scripts — bypasses all checks
service = UserService.for_system(session)
```

**Security guarantees:**

1. Both layers must be bypassed simultaneously for unauthorized access
2. Filtering happens at the SQL level — unauthorized data never leaves the database
3. `for_system()` makes privileged operations clearly visible in code reviews
4. Type-safe: `apply_scope` never receives a `None` context (the repository guards this)
5. **Deny-by-default permissions** — in user context, only `read` and `list` are allowed out of the box; every other action raises `PermissionDenied` unless the service subclass whitelists it (via `_default_allowed_user_actions` or a `_check_general_permissions` override)
6. `bulk_delete` is scoped at the SQL level too — a user cannot delete rows outside their scope by supplying arbitrary IDs

### Transaction Boundary (Unit of Work)

Repositories never commit. Mutations only `flush()` so changes are visible within the
transaction; the commit happens exactly once, at the boundary that owns the request:

| Boundary | Where | Behavior |
|---|---|---|
| HTTP request | `get_session` (`app/infrastructure/database.py`) | Commit on success, rollback on any exception |
| Prefect flow/task | `get_prefect_db_session` | Same contract; explicit intermediate commits allowed as durable checkpoints before external side-effects |

This makes each HTTP request a single atomic Unit of Work: multiple service calls in one
route either all persist or none do, and services never need to think about transactions.

### Multi-Stage Dockerfile

One repository, one Dockerfile, three independent images:

```bash
docker build --target api        -t myapp:api .
docker build --target worker     -t myapp:worker .
docker build --target migrations -t myapp:migrations .
```

| Target | Content | Entry point |
|---|---|---|
| `api` | Full `app/` | `fastapi run --workers 4` |
| `worker` | `domains/`, `infrastructure/`, `workers/` (no `api/`) | Prefect worker |
| `migrations` | `app/` + `alembic/` | `alembic upgrade head` |

---

## Quick Start

### Prerequisites

- Docker & Docker Compose
- [`mise`](https://mise.jdx.dev/getting-started.html) — installs Python and uv at
  the pinned versions, provides the local environment and runs the tasks.
  [Activate it in your shell](https://mise.jdx.dev/getting-started.html#activate-mise)
  so `uv`, `pytest` and the rest see the same environment as `mise run`.

### Local Setup

```bash
# 1. Clone the repository
git clone https://github.com/mariusvinaschi/fastapi-template.git
cd fastapi-template

# 2. Trust the project config and install Python + uv
mise trust && mise install

# 3. Prepare dependencies, isolated databases, migrations and an API port
mise run setup

# 4. Install git hooks (Ruff + Conventional Commits)
mise run prek-install

# 5. Start the API server
mise run dev
```

`mise.toml` pins Python and uv; there is no `.python-version`. Setup starts the
development PostgreSQL container (PostgreSQL 17 on `127.0.0.1:5433`), then prints the allocated URL (starting at
`http://127.0.0.1:18000`). Use `/docs` for Swagger UI or `/redocs` for ReDoc;
`mise run status` shows the port.

See the [AI development workflow](docs/development/workflow.md) for human
validation gates, worktrees, review and documentation consolidation, and the
[environment guide](docs/development/environment.md) for isolation and cleanup.

### Docker Setup

```bash
# Build all images (api, worker, migrations)
mise run docker:build

# Start all services
mise run docker:up

# View logs
mise run docker:logs

# Stop everything
mise run docker:down
```

**Using a pre-built image from the registry:**

```bash
export API_IMAGE=ghcr.io/mariusvinaschi/fastapi-template/api:latest
mise run docker:up:registry
```

### Prefect Workers

To run the full stack with Prefect locally:

```bash
# 1. Start Prefect services (server + UI at http://localhost:4200)
mise run docker:up:prefect

# 2. Start the app and worker
mise run docker:up:app

# 3. Initialize Prefect (work pool + SQLAlchemy block)
#    mise.toml points PREFECT_API_URL at localhost:4200 with the default login;
#    if you changed PREFECT_LOGIN_* in .env, override them in mise.local.toml.
mise run init-prefect

# 4. Build the worker image
mise run docker:build:worker

# 5. Deploy flows
mise exec -- prefect deploy --all

# 6. Trigger runs from the Prefect UI or CLI
```

Two flows are defined in `prefect.yaml`: `create-user-flow` and `web-scrapper-flow`.

**Development shortcut** — instead of steps 4–5, serve the flows in a local process
(no Docker rebuild, deployment names stay identical):

```bash
mise run serve-flows
```

---

## Authentication

Authentication is handled by **[AuthX](https://authx.yezz.me/)** (password + JWT) with an
optional **API Key** path for machine-to-machine access. There is no third-party identity
provider — users and credentials live in your own database.

### Password + JWT flow

```
POST /api/v1/auth/login    email + password        →  access token + refresh token
POST /api/v1/auth/refresh  valid refresh token     →  new access + refresh (rotated)
POST /api/v1/auth/logout   valid refresh token     →  refresh-token family revoked
```

- **Access token** — short-lived (`AUTH_ACCESS_TOKEN_EXPIRES_MINUTES`, default 15 min), sent on every request.
- **Refresh token** — long-lived (`AUTH_REFRESH_TOKEN_EXPIRES_DAYS`, default 7 days), persisted in the `sessions` domain.
- **Rotation + reuse detection** — each refresh issues a new token and invalidates the old one. If an already-used refresh token is replayed, the entire token family is revoked (`RefreshTokenReuseError`).

### Token transport

`AUTH_TOKEN_LOCATION` controls where tokens are read from:

| Value | Behavior |
|---|---|
| `headers` (default) | `Authorization: Bearer <token>` |
| `cookies` | HttpOnly cookies + automatic **CSRF protection** |
| `headers,cookies` | Both accepted |

### API Key

Send an `X-API-Key` header to authenticate as the key's owner. Keys are stored hashed
(HMAC-SHA256, signed with `SECRET_KEY`) and an API key **takes precedence over JWT** when both
are present. Each user has at most one key, generate or revoke it via `POST`/`DELETE`
`/me/api-key`.

---

## Environment Variables

The host and Docker read their environment from different places, so each keeps
the hostnames it can resolve:

| File | Read by | Purpose |
|---|---|---|
| `mise.toml` `[env]` | Every `mise run` task, and your shell once mise is activated | Committed, non-secret local defaults (DB credentials of the dev container, Prefect on `localhost`, default user) |
| `.env.worktree` | mise (loaded last), pytest bootstrap | Generated by `mise run setup`: identity, databases, port and a local `SECRET_KEY` — mode 0600, gitignored |
| `mise.local.toml` | mise | Your personal overrides and secrets (e.g. `LOGFIRE_TOKEN`) — gitignored |
| `mise.ci.toml` | mise in CI (`MISE_ENV=ci`) | CI database coordinates, layered on `mise.toml` |
| `.env` | Docker Compose only | Shared secrets + Docker service hostnames (`APP_DB_HOST=dbapp`); created from `.env.sample` with a generated `SECRET_KEY` by `mise run env-init` (part of setup) |

The application reads only process variables: mise provides them on the host and
Docker Compose injects `.env` into containers. Host commands run outside mise
stop with a message saying so. mise masks secret values (`*_PASSWORD`,
`*_TOKEN`, `*_AUTH_STRING`, `SECRET_KEY`) in task output; the VS Code debugger
snapshot `.vscode/.env.mise` holds them in clear.

**Upgrading from `.env.local`:** it is no longer read. Move its overrides to
`mise.local.toml`, then delete it.

Host ports published by Docker Compose are set in `mise.toml` and can be
overridden in `mise.local.toml`: `DEV_DB_PORT` (5433), `DOCKER_DB_PORT` (5432),
`DOCKER_API_PORT` (8000), `PREFECT_SERVER_PORT` (4200, override `PREFECT_API_URL`
with it). The `docker:*` tasks hide the host settings from Compose, so the
stacks see only `.env` and these ports.

```toml
# mise.local.toml — example personal overrides
[env]
LOGFIRE_SEND_TO_LOGFIRE = "true"
LOGFIRE_TOKEN = "your-write-token"
```

| Command | DB endpoint used |
|---|---|
| `mise run dev`, `mise run migrate`, `mise run test` | `127.0.0.1:5433` (via `.env.worktree`) |
| `docker compose up` | `dbapp:5432` (via `.env` only) |
| A database client | `127.0.0.1:5433`, database name from `mise run status` |

**Rule of thumb:** Docker problem → check `.env`. Local problem → `mise env`, then `.env.worktree` and `mise.local.toml`.

Variables are grouped by category below.

### Database

| Variable | Docker (`.env`) | Host (mise) | Description |
|---|---|---|---|
| `APP_DB_NAME` | `fastapitemplatedb` | generated (`.env.worktree`) | PostgreSQL database name |
| `APP_DB_USER` | `fastapitemplateuser` | `fastapitemplateuser` | PostgreSQL user |
| `APP_DB_PASSWORD` | `fastapitemplatepassword` | `fastapitemplatepassword` | PostgreSQL password |
| `APP_DB_HOST` | `dbapp` | `127.0.0.1` (`.env.worktree`) | PostgreSQL host |
| `APP_DB_PORT` | `5432` | `5433` (`.env.worktree`) | PostgreSQL port |

### Secrets

| Variable | Default | Description |
|---|---|---|
| `SECRET_KEY` | — (required) | Signs API key hashes. Generate with `python -c "import secrets; print(secrets.token_urlsafe(32))"` |

### Authentication (AuthX / JWT)

| Variable | Default | Description |
|---|---|---|
| `AUTH_JWT_SECRET_KEY` | — | Signing key for access/refresh JWTs. Falls back to `SECRET_KEY` when empty |
| `AUTH_TOKEN_LOCATION` | `headers` | Token transport: `headers`, `cookies`, or `headers,cookies` |
| `AUTH_ACCESS_TOKEN_EXPIRES_MINUTES` | `15` | Access token lifetime |
| `AUTH_REFRESH_TOKEN_EXPIRES_DAYS` | `7` | Refresh token lifetime |
| `AUTH_COOKIE_SECURE` | `true` | `Secure` flag on auth cookies (cookie mode only) |
| `AUTH_COOKIE_SAMESITE` | `lax` | `SameSite` policy on auth cookies (cookie mode only) |

> CSRF protection is enabled automatically whenever `AUTH_TOKEN_LOCATION` includes `cookies`.


### CORS

| Variable | Default | Description |
|---|---|---|
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated list of allowed origins |

### Default User

| Variable | Default | Description |
|---|---|---|
| `DEFAULT_USER` | `admin@admin.com` | Email of the default user created by `mise run create-user` |
| `DEFAULT_USER_ROLE` | `admin` | Role assigned to the default user |
| `DEFAULT_USER_PASSWORD` | `changeme123` | Password for the default user |

### Prefect

| Variable | Default | Description |
|---|---|---|
| `PREFECT_API_URL` | `http://prefect-server:4200/api` (host: `http://localhost:4200/api`) | Prefect server URL |
| `PREFECT_LOGIN_USER` | `prefectuser` | Prefect UI username |
| `PREFECT_LOGIN_PASSWORD` | `prefectpassword` | Prefect UI password |
| `WORK_POOL_NAME` | `fastapi-template-pool` | Prefect Docker work pool name |
| `WORK_QUEUE_NAME` | `default` | Prefect work queue name |
| `PREFECT_BLOCK_NAME_SQLALCHEMY` | `dbapp-sqlalchemy` | Name of the Prefect SQLAlchemy block |

### Observability (Logfire)

| Variable | Default | Description |
|---|---|---|
| `LOGFIRE_SEND_TO_LOGFIRE` | `true` | Send traces to Logfire cloud |
| `LOGFIRE_TOKEN` | — | Write token from Logfire dashboard |

### Docker Images (optional)

| Variable | Description |
|---|---|
| `API_IMAGE` | Override the API image (e.g. `ghcr.io/mariusvinaschi/fastapi-template/api:latest`) |
| `WORKER_IMAGE` | Override the worker image |
| `MIGRATIONS_IMAGE` | Override the migrations image |

---

## Commands

Run `mise tasks` to see all available commands.

### Development

| Command | Description |
|---|---|
| `mise run sync` | Install dependencies with uv |
| `mise run setup` | Start the dev database container, prepare this worktree's isolated environment and migrate its application DB |
| `mise run status` | Display the worktree identity and allocated API port |
| `mise run dev` | Run the API in development mode (hot reload) |
| `mise run prek-install` | Install git hooks (Ruff + Conventional Commits) |
| `mise run prek-run` | Run hooks manually on all files |

### Testing & Quality

| Command | Description |
|---|---|
| `mise run test` | Run all tests |
| `mise run test-unit` | Tests without database dependencies |
| `mise run test-integration` | Tests using real PostgreSQL |
| `mise run bdd` | Execute configured pytest-bdd scenarios |
| `mise run check` | All required gates in order, stopping at the first failure |
| `mise run complexity` | Cognitive complexity gate: maximum 12 per function |
| `mise run format-check` | Verify formatting without modifying files |
| `mise run test-cov` | Run tests with coverage report (HTML + terminal) |
| `mise run lint` | Run Ruff linter on `app/` |
| `mise run format` | Format code with Ruff |
| `mise run type-check` | Type check with ty |

### Database

| Command | Description |
|---|---|
| `mise run migrate` | Apply all pending migrations (`alembic upgrade head`) |
| `mise run migrate-create "description"` | Generate a new autogenerated migration |
| `mise run migrate-down` | Roll back the last migration |
| `mise run migrate-history` | Show migration history |

### Users & Prefect

| Command | Description |
|---|---|
| `mise run create-user` | Create a default user (uses `DEFAULT_USER` / `DEFAULT_USER_ROLE`) |
| `mise run init-prefect` | Initialize Prefect work pool and SQLAlchemy block |
| `mise run serve-flows` | Serve all Prefect flows in a local process (no Docker rebuild) |

### Docker

| Command | Description |
|---|---|
| `mise run docker:build` | Build all images (api, worker, migrations) |
| `mise run docker:build:worker` | Build the worker image only |
| `mise run docker:up` | Start all services (app + Prefect) |
| `mise run docker:up:app` | Start app services only (db, migrations, api, worker) |
| `mise run docker:up:prefect` | Start Prefect services only (server, UI, db) |
| `mise run docker:up:registry` | Start using images from the registry (`API_IMAGE` must be set) |
| `mise run docker:down` | Stop all services |
| `mise run docker:logs` | Show app logs |

### Cleanup

| Command | Description |
|---|---|
| `mise run clean` | Remove caches (`__pycache__`, `.pytest_cache`, `.ruff_cache`, `.coverage`, `htmlcov`) |
| `mise run cleanup` | Drop only this worktree's two owned databases; the shared container is retained |
| `mise run docker:clean` | Remove Docker images and volumes (app + Prefect) |

---

## Tests

Tests are located in `tests/` and use `pytest` with async support (`pytest-asyncio`, strict mode).

Tests run against a **dedicated test database**: root `conftest.py` redirects
`APP_DB_NAME` to this worktree's test database before any application import.
`mise run setup` creates it inside the development container, and no ambient
variable can redirect it. Where nothing was provisioned, such as CI, set
`WORKFLOW_ALLOW_UNPROVISIONED_DB=1` and supply the `APP_DB_*` values
explicitly. The same fixtures serve pytest-bdd under `features/`.

```bash
# Run all tests
mise run test

# Run with coverage report
mise run test-cov
```

### Test Structure

```
tests/
├── auth/                # login + refresh endpoint tests
├── core/                # Repository/service integration tests and pure logic tests
├── security/            # JWT, refresh-token, and API Key authentication tests
├── sessions/            # Session repository + service (refresh-token rotation/reuse)
├── users/
│   ├── api/             # HTTP endpoint integration tests (CRUD, /me, api-key)
│   ├── repository/      # find_by_email, filters
│   ├── service/         # UserService (authenticate, permissions), APIKeyService
│   └── test_password.py # Password hashing / verification
├── test_config.py
├── test_health.py
└── utils/ & validations/
```

Each test function creates and drops all tables in the test database — real PostgreSQL, no mocks for the database layer.

---

## Observability

This template uses **[Pydantic Logfire](https://pydantic.dev/logfire)** as its observability platform, a production-grade solution built on [OpenTelemetry](https://opentelemetry.io/) that provides logs, traces, and metrics in a unified view.

### What is instrumented

| Layer | Instrumentation |
|---|---|
| **FastAPI** | All HTTP requests and responses (latency, status codes, routes) |
| **SQLAlchemy** | Every database query with execution time |
| **Custom spans** | Add your own spans anywhere with `logfire.span()` |

### Configuration

Logfire is configured in `app/infrastructure/observability.py` and activated at application startup.

**Cloud (default)** — send traces directly to the [Logfire platform](https://pydantic.dev/logfire):

```bash
# In your .env
LOGFIRE_SEND_TO_LOGFIRE=true
LOGFIRE_TOKEN=your-write-token   # obtain from the Logfire dashboard
```

### Adding custom traces

```python
import logfire

with logfire.span("process-order", order_id=order.id):
    result = await order_service.process(order)
    logfire.info("Order processed", status=result.status)
```

---

## CI/CD

Three GitHub Actions workflows handle validation, versioning, and image publishing.

| Workflow | File | Trigger | What it does |
|---|---|---|---|
| **CI** | `ci.yml` | PR and push to `main` | Type check (`ty`), lint/format (`ruff`), tests (`pytest` + PostgreSQL 17) |
| **Release** | `release.yml` | Push to `main` + manual dispatch | Creates RC or stable version, pushes tag, creates GitHub Release |
| **Build & Push** | `build-images.yml` | Tags matching `vX.Y.Z` | Builds multi-arch images (`amd64`/`arm64`), pushes `api`, `worker`, `migrations` to GHCR |

### End-to-End Flow

```
PR opened  →  CI validates (type-check, lint, tests)
               ↓
Merge to main  →  Release creates 1.2.3-rc.1 automatically
               ↓
Manual release (patch/minor/major)  →  stable tag v1.2.3 created
               ↓
Tag pushed  →  Docker images built and pushed to GHCR
```

### Deploy Key Setup

The `Release` workflow commits back to `main` and requires an SSH deploy key stored as the `DEPLOY_KEY` secret.

```bash
# 1. Generate a key pair
ssh-keygen -t ed25519 -C "fastapi-template-release" -f ./deploy-key -N ""

# 2. Add the public key in GitHub
#    Repository Settings → Deploy keys → Add deploy key → Allow write access

# 3. Add the private key as a secret
#    Repository Settings → Secrets and variables → Actions → New secret: DEPLOY_KEY
```

---

## Versioning & Releases

Each merge to `main` automatically creates the next Release Candidate. Stable releases are triggered manually.

```
push to main  →  1.2.3-rc.1  (automatic)
push to main  →  1.2.3-rc.2  (automatic)

Manual: patch  →  1.2.3  + tag v1.2.3
push to main  →  1.2.4-rc.1  (new cycle)

Manual: minor  →  1.3.0  + tag v1.3.0
Manual: major  →  2.0.0  + tag v2.0.0
```

**To create a stable release:**

1. Go to **GitHub Actions** → **Release**
2. Click **Run workflow**
3. Choose the bump type:

| Type | Example | When to use |
|---|---|---|
| `patch` | `1.2.3 → 1.2.4` | Bug fixes, small improvements |
| `minor` | `1.2.3 → 1.3.0` | New features, backward compatible |
| `major` | `1.2.3 → 2.0.0` | Breaking changes |

### Commit Convention

Commits are enforced locally via [prek](https://prek.j178.dev/) and [Commitizen](https://commitizen-tools.github.io/commitizen/).

```bash
feat: add user dashboard
fix: resolve login timeout issue
feat(auth): add JWT refresh
refactor: simplify auth middleware
docs: update API documentation
test: add integration tests for users
chore: update dependencies
```

Supported types: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`.

---

## Adding a New Domain

1. **Create the domain folder:**

```bash
mkdir -p app/domains/myentity
```

2. **Add the required files:**

| File | Purpose |
|---|---|
| `models.py` | SQLAlchemy ORM models |
| `schemas.py` | Pydantic DTOs (request/response) |
| `repository.py` | Data access layer (compose CRUD mixins) |
| `service.py` | Business logic (compose service mixins) |
| `exceptions.py` | Domain-specific exceptions |
| `authorization.py` | Scope strategy (if data scoping is needed) |

3. **Register models** in `alembic/env.py` so Alembic detects them.

4. **Create API routes** in `app/api/routes/myentity.py` and register them in `app/api/router.py`.

5. **(Optional)** Add Prefect flows in `app/workers/`.

### Authorization Quickstart

```python
# app/domains/myentity/authorization.py
class MyEntityScopeStrategy(AuthorizationScopeStrategy):
    def apply_scope(self, query: Select, context: AuthorizationContext) -> Select:
        return query.where(self.model.owner_id == context.user_id)

# app/domains/myentity/service.py
class MyEntityService(BaseService):
    def _check_general_permissions(self, action: str) -> bool:
        if action == "delete" and self.authorization_context.user_role != "admin":
            raise PermissionDenied("Only admins can delete")
        return True

    def _check_instance_permissions(self, action: str, instance: MyEntity) -> bool:
        if action == "update" and instance.owner_id != self.authorization_context.user_id:
            raise PermissionDenied("Can only update your own entities")
        return True
```

> **Important notes:**
> - Permissions are **deny-by-default**: in user context only `read` and `list` are allowed. Whitelist additional actions per service via `_default_allowed_user_actions` or a `_check_general_permissions` override.
> - Custom repository methods (e.g. `find_by_email`) should call `_apply_user_scope` on their query. If a method intentionally bypasses scoping, its permissions must be validated in the service layer.
> - Always use `for_system()` explicitly for background operations — never pass `None` as `authorization_context` directly.

---

## License

This project is licensed under the [MIT License](LICENSE).

---

## Author

**Marius Vinaschi**

- GitHub: [@mariusvinaschi](https://github.com/mariusvinaschi)
