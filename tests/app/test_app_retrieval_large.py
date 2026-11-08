"""Stage 6b: retrieval by code on the large synthetic project (application layer). Group: ``large``.

The expectation comes from the generator's quotation plan and code tree (``tools/large_corpus.py``), which is
independent of the repository and of the retrieval's hierarchy traversal: for every one of the 26 codes, with and
without subcodes, the returned quotations, the direct / subcode-only / total / matching-coding counts, the matched code
ids and the stored ranges must equal what the plan says. Durations are measured by ``tools/retrieval_benchmark.py``
and are not asserted.
"""

from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from aspicioqda.app.queries import coded_quotations, list_documents
from aspicioqda.app.retrieval import MatchKind, retrieve_by_code
from aspicioqda.app.session import ProjectSession, SessionOpened

pytestmark = pytest.mark.large


@pytest.fixture
def session(project_copy: Path) -> Iterator[ProjectSession]:
    opened = ProjectSession.open(project_copy)
    assert isinstance(opened, SessionOpened), opened
    yield opened.session
    opened.session.close()


def closure(lc: ModuleType, name: str) -> set[str]:
    """The code and all its descendants by name, from the generator's code tree."""
    found: set[str] = set()
    for root, mids in lc.CODE_TREE:
        if name == root:
            found.add(root)
            for mid, leaves in mids:
                found.update({mid, *leaves})
        for mid, leaves in mids:
            if name == mid:
                found.update({mid, *leaves})
            if name in leaves:
                found.add(name)
    return found


def planned(large_project: Any, lc: ModuleType) -> dict[str, tuple[tuple[str, ...], tuple[int, int]]]:
    """Quotation id -> (code names, (start, end)) for all three documents, from the plans."""
    result: dict[str, tuple[tuple[str, ...], tuple[int, int]]] = {}
    for corpus, facts in ((lc.main_corpus(), large_project.main), (lc.paragraph_corpus(), large_project.paragraph)):
        for q in corpus.quotations:
            result[facts.quotation_ids[q.index]] = (q.codes, (q.start, q.end))
    for (start, end, codes), quotation_id in zip(lc.small_quotations(), large_project.small.quotation_ids, strict=True):
        result[quotation_id] = (tuple(codes), (start, end))
    return result


def test_every_code_with_and_without_subcodes_equals_the_plan(
    session: ProjectSession, large_project: Any, lc: ModuleType
) -> None:
    plan = planned(large_project, lc)
    name_of = {code_id: name for name, code_id in large_project.code_ids.items()}
    document_order = {d.document_id: i for i, d in enumerate(list_documents(session))}
    assert len(large_project.code_ids) == 26 and len(plan) == 5_404
    for name, code_id in large_project.code_ids.items():
        for include in (False, True):
            wanted_names = closure(lc, name) if include else {name}
            result = retrieve_by_code(session, code_id, include)
            expected = {qid for qid, (codes, _span) in plan.items() if wanted_names & set(codes)}
            returned = [r.view.quotation_id for r in result.quotations]
            assert len(returned) == len(set(returned)) == len(expected), (name, include)
            assert set(returned) == expected, (name, include)
            direct = {qid for qid in expected if name in plan[qid][0]}
            assert result.direct_quotations == len(direct)
            assert result.subcode_only_quotations == len(expected) - len(direct)
            assert result.total_quotations == len(expected)
            assert result.matching_codings == sum(len(wanted_names & set(plan[q][0])) for q in expected)
            assert result.descendant_codes == len(wanted_names) - 1
            for item in result.quotations:
                codes, span = plan[item.view.quotation_id]
                assert (int(item.view.start), int(item.view.end)) == span  # the stored range, as planned
                assert {name_of[m.code_id] for m in item.matched} == wanted_names & set(codes)
                assert all((m.match is MatchKind.DIRECT) == (m.code_id == code_id) for m in item.matched)
                assert {name_of[c.code_id] for c in item.view.codings} == set(codes)  # all codings, matching or not
            keys = [
                (document_order[r.view.document_id], int(r.view.start), int(r.view.end), r.view.quotation_id)
                for r in result.quotations
            ]
            assert keys == sorted(keys), (name, include)  # the documented order
            if not include:
                assert tuple(r.view for r in result.quotations) == coded_quotations(session, code_id)


def test_the_hierarchy_is_three_levels_and_a_root_reaches_its_leaves(
    session: ProjectSession, large_project: Any, lc: ModuleType
) -> None:
    root = retrieve_by_code(session, large_project.code_ids["Trabajo"], True)
    assert root.descendant_codes == 12  # three middle codes and nine leaves
    leaf_result = retrieve_by_code(session, large_project.code_ids["Salario"], True)
    assert leaf_result.descendant_codes == 0 and leaf_result.subcode_only_quotations == 0
    assert root.total_quotations > leaf_result.total_quotations > 0
