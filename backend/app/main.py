from contextlib import ExitStack, asynccontextmanager
import logging
import os
import time
import uuid
from contextvars import ContextVar

from fastapi import FastAPI, Depends, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session
from langgraph.checkpoint.postgres import PostgresSaver

from app.core.config import settings
from app.database.db import Base, engine, get_db
from langsmith import traceable
logger = logging.getLogger(__name__)


def configure_langsmith_environment() -> bool:
    """Set LangSmith environment before importing LangChain-based API routes."""
    if not settings.langsmith_tracing:
        logger.warning("LangSmith tracing disabled: LANGSMITH_TRACING is false")
        return False

    if not settings.langsmith_api_key:
        logger.error("LangSmith tracing requested but LANGSMITH_API_KEY is missing")
        return False

    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key
    os.environ["LANGSMITH_ENDPOINT"] = settings.langsmith_endpoint
    os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project

    logger.warning(
        "LangSmith configured: enabled=%s api_key_present=%s project=%s",
        settings.langsmith_tracing,
        bool(settings.langsmith_api_key),
        settings.langsmith_project,
    )
    return True


# Configure tracing before importing routes/agents that use LangChain.
LANGSMITH_CONFIGURED = configure_langsmith_environment()

from app.api.routes import router

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


class RequestIdFilter(logging.Filter):
    """Attach a correlation ID to every log record without logging request bodies."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


def configure_observability() -> None:
    """Confirm the module-level LangSmith configuration during startup."""
    if LANGSMITH_CONFIGURED:
        logger.info("LangSmith tracing ready for project=%s", settings.langsmith_project)
    elif settings.langsmith_tracing:
        logger.error("LangSmith tracing is not configured; check Render environment variables")
    else:
        logger.warning("LangSmith tracing is disabled")


# Install the filter on root handlers after basic logging configuration is available.
for _handler in logging.getLogger().handlers:
    _handler.addFilter(RequestIdFilter())


def _psycopg_dsn(database_url: str) -> str:
    """Convert SQLAlchemy PostgreSQL URLs to a psycopg-compatible DSN."""
    return (database_url
            .replace("postgresql+psycopg://", "postgresql://", 1)
            .replace("postgresql+psycopg2://", "postgresql://", 1))


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_observability()
    started = time.perf_counter()
    logger.info("Starting database initialization")
    Base.metadata.create_all(bind=engine)
    logger.info("Database initialization completed in %.2f seconds", time.perf_counter() - started)

    app.state.checkpointer = None
    if engine.dialect.name == "postgresql":
        with ExitStack() as stack:
            saver = stack.enter_context(PostgresSaver.from_conn_string(_psycopg_dsn(settings.database_url)))
            saver.setup()
            app.state.checkpointer = saver
            logger.info("PostgreSQL LangGraph checkpointer initialized")
            yield
    else:
        logger.warning("LangGraph persistent memory requires PostgreSQL; checkpointer disabled for this database")
        yield


app = FastAPI(
    title=settings.app_name,
    version="2.0.0",
    description="Chat-first procurement quotation comparison and negotiation strategy.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url, "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)




@traceable(
    name="render-langsmith-connectivity-test",
    project_name="procurement-copilot"
)
def test_langsmith():
    return {"status": "LangSmith tracing successful"}


@app.get("/api/debug/langsmith")
async def debug_langsmith():
    return test_langsmith()


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    supplied_id = request.headers.get("X-Request-ID", "")
    # Accept only a conservative printable identifier; otherwise generate one.
    request_id = supplied_id[:80] if supplied_id and all(
        ch.isalnum() or ch in "-_." for ch in supplied_id
    ) else str(uuid.uuid4())
    request.state.request_id = request_id
    token = request_id_var.set(request_id)
    started = time.perf_counter()
    try:
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        logger.info(
            "HTTP request completed method=%s path=%s status=%s duration_ms=%.1f",
            request.method, request.url.path, response.status_code,
            (time.perf_counter() - started) * 1000,
        )
        return response
    except Exception:
        logger.exception(
            "Unhandled HTTP request failure method=%s path=%s",
            request.method, request.url.path,
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error", "request_id": request_id},
            headers={"X-Request-ID": request_id},
        )
    finally:
        request_id_var.reset(token)


@app.get("/health")
def health():
    return {"status": "ok", "llm_mode": settings.llm_provider}


@app.get("/health/database")
def database_health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        return {
            "status": "connected",
            "database": "postgresql" if db.bind.dialect.name == "postgresql" else db.bind.dialect.name,
        }
    except Exception:
        logger.exception("Database health check failed")
        return {"status": "error", "message": "Database connection failed"}