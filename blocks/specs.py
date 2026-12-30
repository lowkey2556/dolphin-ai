"""BlockSpecs for the 9 blocks in the library (Person A publishes, the builder reads).

Settings schemas deliberately have no place for a safety threshold. Limits
live only in approved rule-set files (rules/*.yaml) and are referenced by id.
Every schema sets additionalProperties: false, so a config that tries to add
e.g. "min_oxygen": 18 fails validation.
"""

from contracts.models import BlockSpec
from rules.roles import load_role_settings

SCHEMA = "https://json-schema.org/draft/2020-12/schema"

STEP_ID = {"type": "string", "pattern": "^[a-z][a-z0-9_]*$"}
ROLE = {"type": "string", "pattern": "^[a-z][a-z0-9_]*$"}
TAG = {"type": "string", "pattern": "^[a-z][a-z0-9_]*$"}
RULE_SET_ID = {"type": "string", "pattern": "^[a-z][a-z0-9_]*_v[0-9]+$"}

# Steps drawn from the approved documents at run time; nobody writes them into a config.
PROCEDURE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["query", "tags"],
    "properties": {
        "query": {"type": "string", "description": "What to look up, e.g. 'What to do if the gas readings fail'."},
        "tags": {"type": "array", "items": TAG, "minItems": 1},
    },
}

# Fixed report templates; the template block can only use one of these.
TEMPLATE_IDS = ["ese_entry_permit", "gas_test_record", "inspection_record", "training_record", "run_summary"]

ASK_INPUTS = BlockSpec(
    type="ask_inputs",
    description=(
        "Ask the user for one or more values, such as the space name, the names of "
        "the entrants, or gas meter readings. Each field has a name, a label shown "
        "to the user, and a type (text, number, choice, yes_no or date). Use it for "
        "anything the agent needs to know from the person running it. For gas "
        "readings, name the fields exactly as the rule set's inputs (O2, CO2, LFL, "
        "H2S, CO) so the rule check can read them, and add a date field named "
        "calibration_valid_until for the gas detector's calibration."
    ),
    settings_schema={
        "$schema": SCHEMA,
        "type": "object",
        "additionalProperties": False,
        "required": ["fields"],
        "properties": {
            "intro": {"type": "string", "description": "Short text shown above the fields."},
            "fields": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["name", "label", "type"],
                    "properties": {
                        "name": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                        "label": {"type": "string"},
                        "type": {"enum": ["text", "number", "choice", "yes_no", "date"]},
                        "unit": {"type": "string", "description": "e.g. '% vol', 'ppm', '% LFL'"},
                        "choices": {"type": "array", "items": {"type": "string"}, "minItems": 2},
                        "required": {"type": "boolean", "default": True},
                    },
                },
            },
        },
    },
    safety_critical=False,
)

SEARCH_DOCS = BlockSpec(
    type="search_docs",
    description=(
        "Search the approved ship documents (SMS procedures, forms, guidance) and "
        "answer with the matching passages and their citations (document, section, "
        "page). Limit the search with document tags, e.g. 'enclosed_space' or "
        "'engine_room'. Use it whenever the agent must tell the user what a "
        "procedure says; never answer procedure questions without it."
    ),
    settings_schema={
        "$schema": SCHEMA,
        "type": "object",
        "additionalProperties": False,
        "required": ["tags"],
        "properties": {
            "query": {
                "type": "string",
                "description": "Fixed question to search for. Leave out to use the user's question at run time.",
            },
            "tags": {"type": "array", "items": TAG, "minItems": 1},
            "k": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
        },
    },
    safety_critical=False,
)

RULE_CHECK = BlockSpec(
    type="rule_check",
    description=(
        "Check readings against an approved rule set, for example gas readings "
        "against the enclosed space atmosphere rule set. Give the rule set by its "
        "id and the step that collected the readings. The result is pass or fail "
        "per rule, with the source of each limit. Never put limit numbers here: "
        "the limits come only from the approved rule-set file. A missing reading "
        "fails. A gas detector whose calibration_valid_until date has passed, or "
        "is missing, fails too. For the entry permit rule set, collect permit_valid_hours "
        "in the readings step; to check during entry that the issued permit has not "
        "expired, set permit_from to the step that issued it: the approval step, or without "
        "one the permit rule_check done before entry. Use 'next' "
        "with pass and fail branches after this step."
    ),
    settings_schema={
        "$schema": SCHEMA,
        "type": "object",
        "additionalProperties": False,
        "required": ["rule_set", "readings_from"],
        "properties": {
            "rule_set": RULE_SET_ID,
            "readings_from": {**STEP_ID, "description": "Id of the ask_inputs step that collected the readings."},
            "permit_from": {**STEP_ID, "description": "Id of the step that issued the permit: the approval step, "
                            "or the permit rule_check done before entry. Hours left count from then."},
        },
    },
    safety_critical=True,
)

CHECKLIST = BlockSpec(
    type="checklist",
    description=(
        "Show a list of items the user must tick off, such as permit preconditions "
        "(space isolated, ventilated, rescue team ready). Each item has an id and "
        "text. If any required item is not ticked, the step fails. Use 'next' with "
        "pass and fail branches after this step."
    ),
    settings_schema={
        "$schema": SCHEMA,
        "type": "object",
        "additionalProperties": False,
        "required": ["title", "items"],
        "properties": {
            "title": {"type": "string"},
            "items": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "text"],
                    "properties": {
                        "id": STEP_ID,
                        "text": {"type": "string"},
                        "required": {"type": "boolean", "default": True},
                        "source_tag": {**TAG, "description": "Document tag the item comes from, for citation."},
                        "citation": {"type": "object", "description": "Set by the app when the text is a manual's own line. Leave it out.",
                                     "additionalProperties": False, "required": ["doc_id", "section", "page", "quote"],
                                     "properties": {"doc_id": {"type": "string"}, "section": {"type": "string"},
                                                    "page": {"type": "integer"}, "quote": {"type": "string"}}},
                    },
                },
            },
        },
    },
    safety_critical=False,
)

QUIZ = BlockSpec(
    type="quiz",
    description=(
        "Ask the user multiple-choice questions to train or test them, for example "
        "junior engineers on engine room inspections. Questions are either written "
        "into the settings or drawn from documents with the given tags. Each answer "
        "is explained with a citation. Use it for learning agents."
    ),
    settings_schema={
        "$schema": SCHEMA,
        "type": "object",
        "additionalProperties": False,
        "required": ["title", "source"],
        "properties": {
            "title": {"type": "string"},
            "source": {"enum": ["fixed", "from_docs"]},
            "tags": {"type": "array", "items": TAG, "description": "Needed when source is from_docs."},
            "num_questions": {"type": "integer", "minimum": 1, "maximum": 30, "default": 5},
            "pass_mark_percent": {"type": "integer", "minimum": 0, "maximum": 100, "default": 80},
            "questions": {
                "type": "array",
                "description": "Needed when source is fixed.",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["text", "choices", "answer_index"],
                    "properties": {
                        "text": {"type": "string"},
                        "choices": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 6},
                        "answer_index": {"type": "integer", "minimum": 0},
                        "explanation": {"type": "string"},
                    },
                },
            },
        },
        "allOf": [
            {"if": {"properties": {"source": {"const": "fixed"}}},
             "then": {"required": ["questions"]}},
            {"if": {"properties": {"source": {"const": "from_docs"}}},
             "then": {"required": ["tags"]}},
        ],
    },
    safety_critical=False,
)

APPROVAL = BlockSpec(
    type="approval",
    description=(
        "Stop and wait until the right person approves, for example the responsible "
        "officer preparing an entry permit and the master authorising it. Name the "
        "approval policy by its id; the company's role settings say which roles that "
        "means. Never list roles here. For a policy that depends on the space (deck or "
        "engine), give the step that asked for space_type. The run pauses (use a wait "
        "for 'approval') and continues on 'pass' if approved or 'fail' if rejected. "
        "The approver's name, role and time are recorded."
    ),
    settings_schema={
        "$schema": SCHEMA,
        "type": "object",
        "additionalProperties": False,
        "required": ["policy", "subject"],
        "properties": {
            "policy": {"enum": sorted(load_role_settings().approvals),
                       "description": "Approval policy id from the company role settings."},
            "space_type_from": {**STEP_ID, "description": "Step whose values hold space_type (deck or engine)."},
            "subject": {"type": "string", "description": "What is being approved, e.g. 'Entry permit for No. 2 ballast tank'."},
            "show_steps": {
                "type": "array", "items": STEP_ID,
                "description": "Steps whose results the approver sees before deciding.",
            },
        },
    },
    safety_critical=True,
)

ESCALATE = BlockSpec(
    type="escalate",
    description=(
        "Alert people in the given roles, for example the officer of the watch "
        "when a gas reading fails or the attendant raises the alarm. Add a wait "
        "for 'escalation_ack' with a timeout to go to another step if nobody "
        "acknowledges in time. 'procedure' looks up what the approved documents say "
        "to do now, shown while the alert waits; the alert itself never waits for it."
    ),
    settings_schema={
        "$schema": SCHEMA,
        "type": "object",
        "additionalProperties": False,
        "required": ["to_roles", "message"],
        "properties": {
            "to_roles": {"type": "array", "items": ROLE, "minItems": 1},
            "message": {"type": "string"},
            "severity": {"enum": ["info", "urgent", "emergency"], "default": "urgent"},
            "include_steps": {"type": "array", "items": STEP_ID},
            "procedure": {**PROCEDURE, "description": "What to look up in the approved documents."},
        },
    },
    safety_critical=True,
)

RECOVER = BlockSpec(
    type="recover",
    description=(
        "When a check fails, let the person running the agent choose: follow the recovery "
        "steps themselves, or refer the problem to an officer. The steps are not written here: "
        "'procedure' says what to look up, and the matching section of the approved documents "
        "is shown with its citations. If no document covers it, only referring is offered. Put "
        "it on the 'fail' branch of a rule_check, checklist or approval. 'next' needs both "
        "branches: 'pass' (steps done) goes back to the step that enters the readings or ticks "
        "the items again, never past the failed check; 'fail' (referred) goes to an escalate step."
    ),
    settings_schema={
        "$schema": SCHEMA,
        "type": "object",
        "additionalProperties": False,
        "required": ["title", "procedure"],
        "properties": {
            "title": {"type": "string", "description": "What is wrong, e.g. 'NO-GO: do not enter.'"},
            "procedure": PROCEDURE,
        },
    },
    safety_critical=True,
)

TEMPLATE = BlockSpec(
    type="template",
    description=(
        "Fill a fixed report template with results from earlier steps. Pick the template "
        "that matches the job: inspection_record for inspections, checks and rounds; "
        "training_record for training and quizzes; gas_test_record only for gas tests; "
        "ese_entry_permit only for enclosed space entry permits; run_summary for anything "
        "else. The wording of the template is fixed; only the collected values are filled "
        "in. Works offline."
    ),
    settings_schema={
        "$schema": SCHEMA,
        "type": "object",
        "additionalProperties": False,
        "required": ["template_id"],
        "properties": {
            "template_id": {"enum": TEMPLATE_IDS},
            "fields_from": {"type": "array", "items": STEP_ID},
        },
    },
    safety_critical=False,
)

BLOCK_SPECS: list[BlockSpec] = [
    ASK_INPUTS, SEARCH_DOCS, RULE_CHECK, CHECKLIST, QUIZ, APPROVAL, ESCALATE, RECOVER, TEMPLATE,
]
