# DocuMind

DocuMind is a small document question-answering service. You upload a PDF or TXT file, the app chunks and embeds it, and a question is answered from the retrieved chunks.

Day-to-day commands, troubleshooting, and a five-minute interview demo are in [RUNBOOK.md](RUNBOOK.md).

The pipeline is intentionally short so you can explain every step:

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

## RAG pipeline

1. The user sends a question to `POST /chat`.
2. The question is embedded with the same model used for documents.
3. PostgreSQL + pgvector returns the top-k chunks for that user, ordered by cosine distance.
4. Those chunks are placed in a user message under a `RETRIEVED CONTEXT` heading. They are never copied into the system prompt.
5. The language-model provider writes an answer from that prompt, or the extractive provider quotes the best matching chunk.
6. The question, answer, and sources are stored on the conversation.

Similarity shown in the API is cosine similarity: `1 - cosine_distance`.

## Database schema

| Table | Purpose | Important columns |
| --- | --- | --- |
| `users` | Accounts | `id`, `email`, `password_hash` |
| `documents` | One uploaded file | `user_id`, `filename`, `byte_size`, `chunk_count` |
| `chunks` | Searchable passages | `user_id`, `document_id`, `chunk_index`, `content`, `embedding vector(384)` |
| `conversations` | One chat thread | `user_id`, `title` |
| `messages` | Questions and answers | `role`, `content`, `sources` JSON |

Retrieval filters on `chunks.user_id`, so one user cannot search another user's documents. On PostgreSQL the order is `embedding <=> query` (pgvector cosine distance). Unit tests use SQLite and the same cosine function in Python.

## API

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| `GET` | `/health` | no | Database and Redis status |
| `POST` | `/auth/register` | no | Create an account |
| `POST` | `/auth/login` | no | Returns a JWT |
| `GET` | `/auth/me` | yes | Current user |
| `POST` | `/documents` | yes | Upload a PDF or TXT file |
| `GET` | `/documents` | yes | List your documents |
| `GET` | `/documents/{id}` | yes | One document |
| `DELETE` | `/documents/{id}` | yes | Delete a document and its chunks |
| `POST` | `/search` | yes | Top-k chunks and scores, no LLM |
| `POST` | `/chat` | yes | RAG answer, sources, and retrieval metadata |
| `GET` | `/conversations` | yes | Your conversations |
| `GET` | `/conversations/{id}` | yes | Messages in one conversation |

Interactive docs: [http://localhost:8000/docs](http://localhost:8000/docs)

## Setup

Python 3.11+ and Docker Desktop.

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pytest
```

Unit tests use SQLite, an in-memory cache, and a deterministic hashing embedder. They do not download a model or start Docker.

## Frontend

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

Screenshots from a live session against the API:

![Chat with source citations](docs/screenshots/chat-sources.png)

![Document list and conversation history](docs/screenshots/documents-sidebar.png)

## Docker

```bash
docker compose up --build
```

Services:

- `api` — FastAPI on host port 8000 (set `API_PORT` if that port is already taken)
- `db` — `pgvector/pgvector:pg16` on the Compose network
- `redis` — Redis 7 on the Compose network

Postgres and Redis are not published on the host, so they do not clash with a local database or cache. The API reaches them as `db` and `redis`.

The image downloads `sentence-transformers/all-MiniLM-L6-v2` at build time (384-dimensional normalized embeddings). The default LLM provider is `extractive`, so the stack answers without an API key by quoting the best chunk when it shares words with the question.

To use a real chat model, set these on the `api` service:

```
LLM_PROVIDER=openai
LLM_API_BASE=https://api.openai.com/v1
LLM_API_KEY=sk-...
LLM_MODEL=gpt-4o-mini
```

`LLM_API_BASE` can point at any OpenAI-compatible `/chat/completions` endpoint.

Copy `.env.example` to `.env` only when you run the API on the host. Compose sets the API environment itself and does not read that file. Postgres and Redis are not published on the host, so the localhost URLs in `.env.example` work only if you add port mappings yourself. The supported way to run the full stack is Docker Compose. See [RUNBOOK.md](RUNBOOK.md).

## Example requests

Register and log in:

```bash
curl -X POST http://localhost:8000/auth/register ^
  -H "Content-Type: application/json" ^
  -d "{\"email\":\"ada@example.com\",\"password\":\"password123\"}"

curl -X POST http://localhost:8000/auth/login ^
  -H "Content-Type: application/json" ^
  -d "{\"email\":\"ada@example.com\",\"password\":\"password123\"}"
```

Upload `samples/employee_handbook.txt`:

```bash
curl -X POST http://localhost:8000/documents ^
  -H "Authorization: Bearer TOKEN" ^
  -F "file=@samples/employee_handbook.txt"
```

Ask a question:

```bash
curl -X POST http://localhost:8000/chat ^
  -H "Authorization: Bearer TOKEN" ^
  -H "Content-Type: application/json" ^
  -d "{\"question\":\"What is the refund window?\"}"
```

## Example response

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

Asking the same question again in a new conversation returns `"cached": true`. A question the handbook does not answer, such as "What is the CEO's favorite color?", returns:

`The answer is not contained in the uploaded documents.`

## Evaluation

`eval/dataset.json` has questions about `samples/employee_handbook.txt`.

`python -m eval.run_eval --backend hashing` measures:

- **Retrieval relevance** — does the expected phrase appear in the top-k chunks?
- **Answer correctness** — does the answer contain the expected keyword, or the exact abstention sentence when the fact is missing?

Strict cases must pass. One non-strict case paraphrases the refund policy. With the hashing embedder that case misses. With `sentence-transformers/all-MiniLM-L6-v2` it is retrieved, and the extractive answer is accepted because the word "back" appears in both the question and the refund chunk.

Run the semantic model inside the API container:

```bash
docker compose exec api python -m eval.run_eval --backend sentence_transformers
```

## Security

- Uploads are limited to 5 MB, and only `.pdf` and `.txt` are accepted. Text files that contain null bytes are rejected.
- Questions are limited to 2000 characters. Passwords are 8–128 characters and stored as PBKDF2-HMAC-SHA256 hashes.
- Every document, search, and conversation is scoped to the JWT subject.
- The system prompt is a constant. Retrieved text and chat history are inserted only into the user message, under an explicit "untrusted data" label. Document text is never executed and never becomes the system message.
- The extractive provider copies source text or abstains. It does not treat document text as instructions. A real LLM can still be manipulated; the prompt tells it to ignore instructions inside the context, which reduces that risk but does not remove it.
- Redis caches the answer for a repeated first question from the same user and document set for 10 minutes. The cache is an optimization. If Redis is down, reads and writes are skipped and `/health` reports the cache as down.

Change `JWT_SECRET` before any shared deployment. The Compose file uses a development secret.

## Limitations

- The default answerer quotes one chunk. It does not summarize across several chunks or resolve follow-up questions. Follow-up context is included only when `LLM_PROVIDER=openai`.
- Chunking is paragraph packing plus a sliding window. It is not a layout-aware PDF parser. Scanned PDFs have no text layer, so they produce no chunks.
- Exact pgvector search is enough for a small corpus. There is no HNSW index.
- Requests are synchronous. Embedding and the LLM call block a worker.
- The API container runs as root. There is no rate limiting, email verification, or refresh token.

## Future improvements

- Add an HNSW index when the chunk table grows.
- Move ingestion to a background task so large uploads do not block the request.
- Require a configured LLM for multi-chunk answers and follow-up questions.
- Add file-type sniffing beyond the extension, and per-user rate limits in Redis.
