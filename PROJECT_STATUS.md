# Project status

Verified on 24 September 2026 during portfolio polish. The RAG backend was not rewritten.

## What changed in this pass

- Default `JWT_SECRET` in `app/config.py` now matches `.env.example` (32-character development value).
- `.dockerignore` excludes `frontend` so the API image does not copy the UI.
- `.gitignore` ignores `.DS_Store` and `Thumbs.db`. `frontend/.env`, `node_modules`, and `dist` were already ignored. `git check-ignore` confirmed that.
- README links to `RUNBOOK.md`. `.env.example` now says Compose does not publish Postgres or Redis.
- No new product features. No commit was created.

## Tests

`.\.venv\Scripts\python.exe -m pytest -q` — **38 passed**, 1 FastAPI TestClient deprecation warning.

`.\.venv\Scripts\python.exe -m pytest tests/test_chunking.py -q` — **7 passed**.

No frontend tests and no coverage config.

## Frontend build

`npm run build` succeeded. Vite warned that Node 20.12.2 is older than 20.19. Output: `frontend/dist`.

## Docker

`docker compose build` exited 0. The CPU PyTorch layer was cached. The model step reloaded `all-MiniLM-L6-v2`.

`$env:API_PORT="8095"; docker compose up -d` started the stack. Port 8000 on this machine is already taken, so the API is at `http://127.0.0.1:8095`.

`docker compose ps` after startup:

- `documind-api-1` — healthy, `0.0.0.0:8095->8000`
- `documind-db-1` — healthy
- `documind-redis-1` — healthy after `docker compose restart redis`

`docker compose config --quiet` succeeded. `docker compose logs --tail 5 api` showed health checks.

Not executed: `docker compose down`, `docker compose down -v`, `docker compose pull`, and `docker compose logs -f`. Their flags are present in `--help`.

## End to end

`GET http://127.0.0.1:8095/health` returned database true, cache true, `sentence_transformers`, `extractive`.

`GET /docs` returned HTTP 200.

`python scripts/smoke_test.py http://127.0.0.1:8095` passed: handbook upload, refund answer containing "30 days", source score 0.6393, abstention on the CEO-color question inside that script's earlier checks, and a repeat question with `cached: true`.

`http://127.0.0.1:5173/health` returned the same health JSON, so the Vite proxy reached the API. The browser UI flow (upload, ask, sources, delete, invalid file) was verified earlier the same day and is described in the previous status notes. It was not clicked through again after this polish.

## Secrets and git

No root `.env`. `frontend/.env` only sets `VITE_API_PROXY=http://127.0.0.1:8095` and is ignored. Compose uses the development JWT secret from `docker-compose.yml`. No API key is stored in the repo.

`git status` shows the project files as untracked. `git init` was done earlier. There is still no commit.

## Not configured

Deployment is not currently configured. There is no formatter, linter, migration tool, or frontend test runner.
