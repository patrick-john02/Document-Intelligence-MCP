# Handoff: migrate duplicate checks to MCP (`find_duplicates`, wave 2)

> **Do not apply patch 2 as is.** It checks clearance but not ownership. Update it for [ADR-0005](adr/0005-document-ownership.md) first.

**For:** the engineer who carries out the migration. **Status:** the code is ready as two patches. Nothing has been
applied to `main`. Both patches were applied in order to a fresh clone of `main` at `141888e`. There, every CI step
passed: `ruff check`, `ruff format --check`, `mypy`, `lint-imports` and `pytest` (132 passed, 3 DB tests skipped).

| File | What it is |
| --- | --- |
| [find-duplicates-1-repair.patch](find-duplicates-1-repair.patch) | **Ship first, on its own.** Repairs `main`, which is broken today. |
| [find-duplicates-2-feature.patch](find-duplicates-2-feature.patch) | The `find_duplicates` tool, its wiring, tests, snapshot and docs. Depends on patch 1. |
| This document | Why, design, how to apply, the IDS-side code, rollout and open decisions. |

Read [ADR-0004](adr/0004-ids-tool-migration.md) and [archive-pages.md](archive-pages.md) first. This migration
follows the same path as `read_pages`: one archiving operation gets a remote backend, behind a flag that defaults
to `local`.

---

## 1. Why this tool

- ADR-0004 lists `find_duplicates` as the only wave 2 tool. Its "reconsider when" condition is met, because IDS
  `rag/pipeline.py` now indexes before archive review.
- `archive-pages.md` ("What comes next") names duplicate checks as the next step.
- Groundwork is already on `main`: `domain/dedup.py`, `domain/duplicates.py`, `schemas/duplicates.py`, SQL in
  `infrastructure/postgres/archive.py`, `DUPLICATE_VIEWS` and an `archive:duplicates` scope. It is unfinished,
  and it broke `main` (section 2).

## 2. Patch 1: repair `main` (urgent)

Commit `141888e` added half-finished duplicate code. On `main` today, **20 tests fail, mypy reports 5 errors and
`ruff format --check` fails**. In production, **every authenticated tool returns "Access denied."**

| Where | Bug | Fix in patch 1 |
| --- | --- | --- |
| `infrastructure/auth.py` `verify()` | The new `duplicates` parameter has no default. `mcp_api/tools/archive.py` doesn't pass it, so every call raises a `TypeError`, which is caught and returned as "Access denied." | `duplicates: bool = False` |
| same | The old scope check still runs before the new one, so `archive:duplicates` tokens can never pass. | One `duplicates` / `archive_pages` / `documents:read` chain |
| same | **The 10-minute token lifetime check (ADR-0004 rule 2) was deleted.** Tokens of any lifetime were accepted. | Restored: `0 < exp - iat <= 600` |
| `infrastructure/postgres/contract.py` | `list(allowed)` is undefined (`NameError` at startup). `required` is assigned twice, and the second assignment drops `DUPLICATE_VIEWS`. | `allowed` is every known view. `required` follows the enabled flags. |
| `domain/ports.py` | The `Archive` protocol declares `duplicate_report` and `semantic_candidates`, but `PostgresArchive` has neither, so mypy fails. | Duplicate reads move into a separate `DuplicateArchive` protocol |
| `domain/dedup.py` and 5 other files | ruff `UP035`/`UP006`/`I001` errors and formatting drift (CI runs both checks) | `ruff check --fix` and `ruff format` |

The core of the fixed `verify()`:

```python
def verify(self, header: str, *, archive_pages: bool = False, duplicates: bool = False) -> AccessScope:
    if archive_pages and duplicates:
        raise ValueError("Conflicting operation scopes")
    ...  # bearer parsing and jwt.decode unchanged
    c = Claims.model_validate(payload)
    if not 0 < c.exp - c.iat <= 600:
        raise ValueError("Invalid lifetime")
    scopes = set(c.scope.split())
    if duplicates:
        # One source version, compared against the whole archive the clearance allows.
        if c.scope != "archive:duplicates" or c.archive_version_id is None or "target_doc_ids" in payload:
            raise ValueError("Invalid duplicate detection scope")
    elif archive_pages:
        ...  # unchanged single-target check
    elif (
        "archive_version_id" in payload
        or scopes & {"archive:pages", "archive:duplicates"}
        or "documents:read" not in scopes
    ):
        raise ValueError("Invalid document scope")
```

Patch 1 exposes no new tool. It is safe to deploy by itself, and it must reach every MCP instance **before**
IDS grants the new views (section 6).

## 3. Patch 2: design

**Contract.** The tool is `find_duplicates` in the new `duplicates` domain. It is read-only and takes **no
arguments**. The token carries `scope="archive:duplicates"`, `archive_version_id` (the version under review),
the uploader as `sub`, the runner's `clearance_levels`, and **no** `target_doc_ids`. The LLM cannot choose or
widen the source version.

**Flow** (`services/duplicates.py`):

1. `duplicate_input(scope)`: loads the source version under the clearance predicate. A missing source and an
   unauthorized source return the same error. A row for any other version raises an error.
2. **Exact:** if the source has a checksum, `exact_duplicates` reads `v1_exact_duplicate_pairs`. Otherwise
   `exact` is skipped.
3. **Semantic:** embeds the first 1,500 characters with the IDS model and calls `semantic_candidates`. That query
   finds the nearest chunks with pgvector `<=>`, groups them per version, takes 20 candidates and excludes the
   source document. Candidates with cosine similarity ≥ 0.90 are matches. If embedding or the query fails,
   `semantic` is skipped and the exact results are kept.
4. **Near:** MinHash plus token scoring over the same 20 candidates. It runs in `asyncio.to_thread` because it is
   CPU-bound. It is skipped if the source exceeds 6,000 characters or 1,200 tokens, or if the semantic step failed.
   `near_coverage` is reported if any candidate was too long or the pool was full.
5. `merge_matches` keeps one match per document (exact, then near, then semantic) and drops the source document.
   Results are capped at 10, and `result_limit` is reported if the cap was hit.

**Output.** `structured_content` is `DuplicateReport` (`document_id`, `document_version_id`, `matches[]`,
`skipped_checks[]`), plus a short text summary. Infrastructure errors give "Duplicate service temporarily
unavailable." with no details.

**Candidate policy** (also recorded as a follow-up in ADR-0004 by the patch):

- Exact matching covers **every non-deleted version, indexed or not**, through the IDS view. This keeps IDS hash
  matching's candidates (see `archive-pages.md`, "What comes next").
- Near and semantic matching use indexed embeddings of current versions.
- The source document is always excluded. Shelf voting stays in IDS.

### Behavior changes in patch 2 (check them against IDS)

1. **Bug fix in the ported `dedup.py`.** `token_sort_ratio` and `token_set_ratio` ran `difflib.SequenceMatcher` on
   joined strings with the default `autojunk=True`. For text over 200 characters, that treats common letters as
   junk, so **near-identical documents scored 0.0**. The combined score then tops out at about 0.7, under the 0.85
   threshold, so near matching never fired. The ratios now compare word sequences with `autojunk=False`. A test
   covers this (`test_long_near_identical_text_scores_high`). If IDS runs the same code, IDS has the same bug
   today. Decide whether IDS gets the fix too, or parity results will differ.
2. **Early exit.** `compare_near_duplicate` returns early when the MinHash estimate is below 0.625. The score is
   0.4 × minhash + 0.3 × sort + 0.3 × levenshtein, so a pair below that cannot reach 0.85. Results don't change.
   Latency does: 20 unrelated pairs at maximum size now take 0.15 s, down from 5.6 s. Twenty genuine near-duplicates
   at maximum size still take about 5 s, because they need the full comparison.

### Files in patch 2

- **New:** `services/duplicates.py`, `mcp_api/tools/duplicates.py`, `tests/unit/test_duplicates.py`,
  `tests/integration/test_http_duplicates.py`.
- **SQL:** `infrastructure/postgres/archive.py` replaces `near_candidates`, which only compared the 20 newest
  documents, with `semantic_candidates`. It also adds title and file name to `duplicate_input` and excludes the
  same document in `exact_duplicates`.
- **Wiring:** `config.py` (`"duplicates"` in `DATABASE_DOMAINS`, new `EMBEDDING_DOMAINS`, and duplicates requires
  `DIMCP_EMBEDDING_MODEL`), `container.py`, `lifespan.py` (one shared `Inference`), `pool.py` (passes the
  duplicates flag to `verify_contract`) and `registry.py`.
- **Tools:** `mcp_api/tools/archive.py` moves argument and token checks into a reusable `authorize()`.
  `invoke()` behaves as before.
- **Contract:** `tests/contract/test_tools_contract.py` and a regenerated `snapshots/tools.json` (one new tool,
  existing tools unchanged). `tests/unit/test_database.py` adds view and config checks.
- **Docs:** `docs/tools.md` and the ADR-0004 follow-up.

## 4. Apply and verify (MCP repo)

Use your own branch and commit identity. The patches use a placeholder author, so apply them with `git apply`
rather than `git am`.

```powershell
git switch -c fix/repair-main
git apply --check docs/find-duplicates-1-repair.patch
git apply docs/find-duplicates-1-repair.patch
uv sync
uv run ruff check; uv run ruff format --check; uv run mypy; uv run lint-imports; uv run pytest
# Expect 108 passed, 3 skipped. Commit, open a PR, merge and deploy this first.

git switch -c feat/find-duplicates
git apply docs/find-duplicates-2-feature.patch
uv run ruff check; uv run ruff format --check; uv run mypy; uv run lint-imports; uv run pytest
# Expect 132 passed, 3 skipped. Review the snapshot diff in tests/contract/snapshots/tools.json.
```

The 3 skipped tests need a disposable IDS database (`TEST_MCP_DATABASE_URL`). The new SQL has **not** been run
against a real database yet. Section 6 covers that.

## 5. IDS side (code to adapt in the IDS repo)

The IDS repo was not available, so this part is a template rather than a tested patch. It assumes
[ids-archive-pages.patch](ids-archive-pages.patch) is already applied, because it reuses `_signed_client`.
Placeholders look like `<...>`. Fill them in from the `v1_document_versions` definition and the base tables.

### 5.1 Alembic revision `alembic/versions/<rev>_duplicate_views.py`

Column names and **catalog types must match `DUPLICATE_VIEWS` exactly**, because MCP checks them at startup
(`int4`, `varchar`, `text`, `bool`). Use the same non-deleted predicate as IDS hash matching, **not** the indexed
filter. Never expose the checksum itself.

```python
"""Expose duplicate-check inputs and exact checksum pairs to the MCP reader."""

from alembic import op

revision = "<new>"
down_revision = "c42b19a81d32"  # archive pages revision
branch_labels = None
depends_on = None

_BASE = """
    SELECT dv.document_id::int4 AS document_id, dv.id::int4 AS document_version_id,
           <title expr>::varchar AS title, <file_name expr>::varchar AS file_name,
           lower(<clearance expr>)::text AS clearance_level, <is_current expr>::bool AS is_current,
           dv.<checksum column> AS checksum, coalesce(e.full_text, '')::text AS full_text
    FROM public.document_version dv
    JOIN public.documents d ON d.id = dv.document_id
    LEFT JOIN public.document_extractions e ON e.document_version_id = dv.id
    WHERE <non-deleted predicate used by IDS hash matching>
"""


def upgrade() -> None:
    op.execute(f"""
        CREATE VIEW mcp_contract.v1_duplicate_inputs AS
        SELECT document_id, document_version_id, title, file_name, clearance_level, is_current,
               (checksum IS NOT NULL)::bool AS has_checksum, full_text
        FROM ({_BASE}) b
    """)
    op.execute(f"""
        CREATE VIEW mcp_contract.v1_exact_duplicate_pairs AS
        SELECT s.document_version_id AS source_version_id, s.document_id AS source_document_id,
               s.clearance_level AS source_clearance,
               c.document_version_id AS candidate_version_id, c.document_id AS candidate_document_id,
               c.file_name, c.title, c.clearance_level AS candidate_clearance
        FROM ({_BASE}) s JOIN ({_BASE}) c
          ON c.checksum = s.checksum AND c.document_id <> s.document_id
        WHERE s.checksum IS NOT NULL
    """)
    for view in ("v1_duplicate_inputs", "v1_exact_duplicate_pairs"):
        op.execute(f"REVOKE ALL ON mcp_contract.{view} FROM PUBLIC")


def downgrade() -> None:
    op.execute("DROP VIEW mcp_contract.v1_exact_duplicate_pairs")
    op.execute("DROP VIEW mcp_contract.v1_duplicate_inputs")
```

### 5.2 Grants, README and contract test

- `deployment/database/grant_mcp_access.sql`: add both views to the `GRANT SELECT ON` list **and** to the
  allowed `c.relname IN (...)` list in the privilege audit, the same edit as for `v1_archive_pages`.
- `deployment/database/README.md`: change "six views" to eight and add one row per view.
- `test/test_mcp_contract.py`:
  - Pin both schemas.
  - Assert the reader cannot `SELECT` the checksum column or base tables.
  - Insert synthetic rows covering an indexed and a non-indexed version with the same checksum, a deleted
    version (excluded), the same document twice (excluded) and a denied clearance.

### 5.3 `tools/mcp_client.py`

Generalise the existing signer and add the remote call:

```python
def _signed_client(user, levels, targets, *, archive_version_id=None, scope="archive:pages") -> Client:
    ...  # unchanged up to the claims dict
    if targets is not None:
        claims["target_doc_ids"] = list(targets)
    if archive_version_id is not None:
        if scope == "archive:pages" and (not targets or len(targets) != 1):
            raise ValueError("Archive reads require exactly one document")
        if scope == "archive:duplicates" and targets is not None:
            raise ValueError("Duplicate checks take no document targets")
        claims.update(scope=scope, archive_version_id=archive_version_id)
    ...


async def archive_duplicates(document_id: int, version_id: int, uploader_id: int) -> dict:
    levels = current_allowed_clearance.get()
    if not uploader_id or not levels:
        raise ValueError("Missing duplicate check identity")
    client = _signed_client(
        str(uploader_id), levels, None, archive_version_id=version_id, scope="archive:duplicates"
    )
    async with asyncio.timeout(60), client:
        response = await client.call_tool("find_duplicates", {})
    if response.is_error or not response.structured_content:
        raise RuntimeError("Duplicate check failed")
    data = response.structured_content
    if data["document_id"] != document_id or data["document_version_id"] != version_id:
        raise ValueError("Out-of-scope duplicate report")
    if len(data["matches"]) > 10 or any(m["document_id"] == document_id for m in data["matches"]):
        raise ValueError("Invalid duplicate matches")
    return data
```

### 5.4 Flag and wrapper

- `core/configurations.py`: add `DUPLICATES_SOURCE: Literal["local", "mcp"] = "local"` next to `ALON_PAGES_SOURCE`.
- `tools/archiving/archive_tools.py`, in `check_duplicates`: keep the decorator, name and arguments. Add a
  remote branch at the top and leave the local code below it, the same shape as the `read_pages` change:

```python
if app_settings.DUPLICATES_SOURCE == "mcp":
    from tools.mcp_client import archive_duplicates

    version_id = _version_id()
    async with SessionLocal() as session:
        document_id, uploader_id = (
            await session.execute(
                select(DocumentVersion.document_id, DocumentVersion.uploaded_by_id).where(
                    DocumentVersion.id == version_id
                )
            )
        ).one()
    report = await archive_duplicates(document_id, version_id, uploader_id)
    return _format_duplicate_report(report)  # render in the local tool's existing output format
```

- If MCP fails, raise the error. **Never fall back to the local check automatically**, the same rule as
  `read_pages`.
- If `skipped_checks` is not empty, `_format_duplicate_report` must say so. Never present an incomplete check as
  "no duplicates".
- Add `test/test_archive_duplicates_client.py`, modelled on `test_archive_pages_client.py`. Cover the claims
  (scope, version, no targets), rejected out-of-scope reports, backend selection, and the rule that a remote
  failure never calls the local code.

## 6. Rollout and rollback

1. Deploy **patch 1** to every MCP instance. Its reader check already allows the new views, and older binaries
   reject extra readable views.
2. Deploy patch 2 with `duplicates` **disabled**.
3. Apply the IDS revision and grants on a **disposable** database first. Run `test/test_mcp_contract.py`, then the
   three skipped MCP DB tests with `TEST_MCP_DATABASE_URL` set.
4. In a development shell, set `DIMCP_ENABLED_DOMAINS=system,duplicates` plus `DIMCP_EMBEDDING_MODEL`, the
   public key and the issuer. Check that `/readyz` responds and that `tools/list` shows `find_duplicates`.
5. Set `DUPLICATES_SOURCE=mcp` on a development worker and restart it. Compare local and MCP results on synthetic
   pairs: exact (indexed and non-indexed), near (one word changed), semantic (a paraphrase), unrelated, denied
   clearance, and a source over 6,000 characters. Record p50 and p95 latency.
6. **Rollback:** set `DUPLICATES_SOURCE=local` and restart the workers, then remove `duplicates` from the MCP
   domain list. No data changes are involved.

## 7. Open decisions for the project owner

1. **Scope of the first release.** The recommendation is the archiving `check_duplicates` only. The chat
   `detect_duplicates` would need a rule for @-targets, because this token deliberately has none. That tool stays
   local for now.
2. **Output text parity.** The MCP text is a plain summary. If agent prompts depend on IDS's current wording,
   format it on the IDS side from `structured_content` (section 5.4).
3. **The `autojunk` fix.** Apply it in IDS too, or accept different near-duplicate results during parity
   (section 3).
4. **Thresholds and limits** come from the groundwork: near 0.85, semantic 0.90, 20 candidates, 10 matches,
   6,000 characters / 1,200 tokens. Confirm they match IDS `tools/analysis/detect_duplicates.py`, and copy IDS's
   own dedup tests in if they exist (ADR-0004 rule 6).
5. **Near checks depend on embeddings.** When the embedder is down, near and semantic checks are both skipped and
   reported. Exact checks still run.
