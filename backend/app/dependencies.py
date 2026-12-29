"""
Dependency functions for authentication and authorization
"""

from fastapi import Depends, HTTPException, Query, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import CompanyUser, User
from app.services import audit_service
from app.services.auth_service import API_KEY_PREFIX, decode_access_token, find_by_api_key, note_api_key_use
from app.services.oauth_service import ACCESS_TOKEN_PREFIX, find_by_access_token

# OAuth2 scheme for token extraction
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


READ_METHODS = {"GET", "HEAD", "OPTIONS"}

# What an AI may do with proposals: make them and take them back. A person approves, changes or rejects them.
PROPOSING = {
    ("POST", "/api/proposals/"),
    ("POST", "/api/proposals/{proposal_id}/withdraw"),
    ("POST", "/api/upload-links/"),
}


def _check_access_level(request: Request, service_account: User) -> None:
    """Stop an API key, or an AI program that has signed in, from what it may not do.

    Every endpoint that needs login goes through ``get_current_user``, so this holds
    for new endpoints too.
    """
    route = request.scope["route"].path
    # An invitation is a link that creates a user, who would not have the limits of the key
    if route.startswith("/api/invitations"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Bot-konton får inte läsa eller skapa inbjudningar."
        )
    proposing = (request.method, route) in PROPOSING
    if route.startswith("/api/proposals") and request.method not in READ_METHODS and not proposing:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Förslag godkänns, ändras och avslås av en person i Reknir, aldrig av ett bot-konto.",
        )
    if proposing and service_account.access_level in ("propose", "full"):
        return
    if service_account.access_level != "full" and request.method not in READ_METHODS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Anslutningen får inte ändra något i Reknir. Behörigheten ställs in under Användare.",
        )
    if (request.method, route) == ("DELETE", "/api/companies/{company_id}"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Bot-konton får inte radera företag.")


async def get_current_user(
    request: Request, token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)
) -> User:
    """
    Dependency to get the current authenticated user from a JWT token, an API key or the token of an AI program

    Args:
        request: The request, for the access level of service accounts
        token: What came in the Authorization header
        db: Database session

    Returns:
        Current User object

    Raises:
        HTTPException 401: If token is invalid or user not found
        HTTPException 403: If the access level of a service account does not allow the request
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if token.startswith(API_KEY_PREFIX):
        user = find_by_api_key(db, token)
    elif token.startswith(ACCESS_TOKEN_PREFIX):
        user = find_by_access_token(db, token)
    else:
        token_data = decode_access_token(token)
        user = db.query(User).filter(User.id == token_data.user_id).first() if token_data else None
    if user is None:
        raise credentials_exception

    if user.is_service_account:
        # No owner: restored from an archive that did not have that person
        if user.owner and not user.owner.may_have_programs:
            raise credentials_exception
        _check_access_level(request, user)
        note_api_key_use(db, user)

    audit_service.current_user_email.set(user.email)
    return user


async def get_current_active_user(current_user: User = Depends(get_current_user)) -> User:
    """
    Dependency to ensure the current user is active

    Args:
        current_user: Current user from get_current_user

    Returns:
        Current active User object

    Raises:
        HTTPException 400: If user account is inactive
    """
    if not current_user.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Inactive user account")
    return current_user


async def require_admin(current_user: User = Depends(get_current_active_user)) -> User:
    """
    Dependency to require admin privileges

    Args:
        current_user: Current active user

    Returns:
        Current user if admin

    Raises:
        HTTPException 403: If user is not an admin
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin privileges required")
    return current_user


async def verify_company_access(
    company_id: int = Query(..., description="Company ID"),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> None:
    """
    Dependency to verify that the current user has access to a specific company

    Admins have access to all companies.
    Regular users must have explicit company access via CompanyUser.

    Args:
        company_id: ID of the company to check access for
        current_user: Current active user
        db: Database session

    Raises:
        HTTPException 403: If user doesn't have access to the company
    """
    # Admins can access all companies
    if current_user.is_admin:
        return

    # Check if user has explicit access to this company
    access = (
        db.query(CompanyUser)
        .filter(CompanyUser.user_id == current_user.id, CompanyUser.company_id == company_id)
        .first()
    )

    if not access:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=f"You don't have access to company {company_id}"
        )


def get_user_company_ids(user: User, db: Session) -> list[int]:
    """
    Get list of company IDs that a user has access to

    Admins get all company IDs.
    Regular users get only their assigned companies.

    Args:
        user: User object
        db: Database session

    Returns:
        List of company IDs
    """
    if user.is_admin:
        # Admin has access to all companies
        from app.models.company import Company

        companies = db.query(Company).all()
        return [c.id for c in companies]
    else:
        # Regular user - get assigned companies
        company_users = db.query(CompanyUser).filter(CompanyUser.user_id == user.id).all()
        return [cu.company_id for cu in company_users]
