"""Database engine and session factory."""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.config import get_settings

# pool_pre_ping: test a pooled connection before using it, so a restarted Postgres
# doesn't hand us a dead connection.
engine = create_engine(get_settings().database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
