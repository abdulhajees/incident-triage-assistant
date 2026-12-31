from pathlib import Path
from triage.models.schemas import TraceSpan, TriageResult


class TraceStore:
    def __init__(self, log_path: str) -> None:
        self._log_path = Path(log_path)
        self._records: list[TriageResult] = []

    def append(self, result: TriageResult) -> None:
        self._records.insert(0, result)
        self._records = self._records[:100]
        self._log_path.parent.mkdir(parents=True, exist_ok=True)
        with self._log_path.open("a", encoding="utf-8") as fh:
            fh.write(result.model_dump_json() + "\n")

    def append_span(self, trace_id: str, span: TraceSpan) -> TriageResult | None:
        for idx, rec in enumerate(self._records):
            if rec.trace_id == trace_id:
                updated = rec.model_copy(update={"traces": [*rec.traces, span]})
                self._records[idx] = updated
                self._log_path.parent.mkdir(parents=True, exist_ok=True)
                with self._log_path.open("a", encoding="utf-8") as fh:
                    fh.write(updated.model_dump_json() + "\n")
                return updated
        return None

    def list_recent(self, limit: int = 25) -> list[TriageResult]:
        return self._records[:limit]

    def get_by_trace_id(self, trace_id: str) -> TriageResult | None:
        return next((r for r in self._records if r.trace_id == trace_id), None)
