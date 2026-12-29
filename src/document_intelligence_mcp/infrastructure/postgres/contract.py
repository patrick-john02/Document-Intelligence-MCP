"""Check IDS v1 using catalog metadata and the model registration only."""

from __future__ import annotations

import asyncpg

from document_intelligence_mcp.config import EmbeddingModel

# Column order is irrelevant to named projections. Additional columns are compatible.
DOCUMENT_VIEWS = {
    "v1_document_versions": """
        document_id:int4 document_version_id:int4 title:varchar file_name:varchar
        department_order:varchar series_years:date version_number:int4 doc_type:varchar
        classification_status:varchar clearance_level:text is_current:bool is_deleted:bool
        status:varchar needs_text_review:bool text_verified:bool owner_id:int4""",
    "v1_chunks": """
        chunk_row_id:int4 document_id:int4 document_version_id:int4 chunk_id:text
        chunk_index:int4 content:text page_number:int4 token_count:int4 parent_chunk_id:varchar
        search_vector:tsvector section_title:text chunk_type:text metadata:jsonb""",
    "v1_parent_chunks": """
        parent_row_id:int4 document_id:int4 document_version_id:int4 parent_id:varchar
        section_title:varchar content:text page_number:int4 token_count:int4 metadata:jsonb""",
}
PAGE_VIEWS = {"v1_archive_pages": "document_version_id:int4 page_number:int4 page_count:int4 content:text"}
RETRIEVAL_VIEWS = {
    "v1_chunk_embeddings": """
        embedding_id:varchar collection_id:uuid document_id:int4 document_version_id:int4
        chunk_id:text chunk_index:int4 page_number:int4 parent_chunk_id:varchar
        section_title:text chunk_type:text content:text embedding:vector""",
    "v1_embedding_model": """
        collection_id:uuid collection_name:text provider:text model_id:text model_revision:text
        embedding_dimension:int4 normalization:text query_prefix:text document_prefix:text
        distance_metric:text verified_at:timestamptz""",
}

DUPLICATE_VIEWS = {
    "v1_duplicate_inputs": """
        document_id:int4
        document_version_id:int4
        title:varchar
        file_name:varchar
        clearance_level:text
        is_current:bool
        has_checksum:bool
        full_text:text
        owner_id:int4
    """,
    "v1_exact_duplicate_pairs": """
        source_version_id:int4
        source_document_id:int4
        source_clearance:text
        candidate_version_id:int4
        candidate_document_id:int4
        file_name:varchar
        title:varchar
        candidate_clearance:text
        source_owner_id:int4
        candidate_owner_id:int4
    """,
}

# Role defaults alone do not prevent access via PUBLIC, memberships or direct grants.
_CHECK_READER = """
    SELECT current_user = 'docintel_mcp_ro' AND session_user = current_user
       AND current_setting('transaction_read_only') = 'on'
       AND NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
       AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid)
       AND NOT has_database_privilege(current_database(), 'CREATE')
       AND NOT has_schema_privilege('public', 'CREATE')
       AND NOT has_schema_privilege('mcp_contract', 'CREATE')
       AND has_schema_privilege('mcp_contract', 'USAGE')
       AND NOT EXISTS (
           SELECT FROM pg_sequence s JOIN pg_class c ON c.oid = s.seqrelid
           JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname IN ('public', 'mcp_contract')
             AND has_sequence_privilege(s.seqrelid, 'SELECT,UPDATE,USAGE')
       )
       AND NOT EXISTS (
           SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname IN ('public', 'mcp_contract')
             AND c.relkind IN ('r','p','v','m','f')
             AND (has_table_privilege(c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                  OR has_any_column_privilege(c.oid, 'INSERT,UPDATE,REFERENCES')
                  OR (has_any_column_privilege(c.oid, 'SELECT')
                      AND NOT (n.nspname = 'mcp_contract' AND c.relkind = 'v'
                               AND c.relname = ANY($1::text[]))))
       )
    FROM pg_roles r WHERE r.rolname = current_user
"""
_COLUMNS = """
    SELECT c.relname, a.attname, t.typname
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    JOIN pg_attribute a ON a.attrelid = c.oid
    JOIN pg_type t ON t.oid = a.atttypid
    WHERE n.nspname = 'mcp_contract' AND c.relkind = 'v'
      AND c.relname = ANY($1::text[]) AND has_table_privilege(c.oid, 'SELECT')
      AND a.attnum > 0 AND NOT a.attisdropped
"""
_MODEL = """
    SELECT collection_name, provider, model_id, model_revision, embedding_dimension,
           normalization, query_prefix, document_prefix, distance_metric, verified_at
    FROM mcp_contract.v1_embedding_model LIMIT 2
"""


class ContractError(RuntimeError):
    """A startup failure whose message contains no database values."""


async def verify_contract(
    connection: asyncpg.Connection[asyncpg.Record],
    expected: EmbeddingModel | None,
    *,
    archive_pages: bool = False,
    duplicates: bool = False,
) -> None:
    # Every view this release knows is allowed, so an upgraded reader starts before a domain is enabled.
    allowed = DOCUMENT_VIEWS | RETRIEVAL_VIEWS | PAGE_VIEWS | DUPLICATE_VIEWS
    if not await connection.fetchval(_CHECK_READER, list(allowed)):
        raise ContractError("Expected the restricted IDS docintel_mcp_ro login with read-only access")

    required = (
        DOCUMENT_VIEWS
        | (RETRIEVAL_VIEWS if expected else {})
        | (PAGE_VIEWS if archive_pages else {})
        | (DUPLICATE_VIEWS if duplicates else {})
    )
    rows = await connection.fetch(_COLUMNS, list(required))
    actual = {(view, column, kind) for view, column, kind in rows}
    for view, declaration in required.items():
        for field in declaration.split():
            column, kind = field.split(":")
            if (view, column, kind) not in actual:
                raise ContractError(f"Missing, unreadable or incompatible IDS contract: {view}.{column}")

    if expected is None:
        return
    models = await connection.fetch(_MODEL)
    if len(models) != 1 or models[0]["verified_at"] is None:
        raise ContractError("Retrieval requires exactly one verified IDS embedding registration")
    for key, value in expected.model_dump().items():
        if models[0][key] != value:
            raise ContractError(f"IDS embedding registration mismatch: {key}")
