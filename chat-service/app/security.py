"""
Must stay in sync with identity-service's token issuance — same shared
secret, same algorithm. This is the "every service trusts the identity
service's JWT" half of SSO; identity-service never has to know chat
exists, and chat never handles a password.
"""
import os
from jose import jwt, JWTError

MIN_SECRET_LENGTH = 32


def _load_jwt_secret() -> str:
    # No default on purpose: a hardcoded fallback secret means anyone who has
    # read this repo can forge a valid admin token against a deployment that
    # forgot to set the variable. Fail loudly at startup instead.
    secret = os.environ.get("NEXUS_JWT_SECRET", "")
    if len(secret) < MIN_SECRET_LENGTH:
        raise RuntimeError(
            f"NEXUS_JWT_SECRET must be set to a random value of at least "
            f"{MIN_SECRET_LENGTH} characters (generate one with: openssl rand -hex 32)"
        )
    return secret


JWT_SECRET = _load_jwt_secret()
JWT_ALGORITHM = "HS256"


def decode_access_token(token: str) -> dict:
    return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])


class InvalidToken(Exception):
    pass


def require_claims(token: str) -> dict:
    try:
        return decode_access_token(token)
    except JWTError as exc:
        raise InvalidToken(str(exc))
