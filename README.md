# DocuMind

Answers to questions about your own documents are only useful if you can check them. DocuMind lets you upload PDF, TXT and Markdown files, ask a question, and see the passages the answer came from: filename, chunk number, similarity and excerpt. When nothing matches well enough, it is designed to say so instead of guessing.

It runs locally with Docker Compose and needs no API key by default.

![Chat answer with its sources](docs/screenshots/chat-sources.png)

![Document list and conversation history](docs/screenshots/documents-sidebar.png)

## Architecture

```mermaid
flowchart TD
    User --> UI[React chat UI]
    UI --> API[FastAPI]
    API --> Auth[JWT authentication]
    API --> Ingest[Document processing]
    Ingest --> Chunk[Chunking]
    Chunk --> Emb[Embeddings]
    Emb --> PG[(PostgreSQL + pgvector)]
    API --> Redis[(Redis cache)]
    API --> RAG[RAG service]
    RAG --> Retrieve[Semantic retrieval]
    Retrieve --> PG
    RAG --> LLM[LLM provider]
    LLM --> Answer[Answer + sources]
    Answer --> UI
```

### How a question is answered

1. The user sends a question to `POST /chat`.
2. The question is embedded with the same model used for documents.
3. PostgreSQL + pgvector returns the top-k chunks for that user, ordered by cosine distance.
4. Those chunks are placed in a user message under a `RETRIEVED CONTEXT` heading. They are never copied into the system prompt.
5. The language-model provider writes an answer from that prompt, or the extractive provider quotes the best matching chunk.
6. The question, answer, and sources are stored on the conversation.

Similarity shown in the API is cosine similarity: `1 - cosine_distance`.

### Database schema

| Table | Purpose | Important columns |
| --- | --- | --- |
| `users` | Accounts | `id`, `email`, `password_hash` |
| `documents` | One uploaded file | `user_id`, `filename`, `byte_size`, `chunk_count` |
| `chunks` | Searchable passages | `user_id`, `document_id`, `chunk_index`, `content`, `heading_path`, `section_url`, `search_vector`, `embedding vector(384)` |
| `conversations` | One chat thread | `user_id`, `title` |
| `messages` | Questions and answers | `role`, `content`, `sources` JSON |

Retrieval filters on `chunks.user_id`, so one user cannot search another user's documents. On PostgreSQL the order is `embedding <=> query` (pgvector cosine distance). Unit tests use SQLite and a cosine function written in Python.

### API

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| `GET` | `/health` | no | Database and Redis status |
| `POST` | `/auth/register` | no | Create an account |
| `POST` | `/auth/login` | no | Returns a JWT |
| `GET` | `/auth/me` | yes | Current user |
| `POST` | `/documents` | yes | Upload a PDF, TXT or Markdown file |
| `GET` | `/documents` | yes | List your documents |
| `GET` | `/documents/{id}` | yes | One document |
| `DELETE` | `/documents/{id}` | yes | Delete a document and its chunks |
| `POST` | `/search` | yes | Top-k chunks and scores, no LLM |
| `POST` | `/chat` | yes | RAG answer, sources, and retrieval metadata |
| `POST` | `/support/answer` | yes | Cited answer from the shared knowledge base, or a hand-over |
| `GET` | `/conversations` | yes | Your conversations |
| `GET` | `/conversations/{id}` | yes | Messages in one conversation |

Interactive docs: [http://localhost:8000/docs](http://localhost:8000/docs)

### Security

- Uploads are limited to 5 MB, and only `.pdf`, `.txt` and `.md` are accepted. Text files that contain null bytes are rejected.
- Questions are limited to 2000 characters. Passwords are 8–128 characters and stored as PBKDF2-HMAC-SHA256 hashes.
- Every document, search, and conversation is scoped to the JWT subject.
- The system prompt is a constant. Retrieved text and chat history are inserted only into the user message, under headings that mark them as untrusted. Document text is never executed and never becomes the system message.
- The extractive provider copies source text or abstains. It does not treat document text as instructions. A real LLM can still be manipulated; the prompt tells it to ignore instructions inside the context, which reduces that risk but does not remove it.
- Register and login are rate limited by client address. Upload, search and chat are limited by user and by address. Counts are shared through Redis, with an in-memory count that keeps the limits working if Redis is down. Over the limit, the API returns 429 with `Retry-After`.
- Each user can keep 20 documents and ask 50 questions a day. All users together can ask 500 questions a day. Chat model replies are limited to 500 tokens.
- In the production stack, the client address comes from Caddy. Forwarded addresses sent by a client are ignored.
- Redis caches the answer for a repeated first question from the same user and document set for 10 minutes. The cache is an optimization. If Redis is down, the first call can wait several seconds for DNS. After that, cache calls are skipped for 30 seconds at a time. `/health` returns 503 and reports the cache as down.

The API refuses to start if `JWT_SECRET` is the public default or shorter than 32 bytes, unless `APP_ENV=development`. Compose defaults to development mode for local use. Before any shared deployment, set `APP_ENV=production` and a private `JWT_SECRET` in the shell that runs `docker compose up`.

## Run

You need Docker Desktop, and Node.js 20.19+ or 22.12+ for the UI. Troubleshooting is in [RUNBOOK.md](RUNBOOK.md).

### API, database and cache

```bash
docker compose up --build
```

Services:

- `api` — FastAPI on host port 8000 (set `API_PORT` if that port is already taken)
- `db` — `pgvector/pgvector:pg16` on the Compose network
- `redis` — Redis 7 on the Compose network

Postgres and Redis are not published on the host, so they do not clash with a local database or cache. The API reaches them as `db` and `redis`.

The image downloads `sentence-transformers/all-MiniLM-L6-v2` at build time (384-dimensional normalized embeddings).

Copy `.env.example` to `.env` only when you run the API on the host. Compose sets the API environment itself and takes only `API_PORT`, `APP_ENV`, `JWT_SECRET` and the `LLM_*` settings from your shell or a root `.env`. Postgres and Redis are not published on the host, so the localhost URLs in `.env.example` work only if you add port mappings yourself. The supported way to run the full stack is Docker Compose.

### Web UI

The chat UI is a React + Vite app in `frontend/`. It calls the existing API. In development, Vite proxies `/auth`, `/documents`, `/chat`, `/conversations`, `/health`, and `/search` to FastAPI, so the browser stays on one origin and the backend does not need CORS changes.

```bash
cd frontend
copy .env.example .env
npm install
npm run dev
```

Set `VITE_API_PROXY` in `frontend/.env` to the API origin. The default is `http://127.0.0.1:8000`. If Compose was started with `API_PORT=8095`, use that port instead.

Open [http://127.0.0.1:5173](http://127.0.0.1:5173), register or sign in, upload a PDF or TXT file, and ask a question. Answers show a Sources panel with the filename, chunk number, similarity, and excerpt.

`npm run build` writes a static bundle to `frontend/dist`.

### Use a chat model

The default `extractive` provider quotes the best chunk when it contains most of the question's significant words or is similar enough to it. To use a real chat model, set these in your shell or a root `.env` before `docker compose up`:

```
LLM_PROVIDER=openai
LLM_API_BASE=https://api.openai.com/v1
LLM_API_KEY=sk-...
LLM_MODEL=gpt-4o-mini
```

`LLM_API_BASE` can point at any OpenAI-compatible `/chat/completions` endpoint. The API does not start if `LLM_PROVIDER=openai` is set without a key.

### Support answers

`POST /support/answer` is for another program, such as a support agent. It searches only the shared knowledge base, never anyone's uploads, and it needs the same login token as the other endpoints.

Load the pinned FastAPI docs once ([details](eval/support/README.md)):

```bash
python -m eval.support.corpus
docker compose run --rm -v ./data:/app/data:ro api python -m scripts.load_knowledge_base
```

Then ask:

```bash
curl -X POST http://localhost:8000/support/answer \
  -H "Authorization: Bearer TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"question":"How do I allow requests from my frontend origin?"}'
```

The response always has these four fields:

| Field | Content |
| --- | --- |
| `decision` | `answer` or `hand_over` |
| `answer` | An exact quote from the docs, or `null` |
| `citations` | `title`, `section`, `url` and `quote` of each supporting section. Never empty for an answer |
| `reason` | `supported`, `nothing_found`, `low_confidence`, `no_section_link`, `model_failed`, `model_handed_over` or `invalid_citation` |

| Status | Meaning | What to do |
| --- | --- | --- |
| 401 | Missing or expired token | Log in again |
| 422 | Empty question, over 2,000 characters, or an unknown field | Fix the request |
| 429 | More than 30 requests a minute, 500 a day per user or 1,000 a day in total | Wait for `Retry-After` |
| 503 | Busy, or the knowledge base is not loaded | Wait for `Retry-After` |
| 504 | No answer within 20 seconds | Hand over, or retry later |

Set your client's timeout a little above 20 seconds. Treat `answer` and `quote` as untrusted text: show them, but do not let another model follow instructions in them.

These settings choose the method, so each one can be compared:

| Setting | Default | Effect |
| --- | --- | --- |
| `MARKDOWN_CHUNKING` | `true` | Split Markdown by heading. Load the docs again after a change |
| `RETRIEVAL_MODE` | `vector` | `vector`, `keyword`, or `hybrid` (reciprocal rank fusion of both) |
| `RERANKER_ENABLED` | `false` | Reorder the best 20 passages with a small CPU model. Falls back to the search order if it fails |
| `SUPPORT_MIN_SIMILARITY`, `SUPPORT_MIN_RERANK` | `0.6`, `0.5` | Hand over below this score. The second is used with the reranker |
| `SUPPORT_LLM_ENABLED` | `false` | Let the configured chat model word the answer. It receives the question, and an answer with a missing or unknown citation is handed over |

### Deploy

`docker-compose.prod.yml` runs the whole app, including the UI, on one server. Caddy is the only service with public ports and gets HTTPS certificates automatically. You need Docker, a domain that points at the server, and ports 80 and 443 open.

```bash
cp .env.production.example .env.production
# Fill in SITE_ADDRESS, JWT_SECRET and POSTGRES_PASSWORD.
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
```

Compose stops with an error if the domain, `APP_ENV`, `JWT_SECRET` or database password is missing. To try it on your own computer, set `SITE_ADDRESS=documind.localhost`. Caddy then uses its own certificate authority, so the browser shows a warning.

Give the domain an IPv4 (`A`) record only. The Docker networks are IPv4, so IPv6 visitors would share one address and one rate limit.

The API needs about 0.7 GB of memory at its peak. Its first start can take a few minutes on a slow disk.

Accounts and documents are kept in the `pgdata` volume. There are no automatic backups, and registration is open to anyone who can reach the site.

### Example requests

These use Windows `cmd` syntax (`^` continues a line). In bash, replace `^` with `\`.

Register and log in:

```bat
curl -X POST http://localhost:8000/auth/register ^
  -H "Content-Type: application/json" ^
  -d "{\"email\":\"ada@example.com\",\"password\":\"password123\"}"

curl -X POST http://localhost:8000/auth/login ^
  -H "Content-Type: application/json" ^
  -d "{\"email\":\"ada@example.com\",\"password\":\"password123\"}"
```

Upload `samples/employee_handbook.txt`:

```bat
curl -X POST http://localhost:8000/documents ^
  -H "Authorization: Bearer TOKEN" ^
  -F "file=@samples/employee_handbook.txt"
```

Ask a question:

```bat
curl -X POST http://localhost:8000/chat ^
  -H "Authorization: Bearer TOKEN" ^
  -H "Content-Type: application/json" ^
  -d "{\"question\":\"What is the refund window?\"}"
```

The chat response looks like this (text shortened):

```json
{
  "conversation_id": "468b6028-7a85-4b44-8b47-f559bb758785",
  "answer": "Refund policy\nThe refund window is 30 days from the purchase date. A customer may request a refund within this refund window...\n\nSource: employee_handbook.txt (chunk 1)",
  "sources": [
    {
      "document_id": "e19133c7-9281-4d4f-8296-e7e019fd80b7",
      "filename": "employee_handbook.txt",
      "chunk_index": 1,
      "score": 0.6393,
      "excerpt": "Refund policy\nThe refund window is 30 days from the purchase date. ..."
    }
  ],
  "retrieval": {
    "top_k": 4,
    "hit_count": 4,
    "cached": false
  }
}
```

Asking the same question again in a new conversation returns `"cached": true`. A question that does not match the documents well, such as "What is the CEO's favorite color?", returns:

`The answer is not contained in the uploaded documents.`

## Tests

Python 3.11+ is needed. CI and the API image use 3.11.

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pytest
```

The unit tests use SQLite, an in-memory cache, and a deterministic hashing embedder. They do not download a model or start Docker. There are no frontend tests; CI checks that the frontend builds.

The integration tests need a PostgreSQL with pgvector. They run in a temporary schema and drop it afterwards:

```powershell
docker run -d --name documind-itest -e POSTGRES_PASSWORD=documind -p 127.0.0.1:55439:5432 pgvector/pgvector:pg16
$env:INTEGRATION_DATABASE_URL="postgresql+psycopg://postgres:documind@127.0.0.1:55439/postgres"
pytest -m integration
docker rm -f -v documind-itest
```

[GitHub Actions](.github/workflows/ci.yml) runs the unit tests, integration tests, hashing evaluation, frontend build and `docker compose build` on every push and pull request.

### Evaluation

`eval/dataset.json` has questions about `samples/employee_handbook.txt`.

`python -m eval.run_eval --backend hashing` measures:

- **Retrieval relevance** — does the expected phrase appear in the top-k chunks? It uses the API's default `top_k` of 4. Questions with no answer in the handbook have no retrieval score.
- **Answer correctness** — does the answer contain the expected keyword, or the exact abstention sentence when the fact is missing?

It ranks chunks with the Python cosine function, not with pgvector. `tests/test_postgres.py` checks that both rankings agree.

The abstention thresholds were chosen on the `dev` questions. The `holdout` questions were written before tuning and only used to measure the result:

| Embedder | Split | Answerable, answered correctly | Unanswerable, refused |
| --- | --- | --- | --- |
| MiniLM | dev | 13 of 13 | 9 of 9 |
| MiniLM | holdout | 6 of 8 | 5 of 8 |
| Hashing | dev | 12 of 13 | 8 of 9 |
| Hashing | holdout | 3 of 8 | 7 of 8 |

These are small sets about one short document, so treat them as a regression check, not a benchmark. The seven `strict` cases must pass or the command exits with an error.

Run the semantic model inside the API container:

```bash
docker compose exec api python -m eval.run_eval --backend sentence_transformers
```

To evaluate the chat model set in `LLM_*`, add `--llm configured`. It prints how many calls it would make and stops, because your provider may charge for them. Add `--allow-llm-calls` to run it. It uses the `dev` questions unless you pass `--split holdout`. Choose models and prompts on `dev` only. No chat model results are published here.

A second test set of 150 real FastAPI questions is being prepared in [eval/support](eval/support/README.md). Its labels are not reviewed yet, so it has no scores.

## Trade-offs

- **Quoting instead of generating.** The default answerer needs no API key and cannot invent text, but it returns one passage and cannot combine several.
- **Refusing more often.** A chunk is quoted only if it contains 75% of the question's significant words or has a similarity of at least 0.5. Compared with accepting any shared word, MiniLM refused 5 instead of 2 of the 8 unanswerable holdout questions, and answered 6 instead of 8 of the answerable ones.
- **Exact vector search.** Results are exact and there is no index to tune, but each query compares against every chunk the user owns.
- **Synchronous ingestion.** An upload is searchable as soon as the request returns, but a large file holds a worker while it is embedded.
- **Cache as an optimization.** After a Redis failure the API skips the cache for 30 seconds, so answers stay available but repeated questions are recomputed.
- **Hashing embedder in tests.** Tests are fast and repeatable, but they do not measure semantic quality. The MiniLM evaluation does, and it is run by hand.

## Limitations

- Abstention is a heuristic. With MiniLM, the default answerer still quoted an unrelated passage for 3 of 8 holdout questions the handbook does not answer.
- The default answerer does not resolve follow-up questions. Chat history is sent only to a configured chat model, and retrieval always uses the latest question alone.
- With a chat model, text inside a document can still influence the answer. The prompt reduces prompt injection but does not prevent it.
- There is no layout-aware PDF parsing or OCR. Scanned PDFs have no text layer, so they are rejected.
- File types are checked by extension, not by content.
- Deleting a document removes its chunks, but excerpts already saved in chat history remain.
- Passwords use PBKDF2-HMAC-SHA256 with 100,000 iterations, below the current OWASP recommendation of 600,000.
- There is no email verification or refresh token.
- Rate limits use fixed windows, so a client can briefly send up to twice the limit around a window boundary.
- Demo accounts and their data are not deleted automatically.
- Direct Python dependencies are pinned, but transitive ones are not.
- Schema changes are a short list in `app/migrations.py`, applied at startup. `python -m scripts.migrate --down NAME` undoes them.
- Support answers quote one passage. A question that needs several sections gets only the best one.
- The injection tests cover 25 known attacks. They do not prove that other attacks fail.
- After a timeout, a support request keeps using the CPU until its work ends. Only `SUPPORT_MAX_PARALLEL` requests can run at once.
- It is not deployed anywhere. The production Compose file was tested only on a local hostname, not with a public domain.

## License

[MIT](LICENSE)
