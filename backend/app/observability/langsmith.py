"""Small LangSmith adapter; trace IDs remain useful when telemetry is disabled locally."""

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.config import settings

logger = logging.getLogger(__name__)


class LangSmithTracer:
    def __init__(self) -> None:
        self.enabled = bool(__import__("os").getenv("LANGSMITH_API_KEY"))

    def record(self, trace_id: str, name: str, inputs: dict[str, Any], outputs: dict[str, Any]) -> None:
        if not self.enabled:
            return
        try:
            from langsmith import Client
            client_kwargs = {}
            if settings.langsmith_workspace_id:
                client_kwargs["workspace_id"] = settings.langsmith_workspace_id
            client = Client(**client_kwargs)
            run_id = uuid4()
            client.create_run(
                id=run_id,
                name=name,
                run_type="chain",
                inputs=inputs,
                project_name=settings.langsmith_project,
                # LangSmith's Python client serializes timestamps using
                # ``datetime.isoformat()``. Passing epoch milliseconds creates
                # the run successfully but prevents its completion update.
                start_time=datetime.now(timezone.utc),
                extra={"metadata": {"trace_id": trace_id}},
            )
            client.update_run(
                run_id,
                outputs=outputs,
                end_time=datetime.now(timezone.utc),
            )
            # The SDK batches HTTP writes; flush so the completed state is visible
            # immediately in the LangSmith UI instead of waiting for process teardown.
            client.flush()
        except Exception:
            # Observability must never turn a successful customer response into a 500.
            logger.exception("LangSmith trace emission failed; continuing without telemetry")
