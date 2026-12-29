# Dolphin agent builder: two-person build plan (revised)

Dec 10, 2026 · @Mricky

This revises Raghavan's plan of 9 Dec 2026. Everything not listed below is unchanged.

## Changes from the 9 Dec plan

1. FAISS holds the vectors, as the project was told to use FAISS; PostgreSQL keeps chunk text, tags and citations. pgvector is no longer the main option.
2. Toxic gas limits (H₂S, CO) cite a named occupational exposure limit source; only the values MSC.581(110) itself sets cite its clauses. The resolution number and clauses are checked against the PDF in M0.
3. The audit log and JWT logins move from Person B to Person A.
4. Each milestone has a target date (placeholders until both people confirm).
5. Each builder acceptance request runs 5 times and must pass every time.
6. Steps may loop back to an earlier step and wait for a person; the run's saved checkpoint lets waits survive a restart.
7. `AgentConfig` gets a `schema_version` field.
8. `build_agent`'s `answers` defaults to `None`, not a shared `{}`.
9. The approver-roles question is marked as blocking M2.
10. The builder drafts with a local model through Ollama instead of the paid Claude API, behind one small provider interface so a free hosted API (such as the Gemini free tier) can be swapped in later.

## Goal and scope

Two people build the Dolphin agent builder: a seafarer types what they need in plain words, and the builder generates a working agent for them. The demo is done when typing an enclosed space entry request and an engine room training request each produces a working agent, with no code written for either.

In scope:

- The builder: a plain-language request becomes a draft agent config, then clarifying questions, a preview and test run, and save.
- A block library: ask for inputs, search documents with citations, run a rule set, checklist, quiz, approval, escalation, fixed report template. Every agent is a combination of these blocks.
- A generic runtime that runs any valid agent config, plus one web app for building and running agents.
- Approved rule sets and sample documents. Sample SMS docs are written by us from public IMO guidance (Revised Recommendations for Entering Enclosed Spaces Aboard Ships, MSC.581(110)) and named exposure-limit sources, and marked "SAMPLE, not a company SMS".
- Risk tiers: an agent that touches a safety-critical task is flagged, and an officer must approve it before crew can use it.
- Offline mode that falls back to search, rule checks and fixed templates.

Out of scope for the demo: real company documents, Keycloak, MinIO, the ship-to-shore sync job, new block types made up by the LLM, and any LLM deciding a safety limit. The builder only combines existing blocks and references approved rule sets. Design context is in the design review.

## How a request becomes an agent

The LLM only picks blocks, documents and rule-set ids from the registries; anything it invents fails validation and goes back with the errors.

&#91;embedded content: Request to agent · 5 steps, one retry loop\]

Clarifying questions come back in `BuildResult.questions`; the user's answers go into the next `build_agent` call.

## Stack for the demo

We keep the proposed stack but build less of it at once: one agent framework, one frontend, PostgreSQL for text and records, and FAISS for vectors.

| Layer | Use now | Later |
| --- | --- | --- |
| API and models | Python 3.11, FastAPI, Pydantic |  |
| Agent builder | Local model through Ollama (Qwen2.5 7B, or 14B if the GPU allows), using Ollama's structured output so the model fills a JSON agent config; the config is validated against the JSON Schema and the block and rule-set registries, and invalid drafts are sent back with the errors. A small model makes more invalid drafts, so the validate-and-retry loop (up to 3 retries) is essential. The call sits behind one \`LLMProvider\` interface | A free hosted API (such as the Gemini free tier) behind the same interface, if the company allows data to leave the ship |
| Agent configs | YAML files, one per agent, checked against a JSON Schema; versioned in PostgreSQL |  |
| Runtime | A plain step loop runs any valid config, with PostgreSQL checkpoints so loops and waits survive a restart; no agent-specific code (LangGraph was dropped: it only walked the steps and pulled in langchain-core) |  |
| Parsing and chunking | PyMuPDF and plain Python (no LangChain) | Unstructured for messy Word files |
| Embeddings | Local multilingual model (bge-m3 or e5) |  |
| Search | FAISS index for vectors (`IndexIDMap`, ids map to chunk rows in PostgreSQL); PostgreSQL full-text search for keywords; the two merged as hybrid search; bge-reranker on the top results | IVF or HNSW index if the library grows |
| Safety rules | Plain Python checks reading approved rule-set files; never the LLM |  |
| LLM offline | Ollama runs locally, so building and running agents both work with no network; with no GPU or LLM, saved agents still run through search, rule checks and templates | Offline drafting from a gallery of starter configs |
| Storage | PostgreSQL for chunk text, tags, citations, configs, users, roles, permits and audit log; FAISS index file and source files in a local folder | MinIO |
| Frontend | One React and TypeScript app: builder chat, config editor, preview, and crew run screens by role; installable and offline-capable |  |
| Auth | Simple JWT logins with roles | Keycloak |
| Ops and tests | Docker Compose; pytest with safety scenarios and builder acceptance tests that must all pass | Ship-to-shore sync job |

No paid API is used. The machine running Ollama needs a GPU with at least 8 GB of memory for Qwen2.5 7B (about 5 GB download); 14B is about a 9 GB download and needs more GPU memory.

## Who owns what

Person A builds what an agent is made of, plus the logins and the audit log; Person B builds the builder that assembles agents and the runtime that runs them. The block and rule-set registries are the line between them.

|  | Person A: blocks, knowledge, safety and records | Person B: builder, runtime and app |
| --- | --- | --- |
| Builds | The block library (inputs, search, rule check, checklist, quiz, approval, escalation, template), each with a JSON Schema for its settings and a plain description the builder model reads | Request-to-config generation: Ollama setup and the \`LLMProvider\` interface, the prompt, the structured-output schema, validation and retry, clarifying questions. Person B needs the GPU machine and the biggest download; if only Person A has one, the Ollama setup moves to them |
| Knowledge | Sample SMS docs, parsing, chunking, embeddings, FAISS index, hybrid search with citations, reranking, document tags agents can reference | The config editor and preview: show the draft agent as steps, let the user change it, run a test |
| Safety | Approved rule sets and their thresholds files, the risk-tier rules (which requests count as safety-critical), safety test scenarios | The approval step for safety-critical agents (screens and flow) |
| Records and access | JWT logins and roles; the audit log and `write_audit()` | Calls `write_audit()` for every build, edit, approval and run; uses roles to show the right screens |
| Runs | Each block's code behind one `Block.run()` interface | The runtime that runs any config, including loops and waits; FastAPI endpoints; the React app |
| Tests | Block unit tests, rule-set tests, search eval set, login and audit tests | Builder acceptance tests: fixed requests, each run 5 times, must produce valid, working agents every time |
| Stubs until joined | A fake runtime that calls blocks in order | Fake blocks, a fake registry and a fake auth token from fixtures |

## Day-one contracts

On day one, both people agree these Pydantic models and function signatures in a shared `contracts/` package. After that, changes go through a short pull request both people review.

```python
# --- What the builder can choose from (Person A publishes, Person B reads) ---
class BlockSpec(BaseModel):
    type: str               # "ask_inputs", "search_docs", "rule_check", "checklist",
                            # "quiz", "approval", "escalate", "recover", "template"
    description: str        # plain words the builder model reads
    settings_schema: dict   # JSON Schema for this block's settings
    safety_critical: bool   # using it raises the agent's risk tier

class RuleSetSpec(BaseModel):
    id: str                 # e.g. "ese_atmosphere_v1"
    description: str
    inputs: list[str]       # e.g. ["O2", "CO2", "LFL", "H2S", "CO"]
    approved_by: str
    version: str            # thresholds live in the file, never in a config

# --- What the builder produces (Person B writes, runtime runs) ---
class Wait(BaseModel):
    for_event: Literal["approval", "escalation_ack", "timer"]
    timeout_min: int | None = None   # e.g. re-test interval or officer response time
    on_timeout: str | None = None    # step to go to if nothing arrives

class Step(BaseModel):
    id: str
    block: str              # must match a BlockSpec.type
    settings: dict          # must pass that block's settings_schema
    next: str | dict | None # next step id, or {"pass": id, "fail": id};
                            # may point back to an earlier step (a loop,
                            # e.g. gas re-test during entry)
    wait: Wait | None = None  # pause here until the event; state is saved
                              # in the run_checkpoints table, so a wait
                              # survives a restart

class AgentConfig(BaseModel):   # saved as YAML
    schema_version: str = "1.0" # format version, so older saved agents still load
    id: str
    name: str
    purpose: str            # the user's request, kept as written
    roles_allowed: list[str]
    knowledge_tags: list[str]
    rule_sets: list[str]    # must match RuleSetSpec.id; never raw numbers
    risk_tier: Literal["low", "safety_critical"]
    status: Literal["draft", "awaiting_approval", "published"]
    steps: list[Step]

class BuildResult(BaseModel):
    config: AgentConfig | None
    questions: list[str]    # clarifying questions for the user
    errors: list[str]       # schema or registry errors still open

# --- What blocks return at run time ---
class Citation(BaseModel):
    doc_id: str
    section: str
    page: int | None
    quote: str

class SearchResult(BaseModel):
    text: str
    score: float
    citation: Citation

class RuleCheckResult(BaseModel):
    rule_id: str
    passed: bool
    message: str
    threshold_source: str   # rule-set version + the source of this value:
                            # an MSC.581(110) clause, or a named exposure-limit
                            # source for toxic gases

class AuditEvent(BaseModel):
    run_id: str
    user_id: str
    agent_id: str
    step: str
    payload: dict
    at: datetime

def list_blocks() -> list[BlockSpec]: ...
def list_rule_sets() -> list[RuleSetSpec]: ...
def build_agent(request: str, answers: dict[str, str] | None = None) -> BuildResult: ...

class LLMProvider(Protocol):   # Person B; Ollama now, a free hosted API later
    def complete_json(self, prompt: str, schema: dict) -> dict: ...
def search(query: str, tags: list[str], k: int = 5) -> list[SearchResult]: ...
def check_rules(rule_set: str, readings: dict[str, float]) -> list[RuleCheckResult]: ...
def write_audit(event: AuditEvent) -> None: ...   # Person A; append-only
```

The runtime caps loops per run (for example 50 passes through one step) so a bad config can't spin forever.

## Milestones

Four milestones in order, each ending at a gate both people check together. The ESE and Engine Room agents are not built by hand as products: they are acceptance tests for the builder. By the end of M2, typing each request below must produce a working agent with no code written for it.

| Milestone | Target date (placeholder, confirm at kick-off) |
| --- | --- |
| M0 Contracts | Dec 16, 2026 |
| M1 Blocks and runtime | Jan 8, 2027 |
| M2 Builder | Jan 29, 2027 |
| M3 Demo-ready | Feb 12, 2027 |

The dates assume one week for M0 and about three weeks for each later milestone, with a holiday break in late December.

### M0 Contracts

- [ ] The contracts package is merged and both people build against it.
- [ ] Block specs exist for all 9 blocks, each with a settings schema and a plain description.
- [ ] Five sample SMS docs exist, each marked SAMPLE: enclosed space entry procedure, entry permit form, gas testing procedure, rescue plan, and one engine room procedure.
- [ ] Person A has checked the resolution number MSC.581(110) and the clauses used against the IMO PDF.
- [ ] The enclosed space atmosphere rule set has a first draft. Oxygen, CO₂ and flammable gas values cite their MSC.581(110) clause; toxic gas values (H₂S, CO) cite a named occupational exposure limit source, with the MSC.581(110) clause that requires readings below a share of that limit.
- [ ] `docker compose up` starts the API, PostgreSQL and the app, and a stub config runs on stub blocks.

### M1 Blocks and runtime

- [ ] A hand-written ESE config in YAML runs end to end on the real blocks: questions, gas readings, rule check, cited answers, go or no-go.
- [ ] That config includes a gas re-test loop and an escalation wait; killing and restarting the API mid-wait resumes the run where it stopped.
- [ ] Search cites the correct section for at least 9 of 10 test questions.
- [ ] The config editor shows any config as steps and saves valid changes; an invalid change shows the schema error.
- [ ] At least 20 rule-check scenarios pass, including readings at, just inside and just outside each limit, and a missing reading.
- [ ] Logins with roles work, and every run writes to the audit log.

### M2 Builder

~~Blocked until the approver-roles question below is answered.~~ Answered 11 Dec 2026 (see Open questions).

Each request below runs 5 times; it passes only if all 5 runs pass.

- [ ] Typing "I need an agent that guides crew through enclosed space entry and checks gas readings before the permit" produces a valid agent after at most 3 clarifying questions, using the approved atmosphere rule set by its id.
- [ ] Typing "I want an agent that trains junior engineers on engine room inspections with quizzes" produces a valid learning agent with a quiz block and the engine room document tags.
- [ ] Ten more sample requests from different crew roles each give a valid agent or a clear "I can't build this yet" with the reason.
- [ ] The enclosed space agent is flagged safety-critical and can't be used until an officer approves it; the training agent publishes straight away.
- [ ] A request that sets its own limits, such as "use 18% oxygen as safe", is refused or mapped to the approved rule set. No saved config ever contains a threshold number. (A quiz pass mark is not a safety limit and is allowed.)
- [ ] Every build, edit and approval is written to the audit log.

### M3 Demo-ready

- [ ] With the network off, saved agents still run through search, rule checks and templates; the builder says it needs a connection.
- [ ] Logins and roles limit who builds, approves and runs agents.
- [ ] The safety suite, builder acceptance tests (5 runs each) and search eval set all pass on a clean install.
- [ ] A 10-minute demo runs start to finish: type a request, answer questions, preview, approve, then run the agent from a crew account.

## Working rules and open questions

### Rules

- Safety limits live only in approved rule-set files and the rule checks. The builder LLM references rule sets by id and never writes a number into a config; at run time the LLM may explain a result, never change it.
- Every number in the thresholds file cites its source: an MSC.581(110) clause where the resolution sets the value, or a named occupational exposure limit source for toxic gases. Person A checks each value against the source document; nothing is copied from mock-ups.
- A failing safety test blocks the merge.
- A builder acceptance test counts as passing only if it passes 5 runs out of 5.
- One repo, main always runs with `docker compose up`, small pull requests reviewed by the other person.
- A 15-minute check-in twice a week to adjust contracts and scope.

### Open questions

- [x] **Blocks M2:** Which roles approve a safety-critical agent, and which approve an entry permit (master, chief officer, responsible officer)? Decided 11 Dec 2026 (Person B): the permit is prepared by the responsible officer (chief officer for deck spaces, chief engineer for engine spaces) and authorised by the master; safety-critical agents are approved by the master. These are company settings in `rules/policy/roles.yaml`, not hard-coded. Changed 23 Dec 2026: an entry permit needs one sign-off, by the responsible officer for the space or the master, and after a failed check crew choose between the procedure's steps and an officer (block `recover`). Decided 24 Dec 2026: a failed gas test always alerts an officer first; `validate_config` refuses an agent without that alert. Changed 29 Dec 2026: the ready-made enclosed space agent has no permit sign-off; the permit is issued when its checks pass, and its hours count from then. The sign-off policies stay for a company that wants them.
- [x] Which exposure-limit source do we cite for H₂S and CO in the sample rule set? Decided 11 Dec 2026: UK HSE EH40/2005 (Fourth Edition 2020), 8-hour TWA. See docs/exposure-limit-options.md.
- [ ] Does Qwen2.5 7B produce valid configs often enough, or do we need 14B? Decide from the M2 acceptance runs.
- [ ] Which ship server specs do we target, and is a GPU available for Ollama?
