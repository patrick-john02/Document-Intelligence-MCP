from dataclasses import dataclass


@dataclass(frozen=True)
class AccessScope:
    subject: str
    clearance_levels: tuple[str, ...]
    target_doc_ids: tuple[int, ...] | None = None
    archive_version_id: int | None = None

    def restrict(self, requested: list[int] | None) -> list[int] | None:
        if self.target_doc_ids is None:
            return requested or None
        targets = list(self.target_doc_ids)
        # IDS scope_to_targets falls back to the signed targets for a disjoint filter.
        return [i for i in requested or [] if i in targets] or targets
