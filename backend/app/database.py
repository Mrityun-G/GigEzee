import os

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

from app.config import DATABASE_URL


def _pool_setting(name: str, default: int) -> int:
    try:
        return max(int(os.getenv(name, str(default))), 0)
    except ValueError:
        return default


# Connections this process keeps open, how many more it may open in a burst,
# and how long a request waits for one before giving up. Supabase limits
# connections per project (fewer through the session pooler than the
# transaction pooler on port 6543), so raise these with the plan, not past it.
POOL_SIZE = _pool_setting("GIGEZEE_DB_POOL_SIZE", 5)
MAX_OVERFLOW = _pool_setting("GIGEZEE_DB_MAX_OVERFLOW", 10)

# A request that can't get a connection in this time fails (and the request
# guard's load shedding keeps the queue short), rather than hanging for the
# 30 s default while the caller has long given up
POOL_TIMEOUT = _pool_setting("GIGEZEE_DB_POOL_TIMEOUT", 10)


# Connections are checked before use: Supabase's pooler can drop an idle
# one silently, and reusing a dead connection hangs a request for about
# two minutes. The most recently used connection is reused first (it's
# the least likely to have been dropped), old ones are replaced, and a
# new connection gives up after 10 seconds instead of hanging.
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_use_lifo=True,
    pool_recycle=240,
    pool_size=POOL_SIZE,
    max_overflow=MAX_OVERFLOW,
    pool_timeout=POOL_TIMEOUT,
    connect_args={
        "connect_timeout": 10,
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 3,
    }
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()