from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from app.config import settings

# Create database engine
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,  # Verify connections before using
    echo=settings.debug,  # Log SQL queries in debug mode
    connect_args={"options": "-c lock_timeout=10s"},  # An error is better than waiting forever for somebody else
)

# Create session factory
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Base class for models
Base = declarative_base()


async def get_db():
    """Dependency for getting database session

    Async so that the session is closed at once, in the event loop. A plain generator is
    closed in a thread, and until then the request keeps its row locks. The next request
    that waits for one of them stops the event loop, and then nothing is ever closed.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        try:
            db.close()
        except Exception:
            # The connection may already be gone (a restore terminates every
            # session as part of its atomic swap); a failed close must not
            # turn an otherwise completed request into a 500 response.
            db.invalidate()
