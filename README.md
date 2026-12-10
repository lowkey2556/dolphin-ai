# Dolphin agent builder

See [docs/build-plan.md](docs/build-plan.md) for scope, contracts and milestones.

## Layout

| Folder | Owner | What |
| --- | --- | --- |
| `contracts/` | shared | Day-one Pydantic models and function signatures (change only by joint PR) |
| `blocks/` | Person A | BlockSpecs, block registry, config validator |
| `rules/` | Person A | Approved rule-set files and their loader |
| `knowledge/` | Person A | Parsing, embeddings, FAISS, search (M1) |
| `records/` | Person A | JWT logins, roles, audit log (M1) |
| `api/` | shared | FastAPI app |
| `stubs/` | Person A | M0 stub blocks and stub runner |
| `configs/` | shared | Agent configs (YAML) |
| `docs/samples/` | Person A | SAMPLE SMS documents (Markdown and PDF) |

## Run

```
docker compose up --build
curl -X POST localhost:8000/stub/run/stub_ese
```

Local tests (Python 3.11+):

```
python -m venv .venv
.venv/Scripts/pip install -e ".[dev,docs]"
.venv/Scripts/python -m pytest
python scripts/build_sample_pdfs.py
```
