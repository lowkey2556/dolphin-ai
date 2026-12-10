# Contracts: proposed changes (not applied)

`contracts/` matches the build plan's "Day-one contracts" exactly. These are proposals from Person A for Person B to accept or reject. None of them is in the code yet.

| # | Where | Issue | Proposal |
| --- | --- | --- | --- |
| 1 | `AuditEvent.run_id` | M2 requires auditing every build, edit and approval, and those have no run. A required `run_id` forces a fake value. | `run_id: str \| None = None` and add `action: Literal["build", "edit", "approve", "reject", "publish", "run_step", "login"]`. |
| 2 | `AuditEvent.at` | Naive vs timezone-aware datetimes will mix between ship and shore. | Require UTC-aware datetimes (validator rejects naive). |
| 3 | `Block.run()` | The plan names one `Block.run()` interface, but its signature is not in the contracts. Person B's runtime calls it and Person A implements it. | Add before M1: `class Block(Protocol): spec: BlockSpec; def run(self, settings: dict, state: RunState) -> BlockOutcome` with `BlockOutcome(outcome: Literal["pass","fail","done","waiting"], output: dict, citations: list[Citation])`. |
| 4 | `Step.next` | Typed `str \| dict \| None`; nothing says which keys are allowed. | `str \| dict[Literal["pass","fail"], str] \| None`. `blocks/validate.py` already enforces this. |
| 5 | `RuleCheckResult` | A missing reading and an out-of-limit reading both give `passed=False`. The UI and the audit log should tell them apart. An OEL that is still TODO also needs to be distinct. | Add `status: Literal["pass","fail","missing","not_configured"]` and keep `passed` for compatibility. |
| 6 | `build_agent(answers: dict[str, str])` | Answers are keyed by question text. If the model rewords a question on retry, the answers no longer match. | Questions get ids: `questions: list[Question(id, text)]`, `answers: dict[question_id, str]`. |
| 7 | `search(tags=...)` | It's unclear whether tags match any or all. | Any of the tags (OR). Document this in the docstring. |
| 8 | `RuleSetSpec.approved_by` | A draft rule set has no approver. `list_rule_sets()` currently returns `"NOT APPROVED (draft)"`. | Add `status: Literal["draft","approved"]` so the builder can refuse drafts outside tests. |
| 9 | Quiz `pass_mark_percent` | M2 says "no saved config ever contains a threshold number". A quiz pass mark is a number but not a safety limit. | Treat it as allowed (not a safety limit), and say so in the plan. |
| 10 | `Wait.on_timeout` | For `escalation_ack` it is unclear whether a timeout re-escalates or moves on. | No change; `on_timeout` may point to the same step to re-escalate (as in `configs/stub_ese.yaml`). |
