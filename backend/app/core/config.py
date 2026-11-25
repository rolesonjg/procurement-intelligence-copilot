from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "Procurement Intelligence Copilot"
    database_url: str = "sqlite:///./procurement.db"
    jwt_secret: str = "CHANGE_THIS_SECRET_BEFORE_DEPLOYMENT"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 720
    llm_provider: str = "demo"
    google_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    tavily_api_key: str | None = None
    upload_dir: str = "./uploads"
    chroma_dir: str = "./.chroma"
    google_oauth_client_secret_file: str = "./credentials/google-client-secret.json"
    google_oauth_redirect_uri: str = "http://localhost:8000/api/gmail/oauth/callback"
    gmail_scopes: str = "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send"
    frontend_url: str = "http://localhost:5173"
    max_upload_mb: int = 20
    langsmith_tracing: bool = False
    langsmith_api_key: str | None = None
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_project: str = "procurement-copilot"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
