# ADR-0005: Enforce document ownership in this server

- **Status:** Accepted
- **Date:** 2026-12-29
- **Extends:** ADR-0003 (identity as a signed JWT). **Amends:** ADR-0004 rule 2 (token claims)

## Context

IDS lets a user read a document when their clearance covers it **and** they own it or hold a grant. This server checked clearance and @-targets only, so IDS refused to call it for anyone without `documents:read_all`. Most users could not use the document tools at all.

## Decision

- Every user may call this server. It returns only what that user may read.
- The token must carry `document_grants`, a list holding `read_all`, `read_public`, both or neither. An empty list means "own documents only". A missing claim is rejected, never defaulted.
- `sub` is the numeric IDS user ID, matched against `owner_id` in the contract views.
- A document is readable when its clearance is in `clearance_levels` and one of these holds: `read_all`; the caller owns it; `read_public` and it is public. @-targets narrow this further.
- The rule lives in one place, `_readable` in `infrastructure/postgres/archive.py`. Queries that touch two documents apply it to both.
- Chat tools require the scope `documents:read:v2` instead of `documents:read`.

## Why the scope was renamed

An older server ignores claims it does not know. If a newer IDS sent it a token for a user with no grants, that server would return every document within their clearance. The new scope makes both mismatched pairs fail closed.

## Consequences

- IDS revision `c7d41e8a2f90` must be applied before this version starts. The startup check requires `owner_id`.
- Deploy in this order: IDS migration, this server, then IDS. Document tools are unavailable between the last two steps.
- IDS stays the authority on grants. A revoked grant applies from the next token, within five minutes.
- `archive:pages` and `archive:duplicates` tokens need `document_grants` too. `docs/ids-archive-pages.patch` and `docs/find-duplicates-2-feature.patch` predate this decision and must be updated before use.
