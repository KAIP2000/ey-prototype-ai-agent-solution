import time
import os
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from redis import asyncio as redis

from app.api.router import router
from app.config import settings
from app.db.in_memory import InMemoryAcmeStore
from app.dev.evaluator import BuiltInRegressionEvaluator, EvaluationRunner
from app.dev.repository import InMemoryControlPlane, PostgresControlPlane
from app.dev.runtime import RuntimeAgentResolver
from app.evaluations.repository import EvaluationCenterRepository
from app.memory.session_memory import SessionMemory
from app.tools.gateway import AcmeToolGateway


def create_app(redis_client: Any = None) -> FastAPI:
    tool_backend = os.getenv("ACME_TOOL_BACKEND", "memory")
    owns_redis_client = redis_client is None and tool_backend == "mcp"
    operation_store = InMemoryAcmeStore() if tool_backend != "mcp" else None
    if owns_redis_client:
        redis_client = redis.from_url(settings.redis_url, decode_responses=True)

    control_plane = (
        PostgresControlPlane(settings.database_url)
        if tool_backend == "mcp" else InMemoryControlPlane(operation_store=operation_store)
    )
    evaluation_center = (
        EvaluationCenterRepository(settings.database_url)
        if tool_backend == "mcp" else None
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await control_plane.bootstrap()
        yield
        if owns_redis_client:
            await redis_client.aclose()
        if isinstance(control_plane, PostgresControlPlane):
            await control_plane.close()
        if evaluation_center is not None:
            await evaluation_center.close()

    app = FastAPI(
        title="Acme Agentic Assistant", version="0.1.0", lifespan=lifespan,
    )
    if tool_backend == "mcp":
        from app.tools.mcp_gateway import MCPToolGateway
        app.state.gateway = MCPToolGateway()
    else:
        app.state.gateway = AcmeToolGateway(operation_store)
    app.state.redis = redis_client
    app.state.memory = SessionMemory(redis_client)
    app.state.control_plane = control_plane
    app.state.evaluation_center = evaluation_center
    app.state.evaluation_inline = tool_backend != "mcp"
    app.state.evaluation_runner = EvaluationRunner(
        control_plane,
        BuiltInRegressionEvaluator(check_mcp_contract=tool_backend == "mcp"),
    )
    app.state.agent = RuntimeAgentResolver(
        control_plane, app.state.gateway, memory=app.state.memory,
        production_mcp=tool_backend == "mcp", evaluation_center=evaluation_center,
    )
    app.state.health_services = {"backend": "ok", "postgres": "unknown", "redis": "unknown", "keycloak": "unknown", "mcp": "unknown"}
    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID", str(uuid4()))
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Response-Time-Ms"] = str(round((time.perf_counter() - started) * 1000, 2))
        return response

    # Register CORS last so it wraps all other middleware and adds headers to error responses too.
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
    app.include_router(router)
    return app


app = create_app()
