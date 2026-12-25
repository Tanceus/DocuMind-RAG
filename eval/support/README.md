# FastAPI support questions

A test set for answering real FastAPI questions from the official docs.

**Status: the labels are suggestions and nobody has reviewed them yet, so there are no scores.**

## Sources

- Docs: `fastapi/fastapi` release 0.168.4, commit `2d6a88492474311028f2e5d98b7995a6b3b7f114`, English pages only. MIT licence, Copyright (c) 2018 Sebastián Ramírez. See `source.json`.
- Questions: answered GitHub Discussions of the same repository, read with your own `gh` login. Closed issues were fetched too, but none was chosen: most report bugs that need a code change.

The docs and the raw posts are saved in `data/`, which Git ignores. Git holds only links, IDs, labels, short summaries written for this project, and a hash of each question's text.

## How the set was made

- 953 posts from 2023-11-23 to 2026-12-16 were fetched. 150 were picked by hand: 105 that the docs can answer and 45 that they cannot (missing facts, bugs, other libraries). Near-duplicates were left out.
- An AI assistant (Claude) suggested every label: answer or hand over, the correct sections and a short reference. A person must accept, fix or reject each one.
- Split by date: the older 90 are for development (68 answer, 22 hand over) and the newest 60 are the unseen set (37 answer, 23 hand over).
- Some old GitHub replies are out of date. Labels follow the pinned docs, not the reply.

The set is chosen, not random, so scores do not describe all FastAPI questions. The assistant read the unseen questions to label them. They are unseen for tuning and scoring, not for labelling.

## Commands

```bash
python -m eval.support.corpus            # download the pinned docs
python -m eval.support.fetch_questions   # download the raw posts (needs gh, takes a few minutes)
python -m eval.support.review            # accept, fix or reject the development set
python -m eval.support.review --split unseen
python -m eval.support.review --status
python -m eval.support.review --lock     # freeze the unseen set when it is fully reviewed
```

Loading and scoring need the MiniLM model, so they run in the API image. In Git Bash, put `MSYS_NO_PATHCONV=1` before each command.

```bash
docker compose build api
docker compose run --rm -v ./data:/app/data:ro api python -m scripts.load_knowledge_base
docker compose run --rm --user root -v ./data:/app/data:ro -v ./eval:/app/eval api python -m eval.support.score --name baseline
```

`load_knowledge_base --remove` deletes the shared pages again. They belong to a reserved account that nobody can log in to. Users do not see them, and upload quotas do not change.

Compare methods by adding settings to the last command, for example `-e RETRIEVAL_MODE=hybrid` or `-e RERANKER_ENABLED=true` before `api`. To compare chunkers, load the docs with `-e MARKDOWN_CHUNKING=false` and score them with the same setting.

```bash
python -m eval.support.score --name NAME --answerer support   # the support endpoint's decision instead of the chat's
python -m eval.support.tradeoff eval/support/results/NAME.json # correct answers against wrong ones for each limit
```

`--provisional` also scores unreviewed development labels. It saves in `data/`, never opens the unseen set, and is only for checking that the code works.

## What is measured

| Score | Meaning |
|---|---|
| Section in top 1, 4, 10 | A found chunk covers a correct section (at least 100 characters of it, or all of it if shorter) |
| Answered correctly | An answer was given and the quoted chunk covers a correct section |
| Wrongly answered | Quoted another section, or answered a question that should be handed over |
| Wrongly handed over | Gave no answer to a question the docs can answer |
| Median and p95 time | Embedding, search and answer for one question, without HTTP or cache |

Each score has counts and a 95% bootstrap interval. "Answered correctly" checks where the quote comes from. It does not check that the quote is a good reply.

The question text is the post's title and description without code blocks, cut to the API limit of 2,000 characters.
