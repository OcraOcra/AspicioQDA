"""The one validation and traversal of the stored code hierarchy (Stage 6b.1).

The code tree (``queries.code_hierarchy``), retrieval with subcodes (``retrieval``) and the codebook export
(``exports.codebook_export``) all read the hierarchy through ``validated_children``, so they agree on what a damaged
hierarchy is and none of them can present a partial hierarchy as a complete one.

**Fail closed.** ``validated_children`` refuses the *whole* hierarchy with ``IntegrityError(INVALID_STORED_RECORD,
reason=code_hierarchy)`` if a parent does not exist or if any code cannot be reached from the roots (a cycle, or
anything hanging below one). The error carries at most ``MAX_REPORTED_CODES`` code ids. Nothing is repaired, skipped or
flattened, and nothing is written. The traversal is iterative with explicit visited tracking: a very deep hierarchy
cannot exhaust Python's recursion limit.

The application never creates such a hierarchy (``insert_code`` and ``check_code_change`` refuse a missing parent and a
cycle, and the database has a foreign key and a self-parent check), and the open-time integrity check looks for
missing parents but not for cycles (only the full check does), so a project damaged outside the application can still be
opened; that is why every reader validates.
"""

from collections.abc import Sequence
from typing import Final

from aspicioqda.domain.errors import ErrorCode, IntegrityError
from aspicioqda.domain.ids import CodeId
from aspicioqda.domain.records import Code

#: At most this many offending code ids are reported when the hierarchy is damaged.
MAX_REPORTED_CODES: Final = 20


def _damaged(ids: set[CodeId] | list[CodeId]) -> IntegrityError:
    return IntegrityError(
        ErrorCode.INVALID_STORED_RECORD,
        entity_ids=tuple(sorted(ids)[:MAX_REPORTED_CODES]),
        detail={"entity": "code", "reason": "code_hierarchy"},
    )


def validated_children(codes: Sequence[Code]) -> dict[CodeId | None, list[Code]]:
    """The children of every code (key ``None``: the roots), siblings ordered by exact code-point name then id, after
    checking that the **whole** hierarchy is sound; ``IntegrityError`` (see the module docstring) otherwise."""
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
    if len(reached) != len(by_id):  # a cycle: its codes (and everything below them) cannot be reached from a root
        raise _damaged(set(by_id) - reached)
    return children


def preorder(
    children: dict[CodeId | None, list[Code]], parent: CodeId | None = None, first_depth: int = 0
) -> list[tuple[Code, int]]:
    """The codes below ``parent`` (``None``: all) in pre-order, each with its depth (``first_depth`` for the direct
    children). ``children`` must come from ``validated_children``; iterative, with a visited set as a second guard."""
    found: list[tuple[Code, int]] = []
    seen: set[CodeId] = set()
    walk = [(child, first_depth) for child in reversed(children.get(parent, []))]
    while walk:
        code, depth = walk.pop()
        if code.id in seen:  # cannot happen for a validated hierarchy; refuse rather than loop or repeat a code
            raise _damaged([code.id])
        seen.add(code.id)
        found.append((code, depth))
        walk.extend((child, depth + 1) for child in reversed(children.get(code.id, [])))
    return found
