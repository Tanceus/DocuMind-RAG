# DocuMind runbook

How to operate this repository. Commands were checked on Windows PowerShell on 24 September 2026. Where a command was not executed, it is marked **unverified**.

There is no hosted deployment. The supported full stack is Docker Compose plus the Vite dev server.

## 1. Prerequisites

Verified on this machine:

| Tool | Version found |
| --- | --- |
| Python | 3.13.0 (`python --version`) |
| Node.js | 22.23.2 (`node --version`) |
| npm | 10.5.2 (`npm --version`) |
| Docker | 29.7.2 (`docker --version`) |
| Docker Compose | v5.3.1 (`docker compose version`) |

Docker Desktop must be running. The API image is Python 3.11. Vite 7 needs Node 20.19+ or 22.12+.

No API key is required. The default answerer is extractive: it quotes the best retrieved chunk. An OpenAI-compatible key is optional and only used if you set `LLM_PROVIDER=openai` and `LLM_API_KEY` on the API service.

## 2. Initial setup

Clone or copy the project, then work from the repository root (`DocuMind RAG`).

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
cd frontend
copy .env.example .env
npm install
cd ..
```

**Unverified this session:** creating a new virtual environment, `Activate.ps1`, `pip install`, and `npm install` were not run again. The existing `.venv` and `frontend/node_modules` were used. `pytest` and `npm run build` succeeded with those installs.

Configure the frontend proxy. `frontend/.env.example` contains:

```
VITE_API_PROXY=http://127.0.0.1:8000
```

If Compose is published on another host port, change that line. This machine uses `VITE_API_PROXY=http://127.0.0.1:8095` because port 8000 was already taken. `frontend/.env` is gitignored.

You do not need a root `.env` for `docker compose up`. Compose sets `DATABASE_URL`, `REDIS_URL`, and `JWT_SECRET` on the API container. Postgres and Redis are not published on the host. Tables are created on API startup (`CREATE EXTENSION vector` and `create_all`). There is no migration tool.

## 3. Run locally

Start the stack from the repository root. If port 8000 is free:

```powershell
docker compose up --build -d
```

If port 8000 is already in use:

```powershell
$env:API_PORT="8095"
docker compose up --build -d
```

**Verified this session:** `docker compose build` (exit 0), then `$env:API_PORT="8095"; docker compose up -d`. The single combined command `docker compose up --build` was not invoked as one line. It is the same two steps.

Then start the UI from `frontend`:

```powershell
npm run dev
```

**Verified:** the dev server was already running at `http://127.0.0.1:5173`, and `http://127.0.0.1:5173/health` returned the API health JSON, so the proxy reached the backend.

Open:

- App: http://127.0.0.1:5173
- API docs: http://127.0.0.1:8095/docs (use port 8000 when `API_PORT` is unset)
- Health: http://127.0.0.1:8095/health

`GET /docs` returned HTTP 200.

Running `uvicorn` on the host is not the supported path. The Compose database and Redis ports are not published, so a host process cannot reach them unless you add mappings.

## 4. Docker

Run these from the repository root.

| Command | What it does | This session |
| --- | --- | --- |
| `docker compose up --build` | Build and start in the foreground | Not run as one command. `build` and `up -d` were run separately. |
| `docker compose up -d` | Start in the background | Verified with `API_PORT=8095`. |
| `docker compose ps` | List containers | Verified. API, db, and Redis were up. |
| `docker compose logs` | Print logs | Verified as `docker compose logs --tail 5 api`. |
| `docker compose logs -f` | Follow logs until Ctrl+C | **Unverified.** `--help` shows `-f, --follow`. |
| `docker compose restart` | Restart services | Verified as `docker compose restart redis`. |
| `docker compose build` | Build the API image | Verified, exit 0. |
| `docker compose pull` | Pull `db` and `redis` images | **Unverified.** `--help` shows the command. The API image is built locally, not pulled. |
| `docker compose down` | Stop and remove containers and the network. Keeps the `pgdata` volume. | **Unverified.** Not run, so the demo database stayed up. |
| `docker compose down -v` | Same as `down`, and deletes named volumes including uploaded documents. | **Unverified and destructive.** `--help` lists `-v, --volumes`. Do not run this unless you mean to wipe the database. |

`docker compose config --quiet` also succeeded, so the compose file parses.

## 5. Testing

From the repository root, with the virtualenv Python:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest tests/test_chunking.py -q
```

Verified on 24 December 2026: 59 unit tests passed. Four more tests need PostgreSQL and run with `-m integration` (see README, Setup).

There is no frontend test script, no coverage config, and no formatter or linter. Do not invent `npm test`, `pytest --cov`, `ruff`, or `black`.

Evaluation, from a running API container:

```powershell
docker compose exec api python -m eval.run_eval --backend hashing
```

**Verified on 24 December 2026** inside the container: both embedders scored 7/7 strict cases. Current dev and holdout results are in the README.

## 6. Development commands

Supported:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
cd frontend
npm run dev
npm run build
docker compose logs --tail 50 api
```

`npm run build` was verified. It writes `frontend/dist`.

Not supported: formatting, linting, and database migrations. Schema changes are applied by SQLAlchemy `create_all` on startup. That does not alter existing columns.

## 7. API testing

These examples use `curl.exe` and port 8095. `GET /health` and `GET /docs` were verified. The register, upload, and chat flow was verified by `python scripts/smoke_test.py http://127.0.0.1:8095`, which returned a refund answer containing "30 days", sources, and `"cached": true` on the repeat question.

```powershell
curl.exe -s http://127.0.0.1:8095/health

curl.exe -s -X POST http://127.0.0.1:8095/auth/register -H "Content-Type: application/json" -d "{\"email\":\"ada@example.com\",\"password\":\"password123\"}"

curl.exe -s -X POST http://127.0.0.1:8095/auth/login -H "Content-Type: application/json" -d "{\"email\":\"ada@example.com\",\"password\":\"password123\"}"
```

Use the `access_token` from login as `TOKEN`:

```powershell
curl.exe -s http://127.0.0.1:8095/documents -H "Authorization: Bearer TOKEN"

curl.exe -s -X POST http://127.0.0.1:8095/documents -H "Authorization: Bearer TOKEN" -F "file=@samples/employee_handbook.txt"

curl.exe -s -X POST http://127.0.0.1:8095/chat -H "Authorization: Bearer TOKEN" -H "Content-Type: application/json" -d "{\"question\":\"What is the refund window?\"}"
```

Interactive docs: http://127.0.0.1:8095/docs

## 8. Debugging

**Port already in use.** `netstat -ano | findstr ":8000"` shows the listener. Start Compose with `$env:API_PORT="8095"` before `docker compose up -d`. This machine needed that. Postgres and Redis are not published, so they do not collide with local 5432 or 6379.

**Docker not running.** `docker version` fails with a daemon error. Start Docker Desktop and retry `docker compose ps`.

**Database unavailable.** `docker compose ps` shows `db` unhealthy, or `/health` has `"database": false`. Then `docker compose logs --tail 50 db`. The API waits until `pg_isready` succeeds before it starts.

**Redis unavailable.** `/health` has `"cache": false`. `docker compose logs --tail 50 redis`, then `docker compose restart redis` (verified). Chat still works if Redis is down, but the first request can wait several seconds for DNS before the cache is paused. Repeated answers are not cached, and health stays degraded.

**Frontend cannot reach the API.** Open `frontend/.env` and check `VITE_API_PROXY`. It must be the API origin, for example `http://127.0.0.1:8095`. Restart `npm run dev` after changing it. A working proxy returns the same JSON as `curl.exe http://127.0.0.1:8095/health` when you open `http://127.0.0.1:5173/health`.

**Environment variable missing.** Compose reads only `API_PORT`, `APP_ENV` and `JWT_SECRET` from your shell or a root `.env`. Empty `LLM_API_KEY` with `LLM_PROVIDER=openai` makes the API log a warning and use the extractive answerer. The frontend only needs `VITE_API_PROXY`.

**Dependency install problems.** Backend: `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`. The Docker image installs the CPU PyTorch wheel before `requirements.txt` so the build does not download CUDA Torch. Frontend: delete `frontend/node_modules` and run `npm install` again. **Unverified this session.**

## 9. Shutdown and cleanup

Stop the Vite process with Ctrl+C in its terminal.

```powershell
docker compose down
```

**Unverified.** This stops and removes containers and the network, and keeps the `pgdata` volume.

```powershell
docker compose down -v
```

**Unverified and destructive.** This also deletes the database volume.

## 10. Deployment

Deployment is not currently configured.

GitHub Actions runs the tests and the frontend build (`.github/workflows/ci.yml`). There is no cloud target or production host. Docker Compose is for local use. Compose defaults to `APP_ENV=development` with a public `JWT_SECRET`. Before any shared deployment, set `APP_ENV=production` and a private `JWT_SECRET`; the API will not start in production mode with the public value.

## 11. Project structure

| Path | What it is |
| --- | --- |
| `app/main.py` | FastAPI app and startup |
| `app/routers/` | HTTP routes: auth, documents, chat, health |
| `app/services/` | Ingest, embeddings, pgvector search, prompt, LLM, Redis cache |
| `app/models/tables.py` | Users, documents, chunks, conversations, messages |
| `frontend/` | React + Vite chat UI |
| `tests/` | Pytest. Uses SQLite and a hashing embedder |
| `eval/` | Small question set and `run_eval.py` |
| `samples/employee_handbook.txt` | Demo document |
| `scripts/smoke_test.py` | Live API check |
| `docker-compose.yml` | API, Postgres/pgvector, Redis |
| `Dockerfile` | API image, CPU PyTorch, MiniLM download |
| `.env.example` | Host-run settings. Not required for Compose |
| `docs/screenshots/` | UI screenshots from a live session |

## 12. 5-Minute Interview Demo

1. From the repo root, start the stack: `$env:API_PORT="8095"; docker compose up -d` (drop the port variable if 8000 is free). Wait until `docker compose ps` shows the API healthy.
2. From `frontend`, run `npm run dev` and open http://127.0.0.1:5173.
3. Sign in, upload `samples/employee_handbook.txt` if it is not already listed, and ask "What is the refund window?". Show the answer and the Sources panel (filename, chunk, score).
4. Ask "What is the CEO's favorite color?" and show the abstention sentence.
5. Open http://127.0.0.1:8095/docs and point at `POST /chat`.
6. Open the architecture diagram at the top of `README.md`.
7. In another terminal run `.\.venv\Scripts\python.exe -m pytest -q`.
8. One design decision to explain: the system prompt is a fixed string. Retrieved document text is placed only in the user message, under a heading that marks it as untrusted data, so document text never enters the system prompt. This lowers the risk of prompt injection but does not remove it: a real LLM can still be manipulated by text in its context.
