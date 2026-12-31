import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class KnowledgeBundle:
    runbooks: list[dict[str, Any]]
    prior_incidents: list[dict[str, Any]]
    service_health: list[dict[str, Any]]
    deployments: list[dict[str, Any]]
    sample_incidents: list[dict[str, Any]]


def _read_json(name: str) -> list[dict[str, Any]]:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def load_knowledge_bundle() -> KnowledgeBundle:
    return KnowledgeBundle(
        runbooks=_read_json("runbooks.json"),
        prior_incidents=_read_json("prior_incidents.json"),
        service_health=_read_json("service_health.json"),
        deployments=_read_json("deployments.json"),
        sample_incidents=_read_json("sample_incidents.json"),
    )
