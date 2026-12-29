from typing import Any, Literal

from pydantic import BaseModel, Field


class ClientRegistration(BaseModel):
    """What a program says about itself (RFC 7591). Fields that Reknir does not use are ignored."""

    redirect_uris: list[str] = Field(..., min_length=1, max_length=10)
    client_name: Any = None
    # The default is the one in RFC 7591
    token_endpoint_auth_method: Any = "client_secret_basic"


class AuthorizeRequest(BaseModel):
    """The query a program sends the person here with. Checked in oauth_service, which explains what is wrong."""

    client_id: str = ""
    redirect_uri: str | None = None
    response_type: str = ""
    code_challenge: str = ""
    code_challenge_method: str = ""
    resource: str | None = None
    state: str | None = None


# Never "full": an AI proposes and a person approves
ConnectionLevel = Literal["read", "propose"]


class AuthorizeDecision(AuthorizeRequest):
    allow: bool
    access_level: ConnectionLevel = "read"
    company_ids: list[int] = []


class Connection(BaseModel):
    """What the program may do today, if the person has let it in before"""

    access_level: str
    company_ids: list[int]


class ConnectionRequest(BaseModel):
    """For the page where a person allows or refuses a program"""

    client_name: str
    host: str = Field(..., description="Where the answer is sent. The name can be made up, this cannot.")
    is_this_computer: bool
    current: Connection | None


class SignInSwitch(BaseModel):
    enabled: bool


class SignInSettings(SignInSwitch):
    """Whether AI programs may ask to be let in"""

    possible: bool = Field(..., description="False when APP_URL is not an address with https.")


class AuthorizeResult(BaseModel):
    redirect_to: str
