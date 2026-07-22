from uuid import uuid4


def trace_id() -> str:
    """Stable trace identifier; LangSmith integration can attach this as metadata."""
    return f"trace-{uuid4()}"
