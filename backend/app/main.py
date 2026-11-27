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
from datetime import datetime, timezone

from langsmith import Client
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




@app.get("/api/debug/langsmith")
def debug_langsmith():
    """Temporary LangSmith connectivity diagnostic."""

    if not settings.langsmith_api_key:
        return {
            "status": "failed",
            "step": "configuration",
            "error": "LangSmith API key is missing",
        }

    client = None
    run_id = uuid.uuid4()
    project_name = settings.langsmith_project

    try:
        # 1. Initialize client
        client = Client(
            api_url=settings.langsmith_endpoint,
            api_key=settings.langsmith_api_key,
        )

        # 2. Verify project access
        projects = list(client.list_projects())

        matching_projects = [
            project for project in projects
            if project.name == project_name
        ]

        if not matching_projects:
            return {
                "status": "failed",
                "step": "project_access",
                "error": f"Project {project_name} not found",
            }

        # 3. Create a completed test run
        now = datetime.now(timezone.utc)

        client.create_run(
            id=run_id,
            name="render-langsmith-connectivity-test",
            run_type="chain",
            inputs={"test": "Render connectivity"},
            outputs={"status": "success"},
            project_name=project_name,
            start_time=now,
            end_time=now,
        )

        # 4. Flush pending trace submissions
        client.flush()

        logger.info(
            "LangSmith test run submitted: project=%s run_id=%s",
            project_name,
            run_id,
        )

        return {
            "status": "success",
            "authentication": "success",
            "project_access": "success",
            "trace_submission": "submitted",
            "project": project_name,
            "test_run_id": str(run_id),
        }

    except Exception as exc:
        logger.exception(
            "LangSmith diagnostic failed: %s",
            type(exc).__name__,
        )

        return {
            "status": "failed",
            "error_type": type(exc).__name__,
            "error": "Check Render logs for details.",
        }

    finally:
        if client:
            try:
                client.close()
            except Exception:
                logger.warning("LangSmith client close failed")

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