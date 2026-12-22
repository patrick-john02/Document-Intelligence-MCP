# Migrate Alon's targeted page reads

**First release.** Keep the first one or two pages in the local dossier. When Alon needs more evidence, its existing LangChain tool can ask MCP for stored pages of the same indexed version. The model supplies only page numbers. Both switches default to local behavior or disabled.

IDS `rag/pipeline.py` schedules `embed_index_task` before `archive_review_task`. The older assumption about pre-index review in [ADR-0004](adr/0004-ids-tool-migration.md) does not hold for that chain. The indexed contract still lacks original page boundaries. Reading chunks could repeat overlapping text or omit part of a page.

## 1. Read the change before applying it

Start in Document-Intelligence-MCP. The server edits are already in this checkout. Inspect the actual before/after code with PowerShell.

```powershell
git diff -- src/document_intelligence_mcp tests
Get-Content docs/ids-archive-pages.patch
```

**Why** — The [IDS patch](ids-archive-pages.patch) contains complete code for eight files. Each `@@ -old,count +new,count @@` gives the starting lines. Keep space-prefixed context, remove lines beginning with `-` and insert lines beginning with `+`. Apply the patch once or make the edits manually. Doing both duplicates changes.

### Server walkthrough

Paths below are relative to [the package](../src/document_intelligence_mcp/). Use the linked symbols to follow one request.

1. In [config.py](../src/document_intelligence_mcp/config.py#L26) add `"archive_pages"` to `DATABASE_DOMAINS`. In [registry.py](../src/document_intelligence_mcp/mcp_api/registry.py#L17) add `"archive_pages": documents.register_pages,` after the documents entry. In [lifespan.py](../src/document_intelligence_mcp/lifespan.py#L47) replace the documents-only condition with `if {"documents", "archive_pages"}.intersection(settings.enabled_domains):`.

   **Why** — Both domains share the Documents service. Registering the page tool separately lets an existing installation keep its five views.

2. In [tools/documents.py](../src/document_intelligence_mcp/mcp_api/tools/documents.py#L51) append `PageNumber` and `register_pages` after the existing registration function. In [tools/archive.py](../src/document_intelligence_mcp/mcp_api/tools/archive.py#L34) pass `archive_pages=operation == "read_pages"` to the verifier. The operation comes from server code.

   **Why** — An LLM can request `{"start_page": 2, "end_page": 5}`. It cannot choose the document or call a chat operation with the same credential.

3. After `target_doc_ids` add `archive_version_id` to [AccessScope](../src/document_intelligence_mcp/domain/access.py#L9) and [Claims](../src/document_intelligence_mcp/infrastructure/auth.py#L22). In `verify`, replace the single scope test with the separate checks at [line 46](../src/document_intelligence_mcp/infrastructure/auth.py#L46). Keep signature, audience, issuer, expiry and clearance verification.

   **Why** — A Python ContextVar stays in the IDS process. A signed claim carries the runner's selection across HTTP. The server requires exactly one target document and a positive version ID for `archive:pages`.

4. Add `pages` before `document` in [domain/ports.py](../src/document_intelligence_mcp/domain/ports.py#L9). Add [PostgresArchive.pages](../src/document_intelligence_mcp/infrastructure/postgres/archive.py#L54) before `parent`. The shared SQL predicate checks clearance and document ID. The additional predicate checks the exact version.

   **Why** — Even when a newer version exists, the database must return only the version under review. SQL limits rows and trims before taking a 6,001-character prefix. The extra character detects truncation.

5. Add `PAGE_VIEWS` after `DOCUMENT_VIEWS` in [contract.py](../src/document_intelligence_mcp/infrastructure/postgres/contract.py#L24). Update the allowed and required views in `verify_contract`. Pass the domain flag from [pool.py](../src/document_intelligence_mcp/infrastructure/postgres/pool.py#L37).

   **Why** — The upgraded reader recognizes the new view even before activation. Enabling the domain requires a readable view with compatible column types.

6. Append [Documents.read_pages](../src/document_intelligence_mcp/services/documents.py#L59) after `fetch_parent_context`. Reuse the [archive output schema](../src/document_intelligence_mcp/schemas/archive.py) for results and page citations. Include the domain in the [contract test](../tests/contract/test_tools_contract.py) and review the new [snapshot](../tests/contract/snapshots/tools.json).

   **Why** — The service caps each request at three consecutive pages and 6,000 extracted characters total. Headings and markers are additional. A missing or inaccessible version returns the same empty result. Infrastructure errors remain errors.

### IDS edit map

These are original IDS line numbers. Each link opens the exact replacement code. Leave the runner, graph, tool lists and dossier builder intact.

| Edit | What and why |
| --- | --- |
| [Create the Alembic revision](ids-archive-pages.patch#L1) under `alembic/versions/` after `b10df167c531` | Expand extraction JSON with ordinality, exposing only indexed, undeleted versions. Position 1 corresponds to Python index 0. |
| [Edit the grant script](ids-archive-pages.patch#L35) near lines 22 and 44 and [update its README](ids-archive-pages.patch#L56) | Add the new view to both the SELECT list and the privilege audit. Preserve denial of base-table access. |
| [Extend test/test_mcp_contract.py](ids-archive-pages.patch#L74) near lines 16, 93, 182 and 193 | Pin the schema, verify the role cannot read extractions directly and check page order plus deleted, processing and failed versions. |
| [Add the setting](ids-archive-pages.patch#L119) before `MCP_URL` in `core/configurations.py` | `ALON_PAGES_SOURCE: Literal["local", "mcp"] = "local"` keeps rollout independent of the chat flag. |
| [Change tools/mcp_client.py](ids-archive-pages.patch#L130) after line 46 and [insert archive_pages](ids-archive-pages.patch#L152) before `_request` | Extract signing into a shared helper. Use the uploader as subject, the runner's clearance, one document and one version. Check returned citations against this request. |
| [Edit tools/archiving/archive_tools.py](ids-archive-pages.patch#L192) at the imports and [replace the read_pages body](ids-archive-pages.patch#L200) near line 470 | Keep the decorator. Replace `end_page: int = 1` with `end_page: Optional[int] = None`. Delete the original unconditional load and return. Add the conditional remote read, then keep the local implementation at the bottom. |
| [Create test/test_archive_pages_client.py](ids-archive-pages.patch#L234) | Test claims, citations, backend selection and failure handling without contacting an LLM. |

**Deliberate behavior changes** — With either IDS backend, `read_pages(start_page=3)` now reads page 3. Previously it could return an empty string because the end defaulted to 1. Invalid ranges get an explanatory message in IDS. Direct MCP calls reject invalid ranges. Remote access requires indexing and uploader clearance. A failed remote call never triggers an automatic local read.

## 2. Apply the IDS changes in development

Run from the MCP repository root. Review any existing changes in IDS first.

```powershell
$ids = (Resolve-Path ..\Intelligent-Document-Search).Path
$patch = (Resolve-Path docs\ids-archive-pages.patch).Path
git -C $ids status --short
git -C $ids apply --check $patch
if ($LASTEXITCODE -ne 0) { throw "IDS checkout differs. Review the failing hunks." }
git -C $ids apply $patch
if ($LASTEXITCODE -ne 0) { throw "Patch failed. Inspect IDS before continuing." }
git -C $ids status --short
git -C $ids diff --check
```

**Why** — The check detects conflicting edits. Status also shows the new migration and test file, which a regular diff omits until staged.

## 3. Verify software behavior

Run in the respective development environments. Use synthetic configuration and no production credentials.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\python.exe -m mypy src
.\.venv\Scripts\lint-imports.exe --no-cache
Push-Location $ids
try {
    .\.venv\Scripts\python.exe -m pytest -q test/test_archive_pages_client.py test/test_mcp_client.py test/test_alon_hybrid.py
} finally { Pop-Location }
```

**Why** — The HTTP tests use signed synthetic requests. IDS checks that switching the backend preserves the two investigative tools. A skipped database test leaves SQL and grants unverified.

## 4. Verify the database contract before enabling traffic

Use an **empty disposable IDS database** with B1 installed, existing pgvector tables and a provisioned reader. Follow the patched IDS `deployment/database/README.md` for fresh installs. Verify Alembic and psql point to that same disposable database. The grant script resets reader privileges. Run these steps only in that environment with the appropriate owner and administrator roles.

```powershell
Push-Location $ids
try {
    .\.venv\Scripts\alembic.exe current
    psql -X -c "SELECT current_database(), current_user"
} finally { Pop-Location }
```

**Why** — Check the starting revision is `b10df167c531` and independently confirm the connection targets before executing database changes.

```powershell
Push-Location $ids
try {
    .\.venv\Scripts\alembic.exe upgrade c42b19a81d32
    if ($LASTEXITCODE -ne 0) { throw "Migration failed" }
    psql -X -v ON_ERROR_STOP=1 -f deployment/database/grant_mcp_access.sql
    if ($LASTEXITCODE -ne 0) { throw "Grant audit failed" }
    .\.venv\Scripts\python.exe -m pytest -q test/test_mcp_contract.py
} finally { Pop-Location }
```

**Why** — Set IDS `TEST_DATABASE_URL` and `TEST_MCP_DATABASE_URL` to the disposable SQLAlchemy asyncpg owner and reader URLs before testing. The suite inserts synthetic rows inside a rolled-back transaction. Require passing checks for indexed, non-indexed, deleted and denied data. MCP's own tests use a plain PostgreSQL reader URL.

## 5. Enable in order and rehearse rollback

1. Upgrade every MCP instance with the new domain **disabled** before granting access on a shared reader. Older binaries reject additional readable views. Apply the IDS revision and grants through the approved database process.

   **Why** — This prevents existing clients from failing startup during a rolling change.

2. In an isolated MCP development shell with the reader URL, public key and issuer configured per [README](../README.md), run the following. On an existing server append `archive_pages` to its existing domain list.

   ```powershell
   $env:DIMCP_ENABLED_DOMAINS = "system,archive_pages"
   .\.venv\Scripts\docintel-mcp.exe --transport http --port 8001
   ```

   **Why** — In another shell check `Invoke-RestMethod http://127.0.0.1:8001/readyz` and confirm `tools/list` includes `read_pages`. A missing verification key in development can leave a healthy server with no protected tools.

3. In the IDS development worker environment set `MCP_URL=http://127.0.0.1:8001/mcp` for same-host testing, the corresponding `MCP_PRIVATE_KEY_FILE`, matching `MCP_ISSUER` and `ALON_PAGES_SOURCE=mcp`. Restart the development worker that executes the archive review. Use HTTPS for a remote endpoint.

   **Why** — The Celery worker reads settings at startup. The private signing key remains in IDS. No graph or prompt change is needed.

4. Compare local and remote calls on the same authorized synthetic indexed version. Try pages 2–5, a blank page, a long page, and a page past the end. Check that 2–5 returns at most 2–4, each citation refers to the selected version, and a different target or clearance yields no text. Repeat with the endpoint down and confirm the local loader is never invoked.

   **Why** — A complete Alon run can skip the tool entirely. Record actual tool invocations, matching text and citations, failures and p50/p95 elapsed times. The remote path adds a metadata query and HTTP round trip. Keep it opt-in until parity, access checks and the agreed latency budget pass.

5. To roll back set `ALON_PAGES_SOURCE=local` and restart affected IDS workers. Remove `archive_pages` from MCP's domain list and restart MCP if needed. Before returning to an older MCP binary, coordinate removal of the additional reader grant with the database administrator.

   **Why** — Switching the client first avoids requests to a missing endpoint. No document reprocessing, data deletion or vector rebuild is required.

## What comes next

Keep the other five tools local for this release. Investigate shared duplicate checks next. IDS hash matching currently considers non-deleted versions regardless of index status. Moving it to the indexed view alone would silently lose candidates. Define the candidate policy, then test exact, near and semantic matches separately. For similarity, preserve same-document exclusion and keep shelf voting in IDS. Classification evidence should read stored human and model decisions. The overview and type list can stay local while the dossier already has them.
