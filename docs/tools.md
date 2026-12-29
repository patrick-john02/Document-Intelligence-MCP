# Tool catalogue

This is the public, agent-facing contract. The authoritative machine-readable version is `tests/contract/snapshots/tools.json`, and the two must change together.

| Tool | Domain | Annotations | Scope | Summary |
|---|---|---|---|---|
| `get_server_info` | `system` | read-only, idempotent, closed-world | none | Returns the server's name, version and enabled capability domains |

## `get_server_info`

- **Input:** none.
- **Output (`structured_content`):** `{ "name": str, "version": str, "enabled_domains": [str] }`.
- **Notes:** this tool deliberately returns no hostnames, paths, environment names or runtime versions.

## Authenticated archive tools

These read-only tools take their access scope from the signed IDS token on each call. Each returns IDS-compatible text plus structured `results` and `sources`. The caller reads only documents within their clearance that they own or hold a grant for ([ADR-0005](adr/0005-document-ownership.md)). A denied document looks missing. Infrastructure errors produce a tool error with no sources.

| Tool | Domain | Behavior |
|---|---|---|
| `search_documents` | retrieval | Fuses authorized vector and full-text hits. Parent expansion defaults to true. |
| `find_documents` | retrieval | Groups hits by version and ranks by first hit. |
| `lookup_reference` | retrieval | Matches reference codes in titles, filenames and chunks. |
| `fetch_document_content` | documents | Reads up to 6,000 characters from ordered stored chunks by ID, title or filename. |
| `fetch_parent_context` | documents | Checks the requested version and returns up to 3,000 characters. |

### Optional archive page reader

| Tool | Domain | Behavior |
| --- | --- | --- |
| `read_pages` | `archive_pages` | Reads the signed indexed version's stored extraction. Optional `start_page` defaults to 1. Optional `end_page` defaults to the start. Inclusive, up to three pages and 6,000 text characters plus headings and markers. |

Requires the dedicated `archive:pages` scope, exactly one `target_doc_ids` entry and a positive
`archive_version_id` in the IDS token. Neither ID is a tool argument. Chat and archive tokens
are mutually exclusive. See the [IDS patch, rollout order and example](archive-pages.md).

## Planned

See [ADR-0004](adr/0004-ids-tool-migration.md) for the remaining inventory.

| Tool | Domain | Phase |
|---|---|---|
| `find_duplicates` | `documents` | wave 2 |
| `classify_document` | `classification` | 3 |
| `extract_metadata` | `metadata` | 3 |
| `extract_document_text` | `extraction` | 4 |
| `list_topics`, `get_topic`, `find_related_documents` | `topics` | 5 |
