import sys
from datetime import datetime
from types import SimpleNamespace

from app.observability.langsmith import LangSmithTracer


def test_record_completes_run_with_datetime_timestamps(monkeypatch):
    created = {}
    updated = {}

    class FakeClient:
        def create_run(self, **kwargs):
            created.update(kwargs)

        def update_run(self, run_id, **kwargs):
            updated["run_id"] = run_id
            updated.update(kwargs)

        def flush(self):
            updated["flushed"] = True

    monkeypatch.setitem(sys.modules, "langsmith", SimpleNamespace(Client=FakeClient))
    tracer = LangSmithTracer()
    tracer.enabled = True

    tracer.record("trace-123", "acme_chat", {"message": "Client X"}, {"answer": "Done"})

    assert isinstance(created["start_time"], datetime)
    assert isinstance(updated["end_time"], datetime)
    assert updated["outputs"] == {"answer": "Done"}
    assert updated["flushed"] is True
