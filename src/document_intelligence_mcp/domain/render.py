"""IDS-compatible text and source rendering. Keep aligned until cutover."""

import re
from typing import Any

from document_intelligence_mcp.domain.ports import Row

UNVERIFIED_NOTE = (
    "⚠ UNVERIFIED SCAN: this text came from OCR of a scanned page and has NOT been checked by staff yet. "
    "Handwritten values (names, offices, dates, amounts) may be missing or wrong. "
    "Do not state them as fact; tell the user to check the original page."
)


SEARCH_UNAVAILABLE_MESSAGE = (
    "Search is temporarily unavailable (the search service failed). "
    "Do NOT tell the user the document does not exist. Tell them search is unavailable "
    "and to try again later."
)

MAX_SEARCH_OUTPUT_CHARS = 6000  # ~1,500 tokens max for search_documents
MAX_PARENT_CHARS = 3000  # ~750 tokens max for fetch_parent_context
MAX_FETCH_DOC_CHARS = 6000  # ~1,500 tokens max for fetch_document_content

FIND_CANDIDATES = 30
MAX_DOCS = 20
SNIPPET_CHARS = 300
LOOKUP_MAX_ROWS = 200


def _version_id(item: dict[str, Any]) -> int | None:
    val = item.get("document_version_id")
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _page(item: dict[str, Any]) -> int | None:
    val = item.get("page_number")
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _score(item: Row) -> float:
    try:
        return float(item.get("rerank_score", item.get("relevance_score", 0.0)) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _flatten(content: str | None) -> str:
    return " ".join((content or "").split())


def _snippet(content: str, span: tuple[int, int] | None = None) -> str:
    """Short excerpt; centred on `span` when given (content must already be flattened)."""
    if span is None:
        return content[:SNIPPET_CHARS] + ("…" if len(content) > SNIPPET_CHARS else "")
    start, end = span
    pad = max(40, (SNIPPET_CHARS - (end - start)) // 2)
    a, b = max(0, start - pad), min(len(content), end + pad)
    return ("…" if a > 0 else "") + content[a:b] + ("…" if b < len(content) else "")


def _doc_header(idx: int, info: dict[str, Any], fallback_file: str | None) -> str:
    title = info.get("title") or fallback_file or "Untitled"
    year = info["series_years"].year if info.get("series_years") else "n/a"
    status = "Current" if info.get("is_current", True) else "Historical"
    doc_type = info.get("doc_type") or "unknown"
    if info.get("classification_status") == "needs_review":
        doc_type += " (unconfirmed)"
    return (
        f"[{idx}] Document #{info.get('document_id')}: {title}\n"
        f"    File: {info.get('file_name') or fallback_file or 'n/a'} | Type: {doc_type} | "
        f"Year: {year} | v{info.get('version_number', 1)} ({status})"
    )


def _pages_text(pages: set[int]) -> str:
    return ", ".join(str(p) for p in sorted(pages)) if pages else "n/a"


def _warnings(rows: list[Row]) -> set[int]:
    return {
        row["document_version_id"] for row in rows if row["needs_text_review"] and not row["text_verified"]
    }


def search_text(query: str, results: list[Row], expand_parents: bool) -> tuple[str, list[Row], list[Row]]:
    unverified = _warnings(results)
    if not results:
        return f"No relevant documents found matching query: '{query}'.", [], []

    output: list[str] = []
    passages: list[Row] = []
    sources: list[Row] = []
    seen_parents: set[tuple[int | None, str]] = set()
    used_chars = 0

    for idx, item in enumerate(results, 1):
        vid = _version_id(item)
        pid = item.get("parent_chunk_id")
        page_info = f" | Page: {item.get('page_number')}" if item.get("page_number") else ""
        type_info = f" | Type: {item.get('chunk_type')}" if item.get("chunk_type") else ""
        section_info = f" | Section: {item.get('section_title')}" if item.get("section_title") else ""
        parent_info = f" | Parent ID: {pid}" if pid else ""

        is_cur = item.get("is_current", True)
        version_status = "Current" if is_cur else "Historical"
        v_num = item.get("version_number", 1)

        score_val = item.get("rerank_score", item.get("relevance_score", 0.0))
        score_type = "Rerank Score" if "rerank_score" in item else "RRF Score"
        warning = f"{UNVERIFIED_NOTE}\n" if vid in unverified else ""

        # Never print both child and enclosing parent; deduplicate shared parents
        parent_content = item.get("parent_content")
        parent_key = (vid, str(pid)) if pid else None
        excerpt = item["content"]
        label = "Content:"
        suffix = ""
        if expand_parents and parent_content:
            if parent_key and parent_key in seen_parents:
                suffix = f"[Parent {pid} already shown above]\n"
            else:
                if parent_key:
                    seen_parents.add(parent_key)
                excerpt = parent_content[:MAX_PARENT_CHARS]
                label = f"[Enclosing Parent Context: {item.get('parent_title', 'Untitled')}]"

        header = (
            f"[{idx}] File: {item.get('file_name', 'Unknown')}{page_info}{type_info}"
            f"{section_info}{parent_info} ({score_type}: {score_val:.4f})\n"
            f"Document ID: {item.get('document_id')} | Version ID: {vid}"
            f" | Doc Type: {item.get('doc_type', 'unknown')} | Version: v{v_num} ({version_status})"
            f" | Clearance: {item.get('clearance_level', 'public')}\n"
            f"{warning}{label}\n"
        )
        block = f"{header}{excerpt}\n{suffix}"

        remaining = MAX_SEARCH_OUTPUT_CHARS - used_chars
        if remaining <= 200:
            break
        if len(block) > remaining:
            block = block[:remaining] + "\n[...truncated to fit token budget]"

        output.append(block)
        passages.append({"title": item.get("title"), "content": excerpt[: max(0, remaining - len(header))]})
        used_chars += len(block)
        sources.append(
            {
                "document_id": item.get("document_id"),
                "document_version_id": item.get("document_version_id"),
                "file_name": item.get("file_name"),
                "page_number": item.get("page_number"),
                "chunk_id": item.get("chunk_id"),
                "score": float(item.get("rerank_score", item.get("relevance_score", 0.0)) or 0.0),
            }
        )

    return "\n---\n".join(output), sources, [s | p for s, p in zip(sources, passages, strict=True)]


def find_text(query: str, hits: list[Row], limit: int) -> tuple[str, list[Row], list[Row]]:
    info = {r["document_version_id"]: r for r in hits}
    unverified = _warnings(hits)
    if not hits:
        return f"No documents found for '{query}'.", [], []

    # Group chunks by version. Hits arrive best-first, so the first hit's position is the
    # document's rank (safer than comparing scores, which can mix rerank and RRF scales).
    groups: dict[int, dict[str, Any]] = {}
    for rank, item in enumerate(hits):
        vid = _version_id(item)
        if vid is None or item.get("document_id") is None:
            continue
        g = groups.get(vid)
        if g is None:
            g = groups[vid] = {
                "version_id": vid,
                "document_id": item.get("document_id"),
                "file_name": item.get("file_name"),
                "rank": rank,
                "best": item,
                "pages": set(),
                "hits": 0,
            }
        g["hits"] += 1
        if (p := _page(item)) is not None:
            g["pages"].add(p)

    ranked = sorted(groups.values(), key=lambda g: g["rank"])[:limit]
    lines, sources = [], []
    for idx, g in enumerate(ranked, 1):
        meta = info.get(g["version_id"], {"document_id": g["document_id"]})
        best = g["best"]
        best_page = _page(best)
        warning = f"    {UNVERIFIED_NOTE}\n" if g["version_id"] in unverified else ""
        lines.append(
            _doc_header(idx, meta, g["file_name"]) + "\n"
            f"    Matching excerpts: {g['hits']} | Pages: {_pages_text(g['pages'])}"
            f" | Score: {_score(best):.3f}\n"
            f"{warning}"
            f"    Best match{f' (p. {best_page})' if best_page else ''}"
            f": {_snippet(_flatten(best.get('content')))}"
        )
        sources.append(
            {
                "document_id": meta.get("document_id", g["document_id"]),
                "document_version_id": g["version_id"],
                "file_name": meta.get("file_name") or g["file_name"],
                "page_number": best_page,
                "chunk_id": best.get("chunk_id"),
                "score": _score(best),
            }
        )

    header = f"Found {len(ranked)} document(s) for '{query}':\n\n"
    return (
        header + "\n\n".join(lines),
        sources,
        [
            s
            | {
                "title": info[s["document_version_id"]]["title"],
                "content": _snippet(_flatten(group["best"]["content"])),
            }
            for s, group in zip(sources, ranked, strict=True)
        ],
    )


def reference_text(
    codes: list[str], py_pattern: str, rows: list[Row], limit: int
) -> tuple[str, list[Row], list[Row]]:
    info = {r["document_version_id"]: r for r in rows}
    unverified = _warnings(rows)
    title_hits = {r["version_id"] for r in rows if r["title_hit"]}
    chunk_rows = [r for r in rows if r["chunk_id"] is not None]
    py_re = re.compile(py_pattern, re.I)
    groups: dict[int, dict[str, Any]] = {
        vid: {
            "version_id": vid,
            "title_hit": True,
            "pages": set(),
            "hits": 0,
            "snippet": None,
            "snippet_page": None,
            "chunk_id": None,
        }
        for vid in title_hits
    }
    for row in chunk_rows:
        vid = row["version_id"]
        g = groups.setdefault(
            vid,
            {
                "version_id": vid,
                "title_hit": False,
                "pages": set(),
                "hits": 0,
                "snippet": None,
                "snippet_page": None,
                "chunk_id": None,
            },
        )
        g["hits"] += 1
        if row["page_number"] is not None:
            g["pages"].add(int(row["page_number"]))
        if g["snippet"] is None:
            flat = _flatten(row["content"])
            m = py_re.search(flat)
            g["snippet"] = _snippet(flat, m.span() if m else None)
            g["snippet_page"] = row["page_number"]
            g["chunk_id"] = row["chunk_id"]

    if not groups:
        return (
            (
                f"No document contains reference {', '.join(codes)}. OCR may have misread the digits "
                "on scanned pages; try search_documents or find_documents with the reference and topic."
            ),
            [],
            [],
        )

    # Title/file-name matches first, then the most text matches.
    ranked = sorted(groups.values(), key=lambda g: (not g["title_hit"], -g["hits"]))[:limit]
    lines, sources = [], []
    for idx, g in enumerate(ranked, 1):
        meta = info.get(g["version_id"], {})
        where = []
        if g["title_hit"]:
            where.append("title/file name")
        if g["hits"]:
            where.append(f"text, pages {_pages_text(g['pages'])}")
        parts = [_doc_header(idx, meta, None), f"    Found in: {'; '.join(where)}"]
        if g["version_id"] in unverified:
            parts.append(f"    {UNVERIFIED_NOTE}")
        if g["snippet"]:
            page_txt = f" (p. {g['snippet_page']})" if g["snippet_page"] is not None else ""
            parts.append(f"    Match{page_txt}: {g['snippet']}")
        lines.append("\n".join(parts))
        sources.append(
            {
                "document_id": meta.get("document_id"),
                "document_version_id": g["version_id"],
                "file_name": meta.get("file_name"),
                "page_number": g["snippet_page"],
                "chunk_id": g["chunk_id"],
                "score": 1.0,
            }
        )

    header = f"Reference {', '.join(codes)}: {len(ranked)} document(s).\n\n"
    return (
        header + "\n\n".join(lines),
        sources,
        [
            s | {"title": info[s["document_version_id"]]["title"], "content": group["snippet"] or ""}
            for s, group in zip(sources, ranked, strict=True)
        ],
    )
