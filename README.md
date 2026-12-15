# Dolphin agent builder

See [docs/build-plan.md](docs/build-plan.md) for scope, contracts and milestones.

## Layout

| Folder | Owner | What |
| --- | --- | --- |
| `contracts/` | shared | Day-one Pydantic models and function signatures (change only by joint PR) |
| `blocks/` | Person A | BlockSpecs, `Block.run()` interface (`base.py`, proposed for contracts), the 8 block implementations, config validator, report templates |
| `rules/` | Person A | Approved rule-set files, loader, `check_rules()` |
| `knowledge/` | Person A | PDF parsing, embeddings, FAISS index, hybrid search, eval set, quiz banks |
| `records/` | Person A | JWT logins and roles, append-only audit log (`write_audit()`) |
| `builder/` | Person B | `LLMProvider` implementations (Ollama, fake for tests) and `build_agent` |
| `fakeruntime/` | Person A | Test runtime that runs any config on the real blocks (replaced by Person B's LangGraph runtime) |
| `api/` | shared | FastAPI app |
| `db/` | Person A | PostgreSQL schema |
| `configs/` | shared | Agent configs (YAML); `dev_users.yaml` holds DEV-ONLY test logins |
| `docs/samples/` | Person A | SAMPLE SMS documents (Markdown and PDF) |

## Run with Docker

Everything runs on CPU. The first ingest downloads the e5-base and bge-reranker-base models (about 2 GB) into the `models` volume. After that, no network is needed.

```
docker compose up -d --build
docker compose exec api python scripts/seed_users.py
docker compose exec api sh -c "python -m knowledge.ingest docs/samples/*.pdf"
docker compose exec api python -m knowledge.check
docker compose exec api python -m knowledge.evaluate
docker compose exec api python -m pytest
```

API: `POST /auth/login`, `GET /search`, `POST /runs`, `POST /runs/{id}/events`, `GET /audit`, `GET /blocks`, `GET /rule-sets`, `POST /builds`. Docs at http://localhost:8000/docs.

## Local tests

```
python -m venv .venv
.venv/Scripts/pip install torch --index-url https://download.pytorch.org/whl/cpu
.venv/Scripts/pip install -e ".[dev,docs,ml]"
.venv/Scripts/python -m pytest                       # DB tests skip without DATABASE_URL
```

With the compose database running, set `DATABASE_URL=postgresql://dolphin:dolphin_dev_only@localhost:5432/dolphin` to include the DB tests. Set `RUN_SEARCH_EVAL=1` to run the real-model search eval.

## Builder (local model)

The builder drafts agents with a local model through Ollama; no paid API. Install Ollama, run `ollama pull qwen2.5:7b`, and set `DOLPHIN_OLLAMA_URL` / `DOLPHIN_OLLAMA_MODEL` if it isn't on `http://localhost:11434`. All rule sets are drafts for now, so set `DOLPHIN_ALLOW_DRAFT_RULE_SETS=1` for demos; without it the builder refuses agents that use a draft rule set. `RUN_BUILDER_ACCEPTANCE=1` runs the M2 acceptance requests 5 times each on the real model (slow on CPU).
