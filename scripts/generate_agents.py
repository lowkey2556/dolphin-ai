"""Write the steps of the ready-made agents and save them in demo/agents/ (DEV/DEMO ONLY).

demo/jobs.yaml says what each agent is for and who may run it. The local model lays out
the steps from that and the ship's procedures (builder/generate.py). Generating ahead
means the app never waits for the model. Run it again when a job or a procedure changes,
read the notes and the diff, then load the result with scripts/load_demo_agents.py --replace.

Run:  python scripts/generate_agents.py [agent_id ...]     # needs Ollama; all agents by default
An agent that doesn't pass the checks is not saved, so the last good version stays.
"""

import json
import sys
from pathlib import Path

import yaml

from builder.generate import Job, generate_steps

ROOT = Path(__file__).resolve().parents[1]
JOBS, AGENTS = ROOT / "demo" / "jobs.yaml", ROOT / "demo" / "agents"


def load_jobs() -> list[Job]:
    return [Job.model_validate(j) for j in yaml.safe_load(JOBS.read_text(encoding="utf-8"))]


def main(only: list[str], provider=None) -> int:
    jobs = load_jobs()
    unknown = set(only) - {j.id for j in jobs}
    if unknown:
        print(f"not in {JOBS.name}: {', '.join(sorted(unknown))}")
        return 1
    failed = 0
    for job in jobs:
        if only and job.id not in only:
            continue
        result = generate_steps(job, provider=provider)
        if result.errors:
            failed += 1
            print(f"NOT SAVED {job.id}:\n" + "\n".join(f"  {e}" for e in result.errors))
            continue
        config = result.config.model_copy(update={"status": "draft"})       # the loader sets the real one
        path = AGENTS / f"{job.id}.json"
        path.write_text(json.dumps(config.model_dump(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"saved {path.name}: {len(config.steps)} steps")
        print("\n".join(f"  check: {n}" for n in result.notes))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
