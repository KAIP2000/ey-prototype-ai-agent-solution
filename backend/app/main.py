import time
import os
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.agents.runtime import AcmeAgent
from app.api.router import router
from app.db.in_memory import InMemoryAcmeStore
from app.memory.session_memory import SessionMemory
from app.tools.gateway import AcmeToolGateway


def create_app() -> FastAPI:
    app = FastAPI(title="Acme Agentic Assistant", version="0.1.0")
    if os.getenv("ACME_TOOL_BACKEND", "memory") == "mcp":
        from app.tools.mcp_gateway import MCPToolGateway
        app.state.gateway = MCPToolGateway()
    else:
        app.state.gateway = AcmeToolGateway(InMemoryAcmeStore())
    app.state.memory = SessionMemory()
    app.state.agent = AcmeAgent(app.state.gateway, memory=app.state.memory)
    app.state.health_services = {"backend": "ok", "postgres": "unknown", "redis": "unknown", "keycloak": "unknown", "mcp": "unknown"}
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID", str(uuid4()))
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Response-Time-Ms"] = str(round((time.perf_counter() - started) * 1000, 2))
        return response

    app.include_router(router)
    return app


app = create_app()
