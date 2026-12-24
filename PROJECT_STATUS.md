# Project status

Audited on 24 December 2026. How to run everything is in [RUNBOOK.md](RUNBOOK.md); evaluation results are in [README.md](README.md#evaluation).

## Verified

- 59 unit tests and 4 PostgreSQL integration tests pass with the pinned versions on Python 3.11.
- The 59 unit tests also pass on Python 3.13.
- The frontend builds with Vite 7.3.8, and `npm audit` reports 0 vulnerabilities.

## Known gaps

- The default answerer still quotes an unrelated passage for some questions the documents do not answer.
- Deleting a document removes its chunks, but excerpts already saved in chat history remain.
- Passwords use PBKDF2-HMAC-SHA256 with 100,000 iterations, below the current OWASP recommendation of 600,000.
- Transitive Python packages are not locked.
- There are no frontend tests, linter, migration tool or deployment.
