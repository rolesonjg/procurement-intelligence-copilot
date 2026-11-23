from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.database.db import Base,engine
from app.api.routes import router
import logging
import time
logger = logging.getLogger(__name__)

from fastapi import Depends
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.database.db import get_db
start = time.perf_counter()
logger.info("Starting database initialization")

Base.metadata.create_all(bind=engine)

logger.info(
    "Database initialization completed in %.2f seconds",
    time.perf_counter() - start
)
app=FastAPI(title=settings.app_name,version="2.0.0",description="Chat-first procurement quotation comparison and negotiation strategy.")
app.add_middleware(CORSMiddleware,allow_origins=[settings.frontend_url,"http://localhost:5173"],allow_credentials=True,allow_methods=["*"],allow_headers=["*"])
app.include_router(router)
@app.get("/health")
def health():return {"status":"ok","llm_mode":settings.llm_provider}


@app.get("/health/database")
def database_health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        return {
            "status": "connected",
            "database": "postgresql"
            if db.bind.dialect.name == "postgresql"
            else db.bind.dialect.name
        }
    except Exception:
        return {"status": "error", "message": "Database connection failed"}
