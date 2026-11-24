from contextlib import ExitStack, asynccontextmanager
import logging
import time

from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session
from langgraph.checkpoint.postgres import PostgresSaver

from app.core.config import settings
from app.database.db import Base, engine, get_db
from app.api.routes import router

logger = logging.getLogger(__name__)


def _psycopg_dsn(database_url: str) -> str:
    """Convert SQLAlchemy PostgreSQL URLs to a psycopg-compatible DSN."""
    return (database_url
            .replace("postgresql+psycopg://", "postgresql://", 1)
            .replace("postgresql+psycopg2://", "postgresql://", 1))


@asynccontextmanager
async def lifespan(app: FastAPI):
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
