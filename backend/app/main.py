from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.database.db import Base,engine
from app.api.routes import router
Base.metadata.create_all(bind=engine)
app=FastAPI(title=settings.app_name,version="2.0.0",description="Chat-first procurement quotation comparison and negotiation strategy.")
app.add_middleware(CORSMiddleware,allow_origins=[settings.frontend_url,"http://localhost:5173"],allow_credentials=True,allow_methods=["*"],allow_headers=["*"])
app.include_router(router)
@app.get("/health")
def health():return {"status":"ok","llm_mode":settings.llm_provider}
