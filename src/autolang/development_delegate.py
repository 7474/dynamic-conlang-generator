from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class DevelopmentDelegationRequest:
    task_title: str
    task_description: str
    acceptance_criteria: list[str]
    constraints: list[str]
    preferred_worker: str = "sonnet"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DevelopmentDelegationRequest":
        return cls(
            task_title=str(data.get("task_title", "DCG Development Task")),
            task_description=str(data.get("task_description", "")),
            acceptance_criteria=[str(x) for x in data.get("acceptance_criteria", [])],
            constraints=[str(x) for x in data.get("constraints", [])],
            preferred_worker=str(data.get("preferred_worker", "sonnet")),
        )


def build_worker_delegation_packet(req: DevelopmentDelegationRequest) -> dict[str, Any]:
    worker = req.preferred_worker if req.preferred_worker in {"sonnet", "luna"} else "sonnet"
    checklist = [f"- [ ] {x}" for x in req.acceptance_criteria]
    constraint_lines = [f"- {x}" for x in req.constraints]

    prompt = "\n".join(
        [
            f"Task: {req.task_title}",
            req.task_description,
            "",
            "Acceptance Criteria:",
            *(checklist or ["- [ ] Define acceptance criteria"]),
            "",
            "Constraints:",
            *(constraint_lines or ["- Keep changes minimal and backward compatible"]),
        ]
    ).strip()

    return {
        "worker": worker,
        "task_title": req.task_title,
        "delegation_prompt": prompt,
        "acceptance_checklist": req.acceptance_criteria,
        "constraints": req.constraints,
    }
