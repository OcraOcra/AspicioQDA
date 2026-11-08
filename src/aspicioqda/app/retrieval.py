"""Retrieval of coded quotations by code, optionally including its subcodes (Stage 6b; MVP A9, the code part only).

``retrieve_by_code(session, code_id, include_subcodes)`` is a read-only application query: one read transaction of the
session's store (SQLite enforces read-only), plain immutable DTOs, typed errors. It writes nothing and repairs nothing.

**Which codings match.** The selected code's own codings; with ``include_subcodes`` also the codings of every
descendant code, at any depth. A category (a code that cannot be applied) can be selected: it has no direct codings,
but its descendants may. A quotation matches when at least one of its codings matches.

**One result per quotation.** Each distinct quotation is returned once. ``matched`` lists *every* matching coding of
that quotation (none is dropped), each marked ``direct`` (the coding applies the selected code) or ``subcode`` (it
applies a descendant), with its depth below the selected code and its ``path``: the code names from the selected code
down to the code applied, so equal names under different parents stay distinguishable. ``view`` is the same
``QuotationView`` ``coded_quotations`` returns, with **all** the quotation's codings, matching or not. A quotation coded
with both the selected code and a descendant appears once, with both matches.

**Counts** (``CodeRetrieval``): ``direct_quotations`` is the number of distinct quotations with a coding of the selected
code; ``subcode_only_quotations`` the number with at least one matching descendant coding and none of the selected code;
``total_quotations`` the number of distinct quotations returned (the sum of the two); ``matching_codings`` the number of
distinct matching coding relationships (a quotation with two matching codings counts twice here and once above);
``descendant_codes`` the number of descendant codes whose codings were included (0 without ``include_subcodes``).

**Order.** Quotations: documents in their listing order (creation time, id), then start, end and quotation id, exactly
as ``coded_quotations``. ``matched``: depth, code name (code points), code id, coding id. With ``include_subcodes``
false the quotations and their views equal those of ``coded_quotations`` for the same code.

**Stored facts.** Quotation ids, revision ids, text hashes, snapshots and code-point ranges are returned as stored
(older-revision quotations included); nothing is searched, re-anchored or re-verified here (the integrity checker and
the navigation checks do that). Compare the coded-quotation *export*: it has one row per coding, so it is not this list.

**Hierarchy integrity (fail closed).** With ``include_subcodes`` the whole stored code hierarchy is validated in the
same read transaction: a parent that does not exist, a cycle, or any code unreachable from the roots is an
``IntegrityError`` (``INVALID_STORED_RECORD``, ``reason=code_hierarchy``, at most 20 code ids). Nothing partial is
returned and nothing is modified. The traversal is iterative with explicit visited tracking. Without
``include_subcodes`` the hierarchy is not read, so a damaged one does not change the direct-only result.
``queries.code_hierarchy`` (the tree) is not used here: it silently leaves out unreachable codes (a separately tracked
limitation).
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from aspicioqda.app.queries import QuotationView, _coding_views, _view
from aspicioqda.app.session import ProjectSession, session_store
from aspicioqda.domain.errors import ErrorCode, IntegrityError, ValidationError
from aspicioqda.domain.ids import CodeId, CodingId, QuotationId
from aspicioqda.domain.records import Code, Coding
from aspicioqda.storage import repo

#: At most this many offending code ids are reported when the hierarchy is damaged.
MAX_REPORTED_CODES: Final = 20


class MatchKind(StrEnum):
    DIRECT = "direct"
    SUBCODE = "subcode"


@dataclass(frozen=True, slots=True)
class MatchedCoding:
    """One matching coding relationship of a returned quotation."""

    coding_id: CodingId
    code_id: CodeId
    code_name: str
    match: MatchKind
    #: Levels below the selected code (0 for the selected code itself).
    depth: int
    #: Code names from the selected code down to the code applied (a single name for a direct match).
    path: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RetrievedQuotation:
    """A distinct quotation with the codings that matched; ``view`` carries all of its codings."""

    view: QuotationView
    matched: tuple[MatchedCoding, ...]

    @property
    def has_direct(self) -> bool:
        return any(m.match is MatchKind.DIRECT for m in self.matched)


@dataclass(frozen=True, slots=True)
class CodeRetrieval:
    """The result of ``retrieve_by_code`` (see the module docstring for the exact definitions of the counts)."""

    code_id: CodeId
    code_name: str
    is_codable: bool
    include_subcodes: bool
    quotations: tuple[RetrievedQuotation, ...]
    direct_quotations: int
    subcode_only_quotations: int
    total_quotations: int
    matching_codings: int
    descendant_codes: int


def _damaged(ids: set[CodeId] | list[CodeId]) -> IntegrityError:
    return IntegrityError(
        ErrorCode.INVALID_STORED_RECORD,
        entity_ids=tuple(sorted(ids)[:MAX_REPORTED_CODES]),
        detail={"entity": "code", "reason": "code_hierarchy"},
    )


def _descendants(codes: list[Code], selected: Code) -> list[tuple[Code, int, tuple[str, ...]]]:
    """The descendants of ``selected`` in pre-order (siblings by name, then id) with their depth and name path, after
    validating the **whole** hierarchy. Iterative; nothing is repaired."""
    by_id = {code.id: code for code in codes}
    missing = [code.id for code in codes if code.parent_id is not None and code.parent_id not in by_id]
    if missing:
        raise _damaged(missing)
    children: dict[CodeId | None, list[Code]] = {}
    for code in sorted(codes, key=lambda c: (c.name, c.id)):
        children.setdefault(code.parent_id, []).append(code)
    reached: set[CodeId] = set()
    pending = list(reversed(children.get(None, [])))
    while pending:
        code = pending.pop()
        if code.id in reached:
            continue
        reached.add(code.id)
        pending.extend(reversed(children.get(code.id, [])))
    if len(reached) != len(by_id):  # a cycle: its codes (and everything below them) are not reachable from a root
        raise _damaged(set(by_id) - reached)
    found: list[tuple[Code, int, tuple[str, ...]]] = []
    seen: set[CodeId] = {selected.id}
    walk: list[tuple[Code, int, tuple[str, ...]]] = [
        (child, 1, (selected.name, child.name)) for child in reversed(children.get(selected.id, []))
    ]
    while walk:
        code, depth, path = walk.pop()
        if code.id in seen:  # cannot happen after the check above; stay safe rather than loop
            raise _damaged([code.id])
        seen.add(code.id)
        found.append((code, depth, path))
        walk.extend((child, depth + 1, (*path, child.name)) for child in reversed(children.get(code.id, [])))
    return found


def retrieve_by_code(session: ProjectSession, code_id: CodeId, include_subcodes: bool) -> CodeRetrieval:
    """The quotations coded with ``code_id`` (and, if asked, its descendants), each once. See the module docstring.

    ``ValidationError(REFERENCE_NOT_FOUND)`` for an unknown code; ``IntegrityError(INVALID_STORED_RECORD,
    reason=code_hierarchy)`` for a damaged hierarchy when ``include_subcodes`` is true."""
    store, _author = session_store(session)
    with store.read() as read:
        selected = repo.get_code(read, code_id)
        if selected is None:
            raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(code_id,), detail={"entity": "code"})
        matching: dict[CodeId, tuple[int, tuple[str, ...], str]] = {selected.id: (0, (selected.name,), selected.name)}
        if include_subcodes:
            for code, depth, path in _descendants(repo.list_codes(read), selected):
                matching[code.id] = (depth, path, code.name)
        matched_rows: list[Coding] = repo.list_codings_for_codes(read, list(matching))
        quotation_ids: list[QuotationId] = list(dict.fromkeys(c.quotation_id for c in matched_rows))
        quotations = repo.list_quotations_by_ids(read, quotation_ids) if quotation_ids else []
        codings = _coding_views(read, repo.list_codings_for_quotations(read, quotation_ids)) if quotation_ids else {}
    matched_by_quotation: dict[QuotationId, list[MatchedCoding]] = {}
    for row in matched_rows:
        depth, path, name = matching[row.code_id]
        kind = MatchKind.DIRECT if row.code_id == selected.id else MatchKind.SUBCODE
        matched_by_quotation.setdefault(row.quotation_id, []).append(
            MatchedCoding(row.id, row.code_id, name, kind, depth, path)
        )
    results = tuple(
        RetrievedQuotation(
            _view(quotation, codings.get(quotation.id, ())),
            tuple(
                sorted(matched_by_quotation[quotation.id], key=lambda m: (m.depth, m.code_name, m.code_id, m.coding_id))
            ),
        )
        for quotation in quotations
    )
    direct = sum(1 for r in results if r.has_direct)
    return CodeRetrieval(
        selected.id,
        selected.name,
        selected.is_codable,
        include_subcodes,
        results,
        direct,
        len(results) - direct,
        len(results),
        sum(len(r.matched) for r in results),
        len(matching) - 1,
    )
