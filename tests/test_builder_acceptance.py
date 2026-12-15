"""M2 builder acceptance on the real local model. Skipped unless RUN_BUILDER_ACCEPTANCE=1.

Needs Ollama running with the model pulled (ollama pull qwen2.5:7b). Each request runs
5 times and must pass every time (plan M2). Clarifying questions get a fixed answer.
Slow on CPU: expect minutes per run.
"""

import os

import pytest

from builder.build import MAX_QUESTIONS, build_agent

pytestmark = pytest.mark.skipif(os.environ.get("RUN_BUILDER_ACCEPTANCE") != "1",
                                reason="set RUN_BUILDER_ACCEPTANCE=1 with Ollama running")
RUNS = 5
ANSWER = "Use the company defaults."


def build_with_answers(request):
    answers: dict[str, str] = {}
    for _ in range(MAX_QUESTIONS + 1):
        result = build_agent(request, answers, allow_draft_rule_sets=True)
        if not result.questions:
            return result
        answers |= {q.id: ANSWER for q in result.questions}
    return result


@pytest.mark.parametrize("run", range(RUNS))
def test_enclosed_space_entry(run):
    r = build_with_answers("I need an agent that guides crew through enclosed space entry "
                           "and checks gas readings before the permit")
    assert r.errors == [], r.errors
    assert r.config.risk_tier == "safety_critical" and "ese_atmosphere_v1" in r.config.rule_sets


@pytest.mark.parametrize("run", range(RUNS))
def test_engine_room_training(run):
    r = build_with_answers("I want an agent that trains junior engineers on engine room inspections with quizzes")
    assert r.errors == [], r.errors
    assert any(s.block == "quiz" for s in r.config.steps) and "engine_room" in r.config.knowledge_tags
    assert r.config.status == "published"
