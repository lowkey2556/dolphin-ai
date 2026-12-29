<div align="center">

# 🐬 Dolphin AI

### Seafarers describe the agent they need in plain words, and Dolphin builds it.

Safety-checked, document-grounded agents for ships: enclosed space entry, engine room inspections, crew training and more.

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker_Compose-2496ED?logo=docker&logoColor=white)
![FAISS](https://img.shields.io/badge/FAISS-CPU-0467DF)
![Runs on CPU](https://img.shields.io/badge/GPU-not_needed-success)
![No paid APIs](https://img.shields.io/badge/paid_APIs-none-success)
![Tests](https://img.shields.io/badge/tests-pytest-0A9EDC?logo=pytest&logoColor=white)

</div>

> [!IMPORTANT]
> Every document in `docs/samples/` is a **SAMPLE**, not a company safety management system. Limits and approvers are drafts until a company signs them off.

---

## ✨ What it does

- **Builds agents from a request.** "Guide crew through enclosed space entry and check gas readings before the permit" becomes a working, step-by-step agent, with no code written for it.
- **Answers from your own procedures.** Every answer cites the document, section and page it came from.
- **Keeps the AI away from safety decisions.** Gas limits and GO/NO-GO come from approved rule files checked by plain Python. The AI can explain a result, never decide it.
- **Runs on board.** CPU only, no paid services, everything starts with one command.

## 🧭 How it works

```mermaid
flowchart TD
    U["👤 Crew request in plain words"] --> B["🛠️ Builder (local LLM)"]
    B --> C["📄 Agent config (YAML)"]
    C --> V{{"✅ Validator<br/>blocks · rule sets · risk tier · approvers"}}
    V -- "errors: try again" --> B
    V -- valid --> R["⚙️ Runtime"]
    R --> K
    subgraph K["🧩 Blocks"]
        direction LR
        S["🔎 Search with citations"]
        G["🧪 Gas check: GO / NO-GO"]
        A["✍️ Approval by role"]
    end
    R --> L[("🔒 Audit log, append-only")]
```

Every agent is a combination of nine **blocks**:

| Block | What it does |
| --- | --- |
| `ask_inputs` | A form: space details, gas readings, detector calibration date |
| `search_docs` | Finds the answer in company procedures, with citations |
| `rule_check` | Checks readings against an approved rule set: GO or NO-GO |
| `checklist` | Items to tick before continuing |
| `quiz` | Multiple-choice questions for training, each answer cited |
| `approval` | Waits for the right person, e.g. the chief officer signing an entry permit |
| `recover` | After a failed check: shows the matching section of the approved procedures, or refers the problem to an officer. Either way the check is repeated. A failed gas test always alerts an officer first |
| `escalate` | Alerts officers when something fails, with a timeout |
| `template` | Fixed-wording records: entry permit, gas test record |

## 🛡️ Safety by design

| Rule | How |
| --- | --- |
| Limits come only from approved files | [`rules/ese_atmosphere_v1.yaml`](rules/ese_atmosphere_v1.yaml): every value cites its source. Configs name a rule set, never a number. |
| Enclosed space atmosphere | O₂ 20.9 %, CO₂ < 0.5 %, flammable gas < 1 % LFL (IMO MSC.581(110) para 7.4); H₂S < 2.5 ppm, CO < 10 ppm (50 % of UK HSE EH40/2005 limits, [why](docs/exposure-limit-options.md)) |
| Missing or unusable reading | Always NO-GO |
| Permit length | Never more than 8 hours; a permit that expires during entry orders everyone out ([`rules/ese_permit_v1.yaml`](rules/ese_permit_v1.yaml)) |
| Gas detector calibration | Overdue or missing date → NO-GO (MSC.581(110) para 7.2) |
| Who approves | Company settings in [`rules/policy/roles.yaml`](rules/policy/roles.yaml): one sign-off per entry permit, by the chief officer (deck spaces), the chief engineer (engine spaces) or the master |
| High-risk requests | Enclosed space, gas testing, hot work, isolation, work at height → safety-critical, needs the master's approval ([`rules/policy/risk_tiers.yaml`](rules/policy/risk_tiers.yaml)) |
| Four eyes | Nobody approves their own request |
| PIN for senior roles | Officers, masters and admins confirm agent approvals, permit decisions, escalation acknowledgements and role changes with a personal PIN, hashed and checked on the ship's own server (works offline). Five wrong PINs lock it for 15 minutes. |
| Approval log | Every approval, rejection, escalation acknowledgement and role change, with who, when, which device and IP. Append-only; master and admin read it at `GET /approval-log`. |
| Records | Append-only audit log with a hash chain that detects tampering |

## 🚀 Quick start

Needs Docker Desktop. The first ingest downloads two small AI models (about 2 GB); after that it runs offline.

```bash
docker compose up -d --build
docker compose exec api python scripts/seed_users.py                       # DEV-ONLY test logins
docker compose exec api sh -c "python -m knowledge.ingest docs/samples/*.pdf"
docker compose exec api python -m knowledge.check                          # index matches the database
docker compose exec api python -m pytest                                   # full test suite
```

Then open the web app at **http://localhost:8080** and sign in with a seeded login, or the API docs at **http://localhost:8000/docs**.

**Demo setup** (DEV/DEMO ONLY): load the demo agents and clear old runs, then use the demo-account buttons on the sign-in screen.

```bash
docker compose exec api python scripts/load_demo_agents.py --replace --clear-runs
```

The demo agents' steps are generated, not written by hand. [`demo/jobs.yaml`](demo/jobs.yaml) says what each agent is for and who may run it; the local model picks the procedure sections and lays out the steps, and the result is saved in `demo/agents/`. After changing a job or a procedure, run `python scripts/generate_agents.py` (needs Ollama), read its notes and the diff, then load the agents again. **Agent Details → Generate steps again** does the same for one saved agent.

| Screen | What it shows |
| --- | --- |
| Agents | Every saved agent: run it, or open it to read and edit its steps |
| Build | Chat with the builder: a request in plain words becomes a checked draft agent |
| Needs me | Permits waiting for your approval and alerts waiting for your acknowledgement (PIN) |
| My runs | Runs you started, where each one is |
| Audit | Every step, approval and login, the approval log and the hash-chain check (officers and up) |

<details>
<summary><b>API endpoints</b></summary>

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/auth/login` | Log in, get a token |
| `GET` | `/auth/me` | Who am I, which roles |
| `PUT` | `/auth/pin` | Set or change your own PIN (needs your password) |
| `PUT` | `/users/{name}/roles` | Admin changes someone's roles (with PIN) |
| `POST` | `/users/{name}/pin/reset` | Admin clears a forgotten or locked PIN (with PIN) |
| `GET` | `/search?q=…&tags=…` | Cited document search |
| `POST` | `/builds` | Build an agent from a plain-words request |
| `POST` | `/agents` | Save an agent; usable at once (wait for approval only if `agents_need_approval` is on) |
| `GET` | `/agents` · `/agents/{id}` | Saved agents, with status and version |
| `POST` | `/agents/{id}/generate` | Write an agent's steps again from its purpose and the procedures; returns a draft, saves nothing |
| `PUT` | `/agents/{id}?version=…` | Edit an agent; a safety-critical one goes back for approval |
| `POST` | `/agents/{id}/approve` | Master approves or rejects the exact version reviewed (with `pin`) |
| `POST` | `/runs` | Start an agent |
| `POST` | `/runs/{id}/events` | Answer a step: values, ticks, approval… (senior roles add `pin` to approve or acknowledge) |
| `GET` | `/runs/{id}` | Where a run is |
| `GET` | `/runs/{id}/procedure` | What the approved documents say to do about the alert this run is waiting on |
| `GET` | `/runs` | My runs, and runs waiting for my approval or acknowledgement |
| `GET` | `/blocks` · `/rule-sets` · `/approval-policies` | What the builder can use |
| `GET` | `/audit` · `/audit/verify` | Audit log and tamper check |
| `GET` | `/approval-log?action=…&target=…&username=…` | Approval log, newest first (master, admin) |
| `GET` | `/health` | API and database status |

</details>

## Resuming a run

Keep the run ID returned by `POST /runs`. After an API restart, fetch
`GET /runs/{id}` and answer the current prompt through `POST /runs/{id}/events`.
The original configuration, answers, citations and loop counts stay with the run.
Editing an agent only affects new runs.

The runtime follows the configured steps until a pause or a terminal result.
Dolphin commits a PostgreSQL checkpoint and its audit entries together at that
boundary. If the API stops mid-request, check the saved prompt before retrying.
An escalation or timer wait takes an explicit `{"ack": true}` or
`{"timeout": true}` event. There is no background timer service.

## 🛠️ Builder (local model)

The builder drafts agents with a local model through [Ollama](https://ollama.com), with no paid API. The model only drafts names, roles, document tags and steps. Risk tier, approval status and rule sets are set by plain Python, and a request that tries to set its own limits ("use 18 % oxygen") is refused before it reaches the model.

```bash
ollama pull qwen2.5:7b
```

Set `DOLPHIN_OLLAMA_URL` / `DOLPHIN_OLLAMA_MODEL` if Ollama isn't on `http://localhost:11434`. All rule sets are drafts for now, so demos need `DOLPHIN_ALLOW_DRAFT_RULE_SETS=1`. `RUN_BUILDER_ACCEPTANCE=1` runs the builder acceptance requests on the real model (slow on CPU).

**Generated steps** ([`builder/generate.py`](builder/generate.py)): checklist items are copied word for word from the procedure paragraph they cite, so the model can't reword a safety step. For enclosed space entry the gas test, permit, sign-off, retests and evacuation always come from the reviewed steps in [`configs/ese_entry_m1.yaml`](configs/ese_entry_m1.yaml); the generated steps go around them. A job no procedure covers gets general good practice, and its checklists say so.

## 🧰 Tech stack

| | |
| --- | --- |
| **Backend** | Python 3.11 · FastAPI · Pydantic · PostgreSQL 16 (psycopg) |
| **Builder** | Qwen2.5 7B on Ollama, behind an `LLMProvider` interface |
| **Search** | PyMuPDF parsing · `multilingual-e5-base` embeddings · FAISS · PostgreSQL full text · `bge-reranker-base` |
| **Safety** | Plain-Python rule checks on YAML rule sets · JSON Schema validation |
| **Access** | JWT logins with roles · scrypt password hashing |
| **Ops** | Docker Compose · CPU-only PyTorch · pytest |

No LangChain, no GPU, no paid APIs.

## 📁 Project layout

```
contracts/     shared models and interfaces (changed only by a jointly reviewed PR)
builder/       local-model provider (Ollama) and build_agent: request to checked config
blocks/        the 9 blocks, their settings schemas, config validator, report templates
rules/         rule sets, check_rules(), risk tiers and role settings (rules/policy/)
knowledge/     PDF parsing, embeddings, FAISS index, hybrid search, eval sets, quiz banks
records/       logins, roles and the append-only audit log
runtime/       step runner with PostgreSQL checkpoints at waits and completion
fakeruntime/   in-memory runner for isolated block tests
api/           FastAPI app
db/            PostgreSQL schema
configs/       agent configs (YAML) and DEV-ONLY test users
docs/          plan, decisions, search tuning, SAMPLE documents
tests/         pytest suite: safety scenarios, search, blocks, API
```

## 🐳 Tests without Docker

```bash
python -m venv .venv
.venv/Scripts/pip install torch --index-url https://download.pytorch.org/whl/cpu
.venv/Scripts/pip install -e ".[dev,docs,ml]"
.venv/Scripts/python -m pytest
```

Database tests run when `DATABASE_URL` points at the Compose database (`postgresql://dolphin:dolphin_dev_only@localhost:5432/dolphin`). Set `RUN_SEARCH_EVAL=1` to also run the real-model search evaluation.

## 📚 Docs

| | |
| --- | --- |
| [Exposure-limit options](docs/exposure-limit-options.md) | Why H₂S and CO limits come from UK HSE EH40 2020 |
| [Search tuning](docs/search-tuning.md) | How search reaches 9/10 on a held-out question set |
| [Screen requirements](docs/mockup-requirements.md) | Every function on the target screens, and the decisions made |
| [Contract changes](docs/contracts-notes.md) | Agreed changes to the shared interfaces |
