"""Stage A9.2d: the documented policy for a reference that no longer exists when a *filtered retrieval* meets it.

A9.2c1/c2 specify, and A9.2d keeps, this behaviour: the filtered retrieval fails closed (nothing unfiltered is
shown), the criteria are **not** pruned by the error, and the error handler asks for **nothing** (no options refresh).
That differs from the A7.6 navigator, whose results handler asks for the options so that the missing reference is
removed; whether the retrieval should do the same is a future design decision, recorded in the A9.2d closeout. These
tests pin the current behaviour so that a change of it is a conscious one, and they check that the real dialog and
the window agree about such a reference (the dialog lists it under *Ya no existen*, checked).

Synthetic data only; the project is built by the A9.2c1 helper.
"""

from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from tests.ui.test_ui_a92c1_retrieval_filter import UNFILTERED_OFF, Env, Info, Wait, build, ids_of, state_of

from aspicioqda.domain.document_filter import DocumentFilter
from aspicioqda.domain.ids import DocumentGroupId, new_id
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.ui import messages
from aspicioqda.ui.filter_dialog import RETRIEVAL_STALE_SECTION, RetrievalFilterDialog
from aspicioqda.ui.main_window import MainWindow


@pytest.fixture
def info(tmp_path: Any) -> Info:
    return build(tmp_path)


@pytest.fixture
def env(window: MainWindow, prompts: Any, wait: Wait, info: Info) -> Env:
    e = Env(window, prompts, wait, info)
    e.open()
    return e


def turns(qapp: QApplication, count: int = 5) -> None:
    for _ in range(count):
        qapp.processEvents()


def test_a_missing_reference_met_by_the_filtered_retrieval_fails_closed_prunes_nothing_and_asks_for_nothing(
    env: Env, qapp: QApplication
) -> None:
    w = env.window
    env.code("Raiz")
    gone = env.unknown_group()
    options_before = env.requested("LoadRetrievalFilterOptions")
    unfiltered_before = env.requested("LoadCodeRetrieval")
    env.apply(gone)  # the dialog's own options request is the one allowed; the retrieval then meets the missing group
    turns(qapp)
    env.settle()
    assert env.requested("LoadRetrievalFilterOptions") - options_before == 1  # the dialog's, and none from the error
    assert env.requested("LoadCodeRetrieval") == unfiltered_before  # nothing unfiltered was asked for instead
    assert state_of(w) == "failed" and ids_of(w) == [] and env.counts() == ""  # closed: no quotation, no count
    assert w._retrieval_filter == gone  # not pruned by the error
    assert w.banner_kind == "refusal" and w.banner.text().endswith(messages.RETRIEVAL_FILTER_FAILED)
    assert "Se quit" not in w.banner.text()  # nothing was removed, so nothing is announced
    assert w.action_clear_retrieval_filter.isEnabled()  # clearing is the way out


def test_the_navigator_filter_does_ask_for_its_options_after_the_same_failure(env: Env, qapp: QApplication) -> None:
    """The contrast that the closeout documents: the A7.6 navigator refreshes its options on REFERENCE_NOT_FOUND."""
    w = env.window
    gone = DocumentFilter(frozenset({DocumentGroupId(new_id())}))
    options_before = env.requested("LoadFilterOptions")
    env.prompts.filter_choices.append(gone)
    w.action_filter_documents.trigger()
    env.settle()
    turns(qapp)
    env.settle()
    assert env.requested("LoadFilterOptions") - options_before == 2  # the dialog's request and the error's refresh


def test_the_real_dialog_lists_the_missing_reference_the_window_still_holds_checked_under_ya_no_existen(
    env: Env,
) -> None:
    w = env.window
    env.code("Raiz")
    gone = env.unknown_group()
    env.apply(gone)
    assert state_of(w) == "failed"
    env.prompts.retrieval_filter_choices.append(None)  # open the dialog again and cancel
    w.action_filter_retrieval.trigger()
    env.settle()
    options, criteria = env.prompts.retrieval_filter_offered[-1]
    assert criteria == gone  # the window offers the criteria it holds, ghost included
    assert not (set(gone.documents.group_ids) & options.filters.group_ids)  # and options that do not know it
    dialog = RetrievalFilterDialog(None, options, criteria)
    titles = [dialog.tree.topLevelItem(i).text(0) for i in range(dialog.tree.topLevelItemCount())]  # type: ignore[union-attr]
    assert titles[0] == RETRIEVAL_STALE_SECTION  # in front, so it cannot be missed
    stale = [(item, data) for item, data in dialog._choices() if data[0] == "stale_group"]
    assert len(stale) == 1 and stale[0][0].checkState(0) == Qt.CheckState.Checked
    assert dialog.retrieval_filter() == gone  # the dialog prunes nothing itself
    assert w._retrieval_filter == gone and state_of(w) == "failed"  # and cancelling left the window as it was


def test_applying_known_references_after_a_failure_repairs_the_filter_and_clearing_restores_the_panel(
    env: Env,
) -> None:
    w = env.window
    env.code("Raiz")
    mixed = RetrievalFilter.of(
        documents=DocumentFilter(frozenset({DocumentGroupId(new_id()), env.info.groups["Norte"]}))
    )
    env.apply(mixed)
    assert state_of(w) == "failed" and ids_of(w) == []
    repaired = env.norte()  # what the criteria are once the ghost is unchecked in the dialog
    env.apply(repaired)
    assert w._retrieval_filter == repaired and state_of(w) == "ready"
    assert set(ids_of(w)) == env.shown("a", "c")
    w.clear_retrieval_filter()
    env.settle()
    assert env.counts() == UNFILTERED_OFF
