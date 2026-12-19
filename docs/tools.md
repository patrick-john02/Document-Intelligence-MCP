# Tool catalogue

This is the public, agent-facing contract. The authoritative machine-readable version is `tests/contract/snapshots/tools.json`, and the two must change together.

| Tool | Domain | Annotations | Scope | Summary |
|---|---|---|---|---|
| `get_server_info` | `system` | read-only, idempotent, closed-world | none | Returns the server's name, version and enabled capability domains |

## `get_server_info`

- **Input:** none.
- **Output (`structured_content`):** `{ "name": str, "version": str, "enabled_domains": [str] }`.
- **Notes:** this tool deliberately returns no hostnames, paths, environment names or runtime versions.

## Planned (see the architecture plan)

| Tool | Domain | Phase |
|---|---|---|
| `search_documents` | `retrieval` | 1 |
| `get_document` | `documents` | 1 |
| `classify_document` | `classification` | 3 |
| `extract_metadata` | `metadata` | 3 |
| `extract_document_text` | `extraction` | 4 |
| `list_topics`, `get_topic`, `find_related_documents` | `topics` | 5 |
