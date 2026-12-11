# Manager's mockups: what they require

11 Dec 2026, Person A. Agreed with Person B on 11 Dec 2026; the manager left the gas-limit question to the team (see Decisions).

## Decisions (11 Dec 2026)

1. **Limits shown on screen come only from the approved rule set**, with the source of each value next to it. The mockup's "Limit (Company)" figures (O₂ 19.5–23.5 %, CO ≤ 25 ppm) are not used. The manager asked the team to choose; Person A's choice, agreed by Person B:
   - The baseline stays `ese_atmosphere_v1`: MSC.581(110) for O₂, CO₂ and flammable gas, and EH40 2020 for H₂S and CO.
   - A company may add its own rule set later, only from a named company SMS document and approved by an officer. It may be **stricter** than the baseline, never looser. Its O₂ lower bound can't go below 20.9 %, because 19.5 % would let someone enter a space MSC.581(110) treats as unsafe.
   - Limits are shown as strict ("below 10 ppm"), as the rule check applies them, not "≤".
2. **GO/NO-GO comes only from the rule check.** The AI summary may explain the result in plain words but never decides or restates safety on its own.
3. **M2 stays as planned.** After M2, in this order: run history, then permit and checklist generation. Photo upload and learning progress come later.


The manager shared four screens as the target for the product:
1. Engine Room Inspection Agent, step 1 of 5 (Plan Inspection)
2. Engine Room Inspection Learning Agent (Resume Learning)
3. Enclosed Space Entry Agent, step 1 of 5 (Operation Details)
4. Enclosed Space Entry, a completed execution (ESE-2026-0012)

The look doesn't have to match. **Every function shown has to be there**, and it can be better. This note lists each function, whether the plan covers it, and who would build it.

## Two safety conflicts in screen 4 (resolved, see Decisions)

**1. The gas limits on the screen are not the ones the safety check uses.**

| Gas | Mockup "Limit (Company)" | Our approved-source rule set | Source |
| --- | --- | --- | --- |
| O₂ | 19.5–23.5 % | 20.9 % | MSC.581(110) para 7.4.1 |
| CO₂ | ≤ 0.5 % | below 0.5 % | MSC.581(110) para 7.4.2 |
| Flammable gas | < 1 % LEL | below 1 % LFL | MSC.581(110) para 7.4.3 |
| CO | ≤ 25 ppm | below 10 ppm | 50 % of EH40 2020 8-hour limit (para 7.4.4) |
| H₂S | not shown | below 2.5 ppm | 50 % of EH40 2020 8-hour limit (para 7.4.4) |

With our rules, O₂ at 19.5 % or CO at 20 ppm is **NO-GO**. The mockup would show both as safe. The plan's rules say limits live only in approved rule-set files, every value cites its source, and "nothing is copied from mock-ups".

**Proposal:** the screen shows whatever limits the approved rule set holds, with their source. If the company really uses other limits (e.g. 19.5–23.5 % O₂ from its own SMS), that becomes a separate rule set with the company document as its named source, approved by an officer. Never a number on a screen. **Question for the manager:** where did "Limit (Company)" come from? If there's a real company SMS, we need that document.

**2. The "Dolphin AI – Summary" must not judge safety.** It says readings are "within company limits". The plan says the LLM "may explain a result, never change it". **Proposal:** the GO/NO-GO sentence comes from the rule check through fixed wording. The AI may only add a plain-language description around it, and can never say "safe" on its own.

## Functions by screen

Status: ✅ in the plan, ◐ partly (blocks exist, more needed), ❌ not in the plan. Owner: A = Person A (blocks, knowledge, safety, records), B = Person B (builder, runtime, React app).

### All agents

| Function | Status | Owner | Notes |
| --- | --- | --- | --- |
| Stepper (Step 1 of 5, progress bar) | ◐ | B | The steps come from the agent's config; B draws them as a stepper. |
| "Ask Dolphin" side panel with cited answers | ✅ | A search, B panel | `search_docs` already returns citations. |
| Agent capabilities / guidance panel | ◐ | B | Can come from the agent's config and block descriptions. |
| References (company checklist, SMS procedures) | ✅ | A | Citations link to the source documents. |
| Save as draft, Back to My Agents, New Chat | ◐ | B | Runs must be stored (see history). |
| Execution / inspection history with IDs (ESE-2026-0013, ERI-2026-0046) | ❌ | A storage, B screens | Runs are in memory today. Needs a runs table and readable IDs. |
| Run again, Duplicate, Export | ❌ | B, A for export files | |
| Notes on a run | ❌ | A storage, B screens | |
| Approvals & history tab, execution timeline | ◐ | B | The audit log already records every step, approval and who did it; B shows it. |

### Engine Room Inspection Agent (screen 1)

| Function | Status | Owner | Notes |
| --- | --- | --- | --- |
| Plan form: vessel, date, inspection type, conducted by, scope areas, remarks | ✅ | A | `ask_inputs` (needs select and multi-select field types). |
| Inspection checklist with explanations and acceptable limits | ◐ | A | `checklist` + cited explanations. Acceptable limits must come from SMS documents with citations, never from the AI. |
| Findings: photos, Normal / Minor / Major | ❌ | A storage, B upload | Needs file upload and a findings field type. |
| Inspection report as a PDF | ◐ | A | The template block writes fixed text today; PDF export is new. |
| Vessel and crew dropdowns | ❌ | A data, B screens | Needs a ships and crew list. Free text until then? |

### Engine Room Learning Agent (screen 2)

| Function | Status | Owner | Notes |
| --- | --- | --- | --- |
| Topics per system, with explanations | ◐ | A | From SMS docs with citations; topics must be defined per system. |
| Practice quiz | ✅ | A | Engine room question bank exists (9 questions). |
| Progress per system (80 %, 60 %…), overall %, resume where you left off | ❌ | A storage, B screens | Needs per-user progress records. |
| Recent learning sessions | ❌ | A storage, B screens | |
| Learning resources: infographics, slides, video | ❌ | ? | Who makes the content? Not something to generate. |
| Load company checklist to continue from the exact item | ❌ | A ingest, B upload | Uploading a document during a run. |

### Enclosed Space Entry Agent (screens 3 and 4)

| Function | Status | Owner | Notes |
| --- | --- | --- | --- |
| Operation details: vessel, space, purpose, work description, planned date and time window | ✅ | A | `ask_inputs`. |
| Related work permits (hot work, cold work, electrical isolation) | ◐ | A | A multi-select input; the other permits themselves aren't in scope. |
| Crew & hazards: responsible person, competent person, entrants, attendant, rescue team | ◐ | A | Inputs exist; checking that each person holds the right role is new. |
| Atmosphere testing with GO/NO-GO | ✅ | A | `rule_check` on the approved rule set (see conflict 1). |
| Gas detector ID and calibration valid | ❌ | A | Proposal: an expired calibration gives NO-GO, as a plain rule check. |
| Safety & verification checklist | ✅ | A | `checklist`. |
| Review & approval by the master / officer | ✅ | A block, B screens | `approval` with role check and four-eyes. Who approves is still the open question that blocks M2. |
| Documents generated: entry permit (PDF), risk assessment (Excel), entry verification checklist (PDF), crew safety briefing (PowerPoint) | ❌ | A | The plan has one fixed text template. Four file types is new work. The risk-assessment content must come from an SMS template, not be invented. |
| Status "Approved & Completed" | ◐ | B | From the run's outcome and the approval. |

## What this means for the milestones

- **M2 (builder) can stay as planned.** Its acceptance tests don't need any ❌ item. The builder must also be able to produce agents that use the new input types (select, multi-select, findings).
- **Proposal:** add the ❌ items to M3, or a new M4, once the manager confirms which are needed for the demo. The biggest are: run history and storage, document generation in four formats, learning progress, and photo upload.
- **Needed from the manager:** an answer to conflict 1, a list of must-haves for the demo, and who supplies videos, slides and the company checklist.
