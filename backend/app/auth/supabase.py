from datetime import UTC, datetime

import jwt

from app.auth.identity import AuthenticationError, ExternalIdentity
from app.auth.jwks import JwksCache
from app.auth.settings import AuthSettings


def _metadata(value: object, limit: int) -> str | None:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        return None
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return value


class SupabaseIdentityVerifier:
    def __init__(self, settings: AuthSettings, cache: JwksCache) -> None:
        self.settings = settings
        self.cache = cache

    async def verify(self, bearer_token: str) -> ExternalIdentity:
        if (
            not bearer_token.isascii()
            or len(bearer_token) > 16384
            or len(bearer_token.split(".")) != 3
            or not all(bearer_token.split("."))
            or any(c.isspace() or ord(c) < 32 for c in bearer_token)
        ):
            raise AuthenticationError()
        try:
            header = jwt.get_unverified_header(bearer_token)
        except jwt.InvalidTokenError:
            raise AuthenticationError() from None
        kid, algorithm = header.get("kid"), header.get("alg")
        if (
            not isinstance(kid, str)
            or not kid.strip()
            or len(kid) > 128
            or not isinstance(algorithm, str)
            or algorithm not in self.settings.allowed_algorithms
            or any(name in header for name in ("jwk", "jku", "x5u", "b64", "crit"))
            or header.get("typ", "JWT") != "JWT"
        ):
            raise AuthenticationError()
        key = await self.cache.get_key(kid)
        if key.algorithm_name != algorithm:
            raise AuthenticationError()
        try:
            claims = jwt.decode(
                bearer_token,
                key,
                algorithms=[key.algorithm_name],
                issuer=self.settings.issuer,
                audience=self.settings.audience,
                leeway=self.settings.clock_skew_seconds,
                options={
                    "require": ["iss", "aud", "sub", "exp", "iat"],
                    "verify_jti": False,
                },
            )
        except jwt.InvalidTokenError:
            raise AuthenticationError() from None
        subject, audience = claims["sub"], claims["aud"]
        if (
            _metadata(subject, 255) is None
            or claims.get("role") != "authenticated"
            or claims.get("is_anonymous") is not False
        ):
            raise AuthenticationError()
        if isinstance(audience, list):
            if not audience or not all(isinstance(a, str) and a for a in audience):
                raise AuthenticationError()
        elif not isinstance(audience, str) or not audience:
            raise AuthenticationError()
        for name in ("exp", "iat", "nbf"):
            if name in claims:
                value = claims[name]
                if type(value) is not int or not 0 <= value <= 253402300799:
                    raise AuthenticationError()
        if claims["iat"] >= claims["exp"] or (
            "nbf" in claims and claims["nbf"] >= claims["exp"]
        ):
            raise AuthenticationError()
        aal = claims.get("aal", "aal1")
        amr = claims.get("amr", [])
        if aal not in ("aal1", "aal2") or not isinstance(amr, list) or len(amr) > 32:
            raise AuthenticationError()
        for method in amr:
            if (
                not isinstance(method, dict)
                or not isinstance(method.get("method"), str)
                or not 1 <= len(method["method"]) <= 64
                or type(method.get("timestamp")) is not int
                or not 0 <= method["timestamp"] <= claims["iat"]
            ):
                raise AuthenticationError()
        # Enrollment policy belongs to the local user; AMR only records past methods.
        # Refreshing a session mints a new iat, so only real sign-ins count as recent.
        authenticated = [
            method["timestamp"] for method in amr if method["method"] != "token_refresh"
        ]
        profile = claims.get("user_metadata")
        display_name = None
        if isinstance(profile, dict):
            display_name = _metadata(profile.get("full_name"), 255) or _metadata(
                profile.get("name"), 255
            )
        return ExternalIdentity(
            issuer=self.settings.issuer,
            subject=subject,
            expires_at=datetime.fromtimestamp(claims["exp"], tz=UTC),
            authenticated_at=(
                datetime.fromtimestamp(max(authenticated), tz=UTC)
                if authenticated
                else None
            ),
            assurance_level=aal,
            email=_metadata(claims.get("email"), 320),
            # user_metadata is editable by the user and cannot prove verification.
            email_verified=claims.get("email_verified") is True,
            display_name=display_name,
        )
