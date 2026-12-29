"""Verify IDS-issued request tokens before any protected operation."""

from pathlib import Path
from typing import Annotated, Literal

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from pydantic import BaseModel, ConfigDict, Field

from document_intelligence_mcp.domain.access import AccessScope

# Renamed when ownership became mandatory (ADR-0005). A server that predates the ownership check
# rejects this scope, so a newer IDS can never have its narrower grants silently ignored.
READ_SCOPE = "documents:read:v2"
MAX_ID = 2147483647


class Claims(BaseModel):
    model_config = ConfigDict(strict=True)
    sub: str = Field(pattern=r"^[1-9][0-9]{0,9}$")
    scope: str
    iat: int
    exp: int
    clearance_levels: list[str] = Field(min_length=1)
    # Required even when empty. An empty list means the caller reads only their own documents.
    document_grants: list[Literal["read_all", "read_public"]]
    target_doc_ids: list[Annotated[int, Field(gt=0, le=2147483647)]] | None = None
    archive_version_id: int | None = Field(default=None, gt=0, le=2147483647)


class TokenVerifier:
    def __init__(self, path: str, issuer: str):
        key = load_pem_public_key(Path(path).read_bytes())
        if not isinstance(key, RSAPublicKey) or not issuer:
            raise ValueError("IDS requires an RSA public key and issuer")
        self.key = key
        self.issuer = issuer

    def verify(self, header: str, *, archive_pages: bool = False, duplicates: bool = False) -> AccessScope:
        if archive_pages and duplicates:
            raise ValueError("Conflicting operation scopes")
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
        if not 0 < c.exp - c.iat <= 600:
            raise ValueError("Invalid lifetime")
        if int(c.sub) > MAX_ID:
            raise ValueError("Invalid subject")
        scopes = set(c.scope.split())
        if duplicates:
            # One source version, compared against the whole archive the clearance allows.
            if c.scope != "archive:duplicates" or c.archive_version_id is None or "target_doc_ids" in payload:
                raise ValueError("Invalid duplicate detection scope")
        elif archive_pages:
            if (
                c.scope != "archive:pages"
                or c.archive_version_id is None
                or not c.target_doc_ids
                or len(c.target_doc_ids) != 1
            ):
                raise ValueError("Expected a single archive target and version")
        elif (
            "archive_version_id" in payload
            or scopes & {"archive:pages", "archive:duplicates"}
            or READ_SCOPE not in scopes
        ):
            raise ValueError("Invalid document scope")
        if "target_doc_ids" in payload and c.target_doc_ids is None:
            raise ValueError("Invalid targets")
        if not set(c.clearance_levels) <= {"public", "internal", "confidential", "secret", "top_secret"}:
            raise ValueError("Invalid clearance")
        return AccessScope(
            user_id=int(c.sub),
            clearance_levels=tuple(c.clearance_levels),
            read_all="read_all" in c.document_grants,
            read_public="read_public" in c.document_grants,
            target_doc_ids=None if c.target_doc_ids is None else tuple(c.target_doc_ids),
            archive_version_id=c.archive_version_id,
        )
