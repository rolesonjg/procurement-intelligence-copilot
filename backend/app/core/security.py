from datetime import datetime, timedelta, timezone
import bcrypt
from jose import jwt, JWTError
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from app.core.config import settings
from app.database.db import get_db
from app.database.models import User

bearer = HTTPBearer(auto_error=False)
def hash_password(password: str) -> str:
    raw = password.encode("utf-8")
    if len(raw) > 72: raise ValueError("Password must be at most 72 UTF-8 bytes.")
    return bcrypt.hashpw(raw, bcrypt.gensalt()).decode()
def verify_password(password: str, hashed: str) -> bool:
    raw = password.encode("utf-8")
    if len(raw) > 72: return False
    try: return bcrypt.checkpw(raw, hashed.encode())
    except ValueError: return False
def create_access_token(user_id: int):
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_minutes)
    return jwt.encode({"sub": str(user_id), "exp": exp}, settings.jwt_secret, algorithm=settings.jwt_algorithm)
def current_user(creds: HTTPAuthorizationCredentials = Depends(bearer), db: Session = Depends(get_db)):
    if not creds: raise HTTPException(401, "Authentication required")
    try:
        payload = jwt.decode(creds.credentials, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        user = db.get(User, int(payload["sub"]))
    except (JWTError, ValueError, KeyError): user = None
    if not user: raise HTTPException(401, "Invalid or expired token")
    return user
