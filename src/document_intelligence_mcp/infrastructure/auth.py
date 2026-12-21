"""Verify IDS-issued request tokens before any protected operation."""

from pathlib import Path
from typing import Annotated

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from pydantic import BaseModel, ConfigDict, Field

from document_intelligence_mcp.domain.access import AccessScope


class Claims(BaseModel):
    model_config = ConfigDict(strict=True)
    sub: str = Field(min_length=1)
    scope: str
    iat: int
    exp: int
    clearance_levels: list[str] = Field(min_length=1)
    target_doc_ids: list[Annotated[int, Field(gt=0, le=2147483647)]] | None = None


class TokenVerifier:
    def __init__(self, path: str, issuer: str):
        key = load_pem_public_key(Path(path).read_bytes())
        if not isinstance(key, RSAPublicKey) or not issuer:
            raise ValueError("IDS requires an RSA public key and issuer")
        self.key = key
        self.issuer = issuer

    def verify(self, header: str) -> AccessScope:
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise ValueError("Bearer token required")
        payload = jwt.decode(
            token,
            self.key,
            algorithms=["RS256"],
            audience="docintel-mcp",
            issuer=self.issuer,
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        )
        c = Claims.model_validate(payload)
        if not 0 < c.exp - c.iat <= 600 or "documents:read" not in c.scope.split():
            raise ValueError("Invalid lifetime or scope")
        if "target_doc_ids" in payload and c.target_doc_ids is None:
            raise ValueError("Invalid targets")
        if not set(c.clearance_levels) <= {"public", "internal", "confidential", "secret", "top_secret"}:
            raise ValueError("Invalid clearance")
        return AccessScope(
            c.sub, tuple(c.clearance_levels), None if c.target_doc_ids is None else tuple(c.target_doc_ids)
        )
