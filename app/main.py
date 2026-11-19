import hmac
import json
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus

import jwt
import redis
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

DB_USER = os.environ["DB_USER"]
DB_PASSWORD = os.environ["DB_PASSWORD"]
DB_HOST = os.environ["DB_HOST"]
DB_PORT = os.environ["DB_PORT"]
DB_NAME = os.environ["DB_NAME"]

DATABASE_URL = (
    f"postgresql+psycopg2://{quote_plus(DB_USER)}:{quote_plus(DB_PASSWORD)}"
    f"@{DB_HOST}:{DB_PORT}/{DB_NAME}"
)

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    connect_args={"connect_timeout": 5},
)

bearer_scheme = HTTPBearer(auto_error=False)
JWT_SECRET = os.environ["JWT_SECRET"]
API_USERNAME = os.environ["API_USERNAME"]
API_PASSWORD = os.environ["API_PASSWORD"]
JWT_ALGORITHM = "HS256"
JWT_TTL = timedelta(hours=1)

CACHE_ENABLED = os.environ.get("CACHE_ENABLED", "true").lower() in {
    "1",
    "true",
    "yes",
}
CACHE_TTL_SECONDS = int(os.environ.get("CACHE_TTL_SECONDS", "45"))
REDIS_HOST = os.environ.get("REDIS_HOST", "")
REDIS_PORT = int(os.environ.get("REDIS_PORT", "6379"))
NOTES_LIST_CACHE_KEY = "notes:list"
CACHE_HITS_KEY = "cache:hits"
CACHE_MISSES_KEY = "cache:misses"

redis_client: redis.Redis | None = None
if CACHE_ENABLED and REDIS_HOST:
    redis_client = redis.Redis(
        host=REDIS_HOST,
        port=REDIS_PORT,
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=2,
    )

app = FastAPI(title="Lab 2 API")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/db-check")
def db_check():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from None
    return {"database": "ok"}


class NoteCreate(BaseModel):
    message: str = Field(min_length=1, max_length=500)


class NoteRead(BaseModel):
    id: int
    message: str
    author: str
    created_at: datetime


class AuthorRead(BaseModel):
    username: str
    notes_count: int
    latest_note_id: int | None = None


class CacheStats(BaseModel):
    enabled: bool
    ttl_seconds: int
    hits: int
    misses: int
    hit_ratio: float


def ensure_notes_table() -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    message TEXT NOT NULL,
                    author TEXT NOT NULL DEFAULT 'unknown',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
        )
        connection.execute(
            text(
                """
                ALTER TABLE notes
                ADD COLUMN IF NOT EXISTS author TEXT NOT NULL DEFAULT 'unknown'
                """
            )
        )


def _note_from_row(row) -> NoteRead:
    return NoteRead(
        id=row.id,
        message=row.message,
        author=row.author,
        created_at=row.created_at,
    )


def _cache_incr(key: str) -> None:
    if redis_client is None:
        return
    try:
        redis_client.incr(key)
    except redis.RedisError:
        return


def _cached_notes_list() -> list[NoteRead] | None:
    if redis_client is None:
        return None
    try:
        raw = redis_client.get(NOTES_LIST_CACHE_KEY)
    except redis.RedisError:
        return None
    if raw is None:
        _cache_incr(CACHE_MISSES_KEY)
        return None
    _cache_incr(CACHE_HITS_KEY)
    payload = json.loads(raw)
    return [NoteRead.model_validate(item) for item in payload]


def _store_notes_list(notes: list[NoteRead]) -> None:
    if redis_client is None:
        return
    try:
        redis_client.setex(
            NOTES_LIST_CACHE_KEY,
            CACHE_TTL_SECONDS,
            json.dumps([note.model_dump(mode="json") for note in notes]),
        )
    except redis.RedisError:
        return


class Login(BaseModel):
    username: str
    password: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing token",
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()
    try:
        payload = jwt.decode(
            credentials.credentials,
            JWT_SECRET,
            algorithms=[JWT_ALGORITHM],
        )
    except jwt.PyJWTError:
        raise _unauthorized() from None
    subject = payload.get("sub")
    if not isinstance(subject, str) or subject == "":
        raise _unauthorized()
    return subject


@app.post("/api/token", response_model=Token)
def issue_token(login: Login):
    username_ok = hmac.compare_digest(login.username, API_USERNAME)
    password_ok = hmac.compare_digest(login.password, API_PASSWORD)
    if not username_ok or not password_ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {"sub": login.username, "iat": now, "exp": now + JWT_TTL},
        JWT_SECRET,
        algorithm=JWT_ALGORITHM,
    )
    return Token(access_token=token)


@app.post("/api/notes", response_model=NoteRead, status_code=status.HTTP_201_CREATED)
def create_note(note: NoteCreate, user: str = Depends(require_user)):
    try:
        ensure_notes_table()
        with engine.begin() as connection:
            row = connection.execute(
                text(
                    """
                    INSERT INTO notes (message, author)
                    VALUES (:message, :author)
                    RETURNING id, message, author, created_at
                    """
                ),
                {"message": note.message, "author": user},
            ).one()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from None
    return _note_from_row(row)


@app.get("/api/notes", response_model=list[NoteRead])
def list_notes(_user: str = Depends(require_user)):
    cached = _cached_notes_list()
    if cached is not None:
        return cached
    try:
        ensure_notes_table()
        with engine.begin() as connection:
            rows = connection.execute(
                text(
                    "SELECT id, message, author, created_at FROM notes ORDER BY id"
                )
            ).all()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from None
    notes = [_note_from_row(row) for row in rows]
    _store_notes_list(notes)
    return notes


@app.get("/api/notes/{note_id}", response_model=NoteRead)
def get_note(note_id: int, _user: str = Depends(require_user)):
    try:
        ensure_notes_table()
        with engine.begin() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT id, message, author, created_at
                    FROM notes
                    WHERE id = :note_id
                    """
                ),
                {"note_id": note_id},
            ).first()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from None
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="note not found",
        )
    return _note_from_row(row)


@app.get("/api/authors/{username}", response_model=AuthorRead)
def get_author(username: str, _user: str = Depends(require_user)):
    try:
        ensure_notes_table()
        with engine.begin() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT COUNT(*) AS notes_count, MAX(id) AS latest_note_id
                    FROM notes
                    WHERE author = :username
                    """
                ),
                {"username": username},
            ).one()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from None
    return AuthorRead(
        username=username,
        notes_count=int(row.notes_count),
        latest_note_id=row.latest_note_id,
    )


@app.get("/api/cache-stats", response_model=CacheStats)
def cache_stats():
    hits = 0
    misses = 0
    if redis_client is not None:
        try:
            hits = int(redis_client.get(CACHE_HITS_KEY) or 0)
            misses = int(redis_client.get(CACHE_MISSES_KEY) or 0)
        except redis.RedisError:
            hits = 0
            misses = 0
    total = hits + misses
    ratio = (hits / total) if total else 0.0
    return CacheStats(
        enabled=redis_client is not None,
        ttl_seconds=CACHE_TTL_SECONDS,
        hits=hits,
        misses=misses,
        hit_ratio=round(ratio, 4),
    )


@app.get("/api/protected")
def protected(_user: str = Depends(require_user)):
    return {"message": "access granted", "user": _user}
