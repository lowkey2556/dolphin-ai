# Contracts: agreed changes since day one

Person A proposed these 10 changes to the build plan's "Day-one contracts". Person B accepted all of them in the review of PR #1 (11 Dec 2026). They are now applied in `contracts/`.

| # | Where | Change | Why |
| --- | --- | --- | --- |
| 1 | `AuditEvent` | `run_id: str \| None = None`; new required `action`: `build`, `edit`, `approve`, `reject`, `publish`, `run_step`, `login`, `pin_set` or `role_change`. | Builds, edits, approvals and logins have no run. The audit log stores `action` and covers it in the hash chain. `GET /audit?action=login` filters by it. |
| 2 | `AuditEvent.at` | Must be timezone-aware (a naive datetime is refused); stored as UTC. | Ship and shore clocks must not mix. |
| 3 | `Block.run()` | `Block`, `RunState` and `BlockOutcome` moved from `blocks/base.py` to `contracts/` unchanged: `run(settings, state) -> BlockOutcome`, outcome `pass`, `fail`, `done` or `waiting`. | Person B's runtime calls it. The runtime pauses the run on `waiting` and passes the resume event in `state.event`. Loop counts and timeouts stay in the runtime. |
| 4 | `Step.next` | `str \| dict[Literal["pass","fail"], str] \| None`. | Only `pass` and `fail` keys are meaningful. |
| 5 | `RuleCheckResult` | New `status`: `pass`, `fail`, `missing` or `not_configured`. `passed` stays and must be True exactly when status is `pass`. | The UI and the audit log can tell an out-of-limit reading from a missing one. An unusable reading (non-numeric, negative, NaN) counts as `missing`. |
| 6 | `BuildResult.questions` | `list[Question(id, text)]`; `build_agent(answers=...)` is keyed by question id. | Answers still match if the model rewords a question on retry. |
| 7 | `search(tags=...)` | Documented: a chunk matches if it has ANY of the tags; no tags means all documents. | Already how it works. |
| 8 | `RuleSetSpec` | New `status: draft \| approved`; `approved_by` is `None` for a draft. | The builder can refuse draft rule sets outside tests. |
| 9 | Quiz `pass_mark_percent` | Allowed in configs; noted in the plan. | A quiz pass mark is not a safety limit. |
| 10 | `Wait.on_timeout` | May point to the same step to re-escalate. Each re-escalation counts toward the runtime's loop cap; when the cap is hit, the run stops with NO-GO. | No endless re-escalation. The fake runtime does this (`fakeruntime/runner.py`). |

Proposed 23 Dec 2026, for both to review in the pull request:

| # | Where | Change | Why |
| --- | --- | --- | --- |
| 11 | `RunState` | `prompt: dict = {}`: what this step showed while it waited. | The `recover` block records the procedure steps the person saw, without searching again. |
| 12 | Block types | New block `recover`. | After a failed check, crew follow the procedure's steps or refer it to an officer. |

Other changes need a PR that both Person A and Person B review.
