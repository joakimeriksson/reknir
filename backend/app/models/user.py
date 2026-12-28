from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import relationship

from app.database import Base


class User(Base):
    """
    User model for authentication and authorization
    Swedish: Användare
    """

    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(200), nullable=False)

    # Access control
    is_admin = Column(Boolean, default=False, nullable=False)  # Super admin - access to all companies
    is_active = Column(Boolean, default=True, nullable=False)  # Account active/suspended

    # Service account fields
    is_service_account = Column(Boolean, default=False, nullable=False)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    api_key_hash = Column(String(255), nullable=True, unique=True)
    # What the API key may do: "read", "propose" or "full" (enforced in app.dependencies)
    access_level = Column(String(20), nullable=False, default="full", server_default="full")
    api_key_last_used_at = Column(DateTime, nullable=True)
    # Set for an AI program that signs in instead of using a key (see models.oauth): where it is, such as chatgpt.com
    oauth_host = Column(String(255), nullable=True)

    # Timestamps
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    company_access = relationship(
        "CompanyUser", back_populates="user", foreign_keys="CompanyUser.user_id", cascade="all, delete-orphan"
    )
    owner = relationship("User", remote_side=[id], foreign_keys=[owner_id])

    @property
    def company_ids(self) -> list[int]:
        return sorted(access.company_id for access in self.company_access)

    @property
    def may_have_programs(self) -> bool:
        """Whether the service accounts this person has made still work. Only an active administrator can make them."""
        return self.is_active and self.is_admin

    def __repr__(self):
        return f"<User {self.email} (admin={self.is_admin}, service_account={self.is_service_account})>"


class CompanyUser(Base):
    """
    Association model for many-to-many relationship between users and companies
    Tracks which users have access to which companies
    Swedish: Företagsanvändare
    """

    __tablename__ = "company_users"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)

    # Future: role can be expanded to "admin", "accountant", "viewer", etc.
    role = Column(String(50), default="accountant", nullable=False)

    # Audit
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)  # Which admin granted access

    # Relationships
    company = relationship("Company", back_populates="users")
    user = relationship("User", back_populates="company_access", foreign_keys=[user_id])
    creator = relationship("User", foreign_keys=[created_by])

    # Constraints
    __table_args__ = (UniqueConstraint("company_id", "user_id", name="uq_company_user"),)

    def __repr__(self):
        return f"<CompanyUser company_id={self.company_id} user_id={self.user_id} role={self.role}>"
