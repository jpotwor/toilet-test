import os
import hmac
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Annotated, Literal

import jwt
from pwdlib import PasswordHash
from pydantic import AfterValidator, BaseModel, EmailStr, StringConstraints

TOKEN_LIFETIME = 7 * 24 * 60 * 60
ISSUER = "toilet-test"
AUDIENCE = "toilet-test-api"
password_hash = PasswordHash.recommended()
Email = Annotated[EmailStr, AfterValidator(str.lower)]


class LoginInput(BaseModel):
    """Accept a normalized email address and the password supplied at sign-in."""
    email: Email
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class TokenResponse(BaseModel):
    """Return a signed bearer token and its lifetime in seconds."""
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = TOKEN_LIFETIME


def validate_new_password(password: str) -> None:
    """Check the password rules used when creating an account.

    Raises:
        ValueError: If the password is outside 10–128 characters or lacks an
            ASCII uppercase letter, an ASCII digit, or a non-alphanumeric,
            non-whitespace character.
    """
    if not (
        10 <= len(password) <= 128
        and any("A" <= char <= "Z" for char in password)
        and any("0" <= char <= "9" for char in password)
        and any(not char.isalnum() and not char.isspace() for char in password)
    ):
        raise ValueError(
            "Use 10–128 characters with an uppercase letter, a digit, and a special character."
        )


@cache
def dummy_password_hash() -> str:
    """Return a reusable hash so unknown accounts still go through password verification."""
    return password_hash.hash("Unused dummy password for login verification")


@cache
def signing_key() -> str:
    """Load and cache the signing secret from AUTH_SECRET_KEY.

    Raises:
        ValueError: If the configured secret is missing or shorter than 32 bytes.
    """
    key = os.environ.get("AUTH_SECRET_KEY", "")
    if len(key.encode()) < 32:
        raise ValueError("Set AUTH_SECRET_KEY to a randomly generated secret of at least 32 bytes")
    return key


def account_binding(hashed_password: str) -> str:
    """Derive a token binding that changes when an account is recreated."""
    return hmac.digest(signing_key().encode(), b"account:" + hashed_password.encode(), "sha256").hex()


def issue_token(user_id: int, hashed_password: str) -> TokenResponse:
    """Sign a seven-day access token bound to this account and credential."""
    now = datetime.now(UTC)
    token = jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": now + timedelta(seconds=TOKEN_LIFETIME),
         "iss": ISSUER, "aud": AUDIENCE, "account": account_binding(hashed_password)},
        signing_key(),
        algorithm="HS256",
    )
    return TokenResponse(access_token=token)


def token_identity(token: str) -> tuple[int, str]:
    """Verify the token and return its account ID and credential binding.

    Raises:
        jwt.InvalidTokenError: If the signature, claims, or account ID are invalid.
        ValueError: If the signing secret is missing or too short.
    """
    claims = jwt.decode(
        token,
        signing_key(),
        algorithms=["HS256"],
        issuer=ISSUER,
        audience=AUDIENCE,
        options={"require": ["sub", "iat", "exp", "iss", "aud", "account"]},
    )
    subject = claims["sub"]
    if not subject.isascii() or not subject.isdecimal() or len(subject) > 19:
        raise jwt.InvalidTokenError("Invalid user ID")
    user_id = int(subject)
    if not 0 < user_id <= 2**63 - 1:
        raise jwt.InvalidTokenError("Invalid user ID")
    binding = claims["account"]
    if not isinstance(binding, str) or not binding.isascii():
        raise jwt.InvalidTokenError("Invalid account binding")
    return user_id, binding
