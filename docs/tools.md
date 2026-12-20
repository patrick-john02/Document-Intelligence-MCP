# Tool catalogue

This is the public, agent-facing contract. The authoritative machine-readable version is `tests/contract/snapshots/tools.json`, and the two must change together.

| Tool | Domain | Annotations | Scope | Summary |
|---|---|---|---|---|
| `get_server_info` | `system` | read-only, idempotent, closed-world | none | Returns the server's name, version and enabled capability domains |

## `get_server_info`

- **Input:** none.
- **Output (`structured_content`):** `{ "name": str, "version": str, "enabled_domains": [str] }`.
- **Notes:** this tool deliberately returns no hostnames, paths, environment names or runtime versions.

## Planned

Wave 1 tools are migrated from IDS with the same names and argument schemas, so existing agent prompts keep working. See [ADR-0004](adr/0004-ids-tool-migration.md) for the full inventory, including the IDS tools that stay in IDS.

| Tool | Domain | Phase |
|---|---|---|
| `search_documents` | `retrieval` | 1 |
| `find_documents` | `retrieval` | 1 |
| `lookup_reference` | `retrieval` | 1 |
| `fetch_document_content` | `documents` | 1 |
| `fetch_parent_context` | `documents` | 1 |
| `find_duplicates` | `documents` | wave 2 |
| `classify_document` | `classification` | 3 |
| `extract_metadata` | `metadata` | 3 |
| `extract_document_text` | `extraction` | 4 |
| `list_topics`, `get_topic`, `find_related_documents` | `topics` | 5 |
