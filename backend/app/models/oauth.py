"""AI programs that sign in to Reknir (OAuth) instead of using a key.

Nothing here can be used to get in if the database is read: codes, secrets and tokens
are stored as SHA-256.
"""

from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.database import Base


class OAuthClient(Base):
    """A program that has introduced itself. Anyone can do that, so it says nothing about who may read the books."""

    __tablename__ = "oauth_clients"

    id = Column(String(64), primary_key=True)
    name = Column(String(100), nullable=False)  # what it calls itself
    redirect_uris = Column(Text, nullable=False)  # JSON
    secret_hash = Column(String(64), nullable=True)  # only for programs that ask for a secret
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    approved_at = Column(DateTime, nullable=True)  # never set: removed after a while


class OAuthGrant(Base):
    """A person allowed a program to connect. ``account_id`` is set when the program has collected its tokens."""

    __tablename__ = "oauth_grants"

    id = Column(Integer, primary_key=True)
    client_id = Column(String(64), ForeignKey("oauth_clients.id", ondelete="CASCADE"), nullable=False)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    account_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True)

    # What the person chose
    access_level = Column(String(20), nullable=False)
    company_ids = Column(Text, nullable=False)  # JSON

    # The one-time code that the program gets its tokens with
    code_hash = Column(String(64), nullable=False, unique=True)
    code_challenge = Column(String(128), nullable=False)
    code_expires_at = Column(DateTime, nullable=False)
    redirect_uri = Column(Text, nullable=False)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    client = relationship("OAuthClient")
    owner = relationship("User", foreign_keys=[owner_id])
    account = relationship("User", foreign_keys=[account_id])


class OAuthToken(Base):
    __tablename__ = "oauth_tokens"

    id = Column(Integer, primary_key=True)
    grant_id = Column(Integer, ForeignKey("oauth_grants.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(10), nullable=False)  # "access" or "refresh"
    token_hash = Column(String(64), nullable=False, unique=True)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)  # a refresh token that has been exchanged for a new one

    grant = relationship("OAuthGrant")
