"""A9.5 audit regressions through the heading, Qt tooltip and retrieval details."""

from dataclasses import replace
from pathlib import Path
from shutil import copyfile
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QModelIndex, Qt
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QApplication, QToolTip
from tests.ui.test_ui_a92c1_retrieval_filter import Env, Wait, build, ids_of, state_of
from tests.ui.test_ui_a92c2_retrieval_sync import select_group
from tests.ui.test_ui_attributes import Held

from aspicioqda.app.attributes import set_document_attributes
from aspicioqda.app.commands import import_text_document
from aspicioqda.app.document_filters import AttributeChoices, GroupChoice, ValueChoice
from aspicioqda.app.groups import create_document_group, delete_document_group, document_groups, set_group_members
from aspicioqda.app.retrieval import (
    FilteredRetrieval,
    RetrievalFilterOptions,
    retrieval_filter_options,
    retrieve_filtered,
)
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, new_id
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.ui import messages, worker
from aspicioqda.ui.filter_dialog import RetrievalFilterDialog
from aspicioqda.ui.main_window import MainWindow, _RetrievalDetailsDialog
from aspicioqda.ui.worker import DeleteGroup, SetDocumentAttributes, SetGroupMembers


@pytest.fixture
def env(window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path) -> Env:
    env = Env(window, prompts, wait, build(tmp_path))
    env.open()
    return env


def details(env: Env) -> str:
    env.window.action_retrieval_details.trigger()
    title, text = env.prompts.retrieval_details_shown[-1]
    dialog = _RetrievalDetailsDialog(env.window, title, text)
    try:
        return dialog.text.toPlainText()
    finally:
        dialog.deleteLater()


def show_summary_tooltip(env: Env, name: str) -> None:
    env.window.show_retrieval_tab()
    env.window.activateWindow()
    label = env.window.retrieval_filter_summary
    env.wait(label.isVisible)
    QApplication.processEvents()
    point = label.rect().center()
    QApplication.sendEvent(label, QHelpEvent(QEvent.Type.ToolTip, point, label.mapToGlobal(point)))
    if not QToolTip.isVisible():
        env.wait(QToolTip.isVisible)
    assert QToolTip.isVisible() and name in QToolTip.text()


@pytest.mark.parametrize("chooser_waiting", [False, True])
def test_reference_refusal_cannot_resurrect_names_on_code_clear(
    env: Env, monkeypatch: pytest.MonkeyPatch, chooser_waiting: bool
) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    assert set(ids_of(w)) == env.shown("a", "c")
    w.codes.setCurrentIndex(QModelIndex())
    assert "Norte" in details(env)  # a verified filter is still valid without a code
    env.code("Raiz")

    def delete_then_retrieve(
        session: ProjectSession, code_id: CodeId, include: bool, criteria: RetrievalFilter
    ) -> FilteredRetrieval:
        group = next(g for g in document_groups(session) if g.group_id == env.info.groups["Norte"])
        delete_document_group(session, group.group_id, expected=group)
        return retrieve_filtered(session, code_id, include, criteria)

    monkeypatch.setattr(worker, "retrieve_filtered", delete_then_retrieve)
    before = env.requested("LoadRetrievalFilterOptions")
    w.show()
    with Held(w) as held:
        if chooser_waiting:
            w.open_retrieval_filter_dialog()
            env.wait(lambda: bool(held.of("LoadRetrievalFilterOptions")))
        show_summary_tooltip(env, "Norte")
        w.include_subcodes.setChecked(True)
        assert not QToolTip.isVisible() or "Norte" not in QToolTip.text()
        show_summary_tooltip(env, "actualizando")
        env.wait(lambda: bool(held.of("LoadFilteredCodeRetrieval")))
        (reply,) = held.of("LoadFilteredCodeRetrieval")
        assert reply.error is not None and reply.error.code == "REFERENCE_NOT_FOUND"
        w._on_reply(reply)
        assert state_of(w) == "failed"
        assert not QToolTip.isVisible() or "actualizando" not in QToolTip.text()
        w.codes.setCurrentIndex(QModelIndex())
        if chooser_waiting:
            w._on_reply(held.of("LoadRetrievalFilterOptions")[0])  # contradicted snapshot arriving late
            assert "Norte" not in w.retrieval_filter_summary.accessibleDescription()
            assert len(env.prompts.retrieval_filter_offered) == 1
            # The already requested chooser is fulfilled separately with fresh options.
            env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 2)
            env.prompts.retrieval_filter_choices.append(None)
            w._on_reply(held.of("LoadRetrievalFilterOptions")[1])
    assert ids_of(w) == [] and env.counts() == "" and state_of(w) == "failed"
    w.codes.setCurrentIndex(QModelIndex())
    label = w.retrieval_filter_summary
    assert w._retrieval_filter == env.norte()
    assert env.requested("LoadRetrievalFilterOptions") == before + (2 if chooser_waiting else 0)
    for surface in (label.text(), label.toolTip(), label.accessibleName(), label.accessibleDescription(), details(env)):
        assert "Norte" not in surface

    # A known invalid reference is a filter problem even when another code is selected.
    env.code("Raiz")
    assert state_of(w) == "failed" and not w.action_export_retrieval.isEnabled()
    w.codes.setCurrentIndex(QModelIndex())
    assert state_of(w) == "failed"
    monkeypatch.setattr(worker, "retrieve_filtered", retrieve_filtered)
    env.apply(env.norte())
    assert state_of(w) == "failed" and "Norte" not in details(env)
    env.include(False)
    env.apply(env.sur())
    assert state_of(w) == "ready" and "Sur" in details(env)
    env.code("Raiz")
    assert set(ids_of(w)) == env.shown("c", "e")


def test_legal_group_delimiter_collisions_have_literal_distinct_details(env: Env) -> None:
    w = env.window
    env.apply(env.norte())
    options = w._retrieval_options
    assert options is not None
    names = ("0", "A", "B\u00bb o \u00abC", "A\u00bb o \u00abB", "C")
    groups = tuple(GroupChoice(DocumentGroupId(new_id()), name, 0) for name in names)
    w._retrieval_options = replace(options, filters=replace(options.filters, groups=groups))
    label = w.retrieval_filter_summary
    for indices, expected in (
        ((0, 1, 2), "Grupos: \u00ab0\u00bb o \u00abA\u00bb o \u00abB\\\u00bb o \\\u00abC\u00bb"),
        ((0, 3, 4), "Grupos: \u00ab0\u00bb o \u00abA\\\u00bb o \\\u00abB\u00bb o \u00abC\u00bb"),
    ):
        w._apply_retrieval_filter(
            RetrievalFilter.of(documents=DocumentFilter.of([groups[i].group_id for i in indices], []))
        )
        assert label.accessibleDescription() == f"Filtro de citas activo: 3 grupos\n{expected}"
        assert label.toolTip().endswith(expected)
        expected_details = expected
        for index in indices:
            # Exact identity suffixes in the details are tested against the fixture's IDs.
            label_by_index = (
                "\u00ab0\u00bb",
                "\u00abA\u00bb",
                "\u00abB\\\u00bb o \\\u00abC\u00bb",
                "\u00abA\\\u00bb o \\\u00abB\u00bb",
                "\u00abC\u00bb",
            )
            token = label_by_index[index]
            expected_details = expected_details.replace(token, f"{token} (id {groups[index].group_id})", 1)
        assert f"- {expected_details}\n" in details(env)


@pytest.mark.parametrize("kind", ["document", "group", "attribute", "value"])
def test_single_selected_unicode_twin_has_a_catalog_identity_cue(env: Env, kind: str) -> None:
    w = env.window
    if kind == "document":
        env.code("Raiz")
    env.apply(env.norte())
    options = w._retrieval_options
    assert options is not None
    names = ("Caf\u00e9", "Cafe\u0301")
    docs = tuple(replace(doc, name=name) for doc, name in zip(options.documents[:2], names, strict=True))
    groups = tuple(GroupChoice(DocumentGroupId(new_id()), name, 0) for name in names)
    attrs = tuple(AttributeChoices(AttributeId(new_id()), name, AttributeType.TEXT, (), 0) for name in names)
    value_attr = AttributeChoices(
        AttributeId(new_id()), "Sector", AttributeType.TEXT, tuple(ValueChoice(name, 1) for name in names), 0
    )
    w._retrieval_options = replace(
        options, documents=docs, filters=replace(options.filters, groups=groups, attributes=(*attrs, value_attr))
    )
    quotation_by_document = {env.info.docs["Uno"]: "a", env.info.docs["Dos"]: "c"}
    for index, cue in enumerate(("U+00E9@4", "U+0301@5")):
        name = names[index]
        match kind:
            case "document":
                criteria = RetrievalFilter.of([docs[index].document_id])
            case "group":
                criteria = RetrievalFilter.of(documents=DocumentFilter.of([groups[index].group_id], []))
            case "attribute":
                condition = AttributeCondition(attrs[index].attribute_id, frozenset(), True)
                criteria = RetrievalFilter.of(documents=DocumentFilter.of([], [condition]))
            case _:
                if index == 1:  # the NFD value has since disappeared from the inventory
                    current = w._retrieval_options
                    assert current is not None
                    only_nfc = replace(value_attr, values=value_attr.values[:1])
                    w._retrieval_options = replace(
                        current, filters=replace(current.filters, attributes=(*attrs, only_nfc))
                    )
                condition = AttributeCondition(value_attr.attribute_id, frozenset({name}))
                criteria = RetrievalFilter.of(documents=DocumentFilter.of([], [condition]))
        w._apply_retrieval_filter(criteria)
        if kind == "document":
            env.settle()
            assert set(ids_of(w)) == env.shown(quotation_by_document[docs[index].document_id])
        label = w.retrieval_filter_summary
        for surface in (label.text(), label.toolTip()):
            assert name in surface and cue in surface and names[1 - index] not in surface
        if kind == "value":
            cue = ("[U+0043 U+0061 U+0066 U+00E9]", "[U+0043 U+0061 U+0066 U+0065 U+0301]")[index]
        for surface in (label.accessibleDescription(), details(env)):
            assert name in surface and cue in surface and names[1 - index] not in surface


def test_spanish_order_matches_the_chooser_for_group_preview_and_details(env: Env) -> None:
    w = env.window
    env.apply(env.norte())
    options = w._retrieval_options
    assert options is not None
    groups = tuple(GroupChoice(DocumentGroupId(new_id()), name, 0) for name in ("Zulu", "\u00c1baco"))
    w._retrieval_options = replace(options, filters=replace(options.filters, groups=groups))
    w._apply_retrieval_filter(RetrievalFilter.of(documents=DocumentFilter.of([g.group_id for g in groups], [])))
    assert env.summary() == "Filtro activo: grupo \u00ab\u00c1baco\u00bb (+1)"
    assert (
        f"Grupos: \u00ab\u00c1baco\u00bb (id {groups[1].group_id}) o \u00abZulu\u00bb (id {groups[0].group_id})"
        in details(env)
    )


def test_visible_tooltip_is_retired_on_metadata_invalidation(env: Env) -> None:
    w = env.window
    w.show()
    env.code("Raiz")
    env.apply(env.norte())
    group = next(g for g in w._groups if g.group_id == env.info.groups["Norte"])
    try:
        with Held(w) as held:
            w._submit(DeleteGroup(group), w._group_deleted)
            env.wait(lambda: bool(held.of("DeleteGroup")))
            show_summary_tooltip(env, "Norte")
            w._on_reply(held.of("DeleteGroup")[0])
            assert state_of(w) == "pending"
            assert not QToolTip.isVisible() or "Norte" not in QToolTip.text()
        for reply in held.replies[1:]:
            w._on_reply(reply)
        env.settle()
    finally:
        QToolTip.hideText()


def test_mixed_user_delimiters_are_quoted_in_every_criteria_kind(env: Env) -> None:
    w = env.window
    env.apply(env.norte())
    options = w._retrieval_options
    assert options is not None
    document = replace(options.documents[0], name="D\u00bb\\ruta")
    group = GroupChoice(DocumentGroupId(new_id()), "G\u00ab y \u00bb", 0)
    attribute = AttributeChoices(AttributeId(new_id()), "A\u00bb: \u00abX", AttributeType.TEXT, (), 0)
    value = "texto\u00bb o \u00abSin valor\\n"
    w._retrieval_options = replace(
        options, documents=(document,), filters=replace(options.filters, groups=(group,), attributes=(attribute,))
    )
    condition = AttributeCondition(attribute.attribute_id, frozenset({value}), True)
    w._apply_retrieval_filter(
        RetrievalFilter.of([document.document_id], DocumentFilter.of([group.group_id], [condition]))
    )
    lines = [
        "Documentos: \u00abD\\\u00bb\\\\ruta\u00bb",
        "Grupos: \u00abG\\\u00ab y \\\u00bb\u00bb",
    ]
    assert w._retrieval_filter.documents.conditions[0].values == frozenset({value})
    for line in lines:
        assert line in w.retrieval_filter_summary.accessibleDescription()
    actual_details = details(env)
    assert f"Documentos: \u00abD\\\u00bb\\\\ruta\u00bb (id {document.document_id})" in actual_details
    assert f"Grupos: \u00abG\\\u00ab y \\\u00bb\u00bb (id {group.group_id})" in actual_details
    value_witness = (
        "[U+0074 U+0065 U+0078 U+0074 U+006F U+00BB U+0020 U+006F U+0020 U+00AB U+0053 U+0069 "
        "U+006E U+0020 U+0076 U+0061 U+006C U+006F U+0072 U+005C U+006E]"
    )
    value_text = "\u00abtexto\\\u00bb o \\\u00abSin valor\\\\n\u00bb"
    assert value_text + " " + value_witness + " o Sin valor" in w.retrieval_filter_summary.accessibleDescription()
    assert (
        f"Atributo \u00abA\\\u00bb: \\\u00abX\u00bb (id {attribute.attribute_id}): "
        f"{value_text} {value_witness} o Sin valor" in actual_details
    )


def test_refresh_does_not_dismiss_an_unrelated_visible_tooltip(env: Env) -> None:
    w = env.window
    w.show()
    w.show_retrieval_tab()
    w.activateWindow()
    button = w.retrieval_filter_button
    env.wait(button.isVisible)
    QApplication.processEvents()
    env.apply(env.norte())
    QToolTip.showText(button.mapToGlobal(button.rect().center()), button.toolTip(), button)
    try:
        if not QToolTip.isVisible():
            env.wait(QToolTip.isVisible)
        assert QToolTip.isVisible() and QToolTip.text() == button.toolTip()
        w.clear_retrieval_filter()
        assert QToolTip.isVisible() and QToolTip.text() == button.toolTip()
    finally:
        QToolTip.hideText()
    env.settle()


def test_late_options_cannot_replace_names_in_another_project_with_reused_ids(env: Env, tmp_path: Path) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    with Held(w) as held:
        w._retrieval_inputs_changed()
        w.action_close.trigger()
        env.wait(lambda: bool(held.of("LoadRetrievalFilterOptions")) and bool(held.of("CloseProject")))
    (old,) = held.of("LoadRetrievalFilterOptions")
    w._on_reply(held.of("CloseProject")[0])
    assert w.retrieval_filter_summary.accessibleDescription() == ""
    clone = tmp_path / "clone.asqda"
    copyfile(env.info.path, clone)
    env.prompts.open = clone
    w.action_open.trigger()
    env.wait(lambda: w._project_open and w.documents.count() == 3 and w.codes.code_count() == 3)
    # The old reply remains pending, so progress is checked explicitly until it is discarded.
    group_id = env.info.groups["Norte"]
    select_group(w, group_id)
    env.prompts.group_forms = [("Cloned", "")]
    w.action_edit_group.trigger()
    env.wait(lambda: any(g.group_id == group_id and g.name == "Cloned" for g in w._groups))
    env.prompts.retrieval_filter_choices.append(env.norte())
    w.open_retrieval_filter_dialog()
    env.wait(lambda: env.summary() == "Filtro activo: grupo \u00abCloned\u00bb")
    w._on_reply(old)
    env.settle()
    for surface in (
        w.retrieval_filter_summary.toolTip(),
        w.retrieval_filter_summary.accessibleDescription(),
        details(env),
    ):
        assert "Cloned" in surface and "Norte" not in surface


@pytest.mark.parametrize(
    ("names", "quoted"),
    [
        (("A\ufdd0B", "A\ufdd1B"), ("\u00abA\\uFDD0B\u00bb", "\u00abA\\uFDD1B\u00bb")),
        (("Paz", "\u0420az"), ("\u00abPaz\u00bb", "\u00ab\\u0420az\u00bb")),
        (("Area", "A\ufe0frea"), ("\u00abArea\u00bb", "\u00abA\\uFE0Frea\u00bb")),
    ],
)
def test_real_groups_keep_distinct_visible_identities(
    env: Env, monkeypatch: pytest.MonkeyPatch, names: tuple[str, str], quoted: tuple[str, str]
) -> None:
    def add_groups(session: ProjectSession) -> RetrievalFilterOptions:
        for name, document in zip(names, ("Uno", "Dos"), strict=True):
            group_id = create_document_group(session, name)
            set_group_members(session, group_id, expected_members=(), members=[env.info.docs[document]])
        return retrieval_filter_options(session)

    w = env.window
    env.code("Raiz")
    monkeypatch.setattr(worker, "retrieval_filter_options", add_groups)
    env.prompts.retrieval_filter_choices.append(None)
    w.open_retrieval_filter_dialog()
    env.settle()
    monkeypatch.setattr(worker, "retrieval_filter_options", retrieval_filter_options)
    options = w._retrieval_options
    assert options is not None
    groups = {group.name: group.group_id for group in options.filters.groups}
    for name, expected, row in zip(names, quoted, ("a", "c"), strict=True):
        env.apply(RetrievalFilter.of(documents=DocumentFilter.of([groups[name]], [])))
        assert ids_of(w) == [env.info.q[row]]
        w.action_retrieval_details.trigger()
        title, text = env.prompts.retrieval_details_shown[-1]
        dialog = _RetrievalDetailsDialog(w, title, text)
        try:
            line = f"Grupos: {expected}"
            expected_details = f"{line} (id {groups[name]})"
            assert expected_details in dialog.text.toPlainText() and expected_details in text
            assert line in w.retrieval_filter_summary.accessibleDescription()
            assert env.summary() == f"Filtro activo: grupo {expected}"
            dialog.show()
            QApplication.processEvents()
            assert dialog.text.find(expected_details)
            assert dialog.text.cursorRect().intersects(dialog.text.viewport().rect())
        finally:
            dialog.close()
            dialog.deleteLater()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("A\ufdd0B", "\u00abA\\uFDD0B\u00bb"),
        ("A\ufdd1B", "\u00abA\\uFDD1B\u00bb"),
        (r"A\uFDD0B", "\u00abA\\\\uFDD0B\u00bb"),
        ("A\rB\nC", "\u00abA\\rB\\nC\u00bb"),
        ("A\u2028B\u2029C", "\u00abA\\u2028B\\u2029C\u00bb"),
        ("A\ufffeB\U0010ffffC", "\u00abA\\uFFFEB\\U0010FFFFC\u00bb"),
        ("A\u0085B\u00a0C", "\u00abA\\u0085B\\u00A0C\u00bb"),
        ("\u00abA\u00bb o \u00abB\u00bb", "\u00ab\\\u00abA\\\u00bb o \\\u00abB\\\u00bb\u00bb"),
    ],
)
def test_qt_details_keep_display_escapes_distinct(window: MainWindow, raw: str, expected: str) -> None:
    rendered = messages.retrieval_text_choice(raw, False)
    dialog = _RetrievalDetailsDialog(window, "Detalles", f"Grupos: {rendered}")
    try:
        assert dialog.text.toPlainText().startswith(f"Grupos: {expected}")
        assert rendered.startswith(expected)
    finally:
        dialog.deleteLater()


def test_options_first_deletion_disables_export_before_cancel_and_can_be_corrected(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    assert set(ids_of(w)) == env.shown("a", "c")
    assert w.action_export_retrieval.isEnabled() and w._exportable_retrieval() is not None

    def delete_then_read(session: ProjectSession) -> RetrievalFilterOptions:
        group = next(g for g in document_groups(session) if g.group_id == env.info.groups["Norte"])
        delete_document_group(session, group.group_id, expected=group)
        return retrieval_filter_options(session)

    def assert_failed() -> None:
        assert ids_of(w) == [] and env.counts() == "" and state_of(w) == "failed"
        assert w._retrieval_filter == env.norte()
        assert not w.action_export_retrieval.isEnabled()
        assert w._retrieval_shown is None and w._exportable_retrieval() is None
        assert w.retrieval_filter_summary.accessibleDescription() == ""
        assert "Norte" not in w.retrieval_filter_summary.toolTip()

    stock_prompt = env.prompts.choose_retrieval_filter

    def cancel(_parent: object, options: RetrievalFilterOptions, applied: RetrievalFilter) -> None:
        assert env.info.groups["Norte"] not in options.filters.group_ids
        assert applied == env.norte()
        assert_failed()

    reads = env.requested("LoadFilteredCodeRetrieval")
    with Held(w) as held:
        w.open_retrieval_filter_dialog()
        env.wait(lambda: bool(held.of("LoadRetrievalFilterOptions")))
        monkeypatch.setattr(worker, "retrieval_filter_options", delete_then_read)
        monkeypatch.setattr(env.prompts, "choose_retrieval_filter", cancel)
        w.open_retrieval_filter_dialog()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 2)
        old, current = held.of("LoadRetrievalFilterOptions")
        assert current.error is None
        w._on_reply(current)
        assert_failed()
        w._on_reply(old)
        assert_failed()
    assert env.requested("LoadFilteredCodeRetrieval") == reads

    monkeypatch.setattr(worker, "retrieval_filter_options", retrieval_filter_options)
    monkeypatch.setattr(env.prompts, "choose_retrieval_filter", stock_prompt)
    env.apply(env.sur())
    assert set(ids_of(w)) == env.shown("c", "e")
    assert state_of(w) == "ready" and w.action_export_retrieval.isEnabled()


def test_current_options_preserve_valid_empty_retrieval_with_zero_occurrence_value(
    env: Env,
) -> None:
    w = env.window
    env.code("Raiz")
    never_stored = "Nunca guardado"
    condition = AttributeCondition(env.info.sector, frozenset({never_stored}))
    criteria = RetrievalFilter.of(documents=DocumentFilter.of([], [condition]))
    env.apply(criteria)
    shown = w._exportable_retrieval()
    assert shown is not None and ids_of(w) == [] and state_of(w) == "ready"
    counts = env.counts()
    reads = env.requested("LoadFilteredCodeRetrieval")
    env.prompts.retrieval_filter_choices.append(None)
    w.open_retrieval_filter_dialog()
    env.settle()
    options = w._retrieval_options
    assert options is not None
    attr = next(a for a in options.filters.attributes if a.attribute_id == env.info.sector)
    assert never_stored not in {choice.value for choice in attr.values}
    assert w._exportable_retrieval() is shown and env.counts() == counts
    assert w._retrieval_filter == criteria and state_of(w) == "ready"
    assert env.requested("LoadFilteredCodeRetrieval") == reads


@pytest.mark.parametrize("contradiction", ["document", "attribute", "type"])
def test_current_options_validate_reference_catalogs_and_canonical_types(
    env: Env, monkeypatch: pytest.MonkeyPatch, contradiction: str
) -> None:
    w = env.window
    env.code("Raiz")
    existing = env.only("Uno") if contradiction == "document" else env.educacion()
    env.apply(existing)
    snapshot = w._exportable_retrieval()
    assert snapshot is not None and ids_of(w) and w.action_export_retrieval.isEnabled()

    env.prompts.retrieval_filter_choices.append(None)
    w.open_retrieval_filter_dialog()
    env.settle()
    assert w._exportable_retrieval() is snapshot and w.action_export_retrieval.isEnabled()

    def contradictory_read(session: ProjectSession) -> RetrievalFilterOptions:
        options = retrieval_filter_options(session)
        if contradiction == "document":
            documents = tuple(doc for doc in options.documents if doc.document_id != env.info.docs["Uno"])
            return replace(
                options, documents=documents, filters=replace(options.filters, document_count=len(documents))
            )
        attributes = (
            (replace(options.filters.attributes[0], value_type=AttributeType.NUMBER, values=()),)
            if contradiction == "type"
            else ()
        )
        return replace(options, filters=replace(options.filters, attributes=attributes))

    def cancel(parent: MainWindow, options: RetrievalFilterOptions, current: RetrievalFilter) -> None:
        assert state_of(w) == "failed" and ids_of(w) == [] and env.counts() == ""
        assert w._exportable_retrieval() is None and not w.action_export_retrieval.isEnabled()
        dialog = RetrievalFilterDialog(parent, options, current)
        try:
            assert dialog.retrieval_filter() == existing
        finally:
            dialog.deleteLater()

    monkeypatch.setattr(worker, "retrieval_filter_options", contradictory_read)
    monkeypatch.setattr(env.prompts, "choose_retrieval_filter", cancel)
    w.open_retrieval_filter_dialog()
    env.settle()
    assert state_of(w) == "failed" and w._retrieval_filter == existing and w._retrieval_shown is None


def test_same_attribute_values_have_exact_identity_in_complete_qt_details(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    values = ("Paz", "Pa\u034fz")

    def assign_then_read(session: ProjectSession) -> RetrievalFilterOptions:
        for name, value in zip(("Uno", "Dos"), values, strict=True):
            set_document_attributes(
                session,
                env.info.docs[name],
                expected_values={env.info.sector: "Salud"},
                changes={env.info.sector: value},
            )
        return retrieval_filter_options(session)

    w = env.window
    env.code("Raiz")
    monkeypatch.setattr(worker, "retrieval_filter_options", assign_then_read)
    env.prompts.retrieval_filter_choices.append(None)
    w.open_retrieval_filter_dialog()
    env.settle()
    monkeypatch.setattr(worker, "retrieval_filter_options", retrieval_filter_options)
    options = w._retrieval_options
    assert options is not None
    assert {v.value for v in options.filters.attributes[0].values} == {*values, "Educaci\u00f3n"}
    for value, expected, row in zip(
        values, ("U+0050 U+0061 U+007A", "U+0050 U+0061 U+034F U+007A"), ("a", "c"), strict=True
    ):
        condition = AttributeCondition(env.info.sector, frozenset({value}))
        env.apply(RetrievalFilter.of(documents=DocumentFilter.of([], [condition])))
        assert ids_of(w) == [env.info.q[row]]
        assert expected not in env.summary()
        w.action_retrieval_details.trigger()
        title, text = env.prompts.retrieval_details_shown[-1]
        dialog = _RetrievalDetailsDialog(w, title, text)
        try:
            assert f"[{expected}]" in text
            assert f"[{expected}]" in w.retrieval_filter_summary.accessibleDescription()
            assert f"[{expected}]" in dialog.text.toPlainText()
            dialog.show()
            QApplication.processEvents()
            assert dialog.text.find(f"[{expected}]")
            assert dialog.text.cursorRect().intersects(dialog.text.viewport().rect())
        finally:
            dialog.close()
            dialog.deleteLater()


@pytest.mark.parametrize("kind", ["group", "value", "other_group", "other_value", "missing", "read_failure"])
def test_authoritative_options_only_retire_positive_rows_when_no_alternative_can_match(
    env: Env, monkeypatch: pytest.MonkeyPatch, kind: str, tmp_path: Path
) -> None:
    w = env.window
    env.code("Raiz")
    groups = [env.info.groups["Norte"]]
    alternatives = {"Educaci\u00f3n"}
    if kind == "other_group":
        groups.append(env.info.groups["Sur"])
    if kind == "other_value":
        alternatives.add("Salud")
    if kind in ("group", "other_group"):
        criteria = RetrievalFilter.of(documents=DocumentFilter.of(groups, []))
    else:
        condition = AttributeCondition(env.info.sector, frozenset(alternatives), kind == "missing")
        criteria = RetrievalFilter.of(documents=DocumentFilter.of([], [condition]))
    env.apply(criteria)
    snapshot = w._exportable_retrieval()
    assert snapshot is not None and w.action_export_retrieval.isEnabled() and ids_of(w)
    old_ids, old_counts = ids_of(w), env.counts()
    must_retire = kind in ("group", "value")

    def change_then_read(session: ProjectSession) -> RetrievalFilterOptions:
        if kind == "read_failure":
            raise RuntimeError("synthetic options read failure")
        if kind in ("group", "other_group"):
            set_group_members(
                session, groups[0], expected_members=[env.info.docs["Uno"], env.info.docs["Dos"]], members=[]
            )
        else:
            set_document_attributes(
                session,
                env.info.docs["Tres"],
                expected_values={env.info.sector: "Educaci\u00f3n"},
                changes={env.info.sector: None},
            )
        return retrieval_filter_options(session)

    def assert_panel() -> None:
        assert w._retrieval_filter == criteria
        if must_retire:
            assert ids_of(w) == [] and env.counts() == ""
            assert w._retrieval_shown is None and w._exportable_retrieval() is None
            assert not w.action_export_retrieval.isEnabled()
            assert state_of(w) != "failed" and "no disponibles" in env.summary()
        else:
            assert ids_of(w) == old_ids and env.counts() == old_counts
            assert w._retrieval_shown is snapshot and state_of(w) == "ready"

    stock_prompt = env.prompts.choose_retrieval_filter

    def cancel(_parent: object, _options: RetrievalFilterOptions, applied: RetrievalFilter) -> None:
        assert applied == criteria
        assert_panel()

    loads = env.requested("LoadFilteredCodeRetrieval")
    with Held(w) as held:
        w.open_retrieval_filter_dialog()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1)
        monkeypatch.setattr(worker, "retrieval_filter_options", change_then_read)
        monkeypatch.setattr(env.prompts, "choose_retrieval_filter", cancel)
        w.open_retrieval_filter_dialog()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 2)
        old, current = held.of("LoadRetrievalFilterOptions")
        w._on_reply(current)
        assert_panel()
        w._on_reply(old)
        assert_panel()
    assert env.requested("LoadFilteredCodeRetrieval") == loads
    if must_retire:
        monkeypatch.setattr(worker, "retrieval_filter_options", retrieval_filter_options)
        monkeypatch.setattr(env.prompts, "choose_retrieval_filter", stock_prompt)
        env.apply(criteria)  # explicitly retry the same valid filter
        assert state_of(w) == "ready" and ids_of(w) == [] and "Ninguna cita" in env.counts()
        assert w._exportable_retrieval() is not None and env.requested("LoadFilteredCodeRetrieval") == loads + 1

        if kind == "group":
            w.action_close.trigger()
            env.settle()
            clone = tmp_path / "after-empty.aspicio"
            copyfile(env.info.path, clone)
            env.prompts.open = clone
            w.action_open.trigger()
            env.settle()
            assert w._retrieval_filter.is_empty and w._retrieval_shown is None and env.summary() == ""


def test_chooser_refuses_incompatible_checked_condition_and_checked_replacement(env: Env) -> None:
    env.apply(env.educacion())
    w = env.window
    options = w._retrieval_options
    assert options is not None
    typed = replace(options.filters.attributes[0], value_type=AttributeType.NUMBER, values=())
    dialog = RetrievalFilterDialog(
        w, replace(options, filters=replace(options.filters, attributes=(typed,))), env.educacion()
    )
    try:
        stale = next(item for item, data in dialog._choices() if data[0] == "stale_attribute")
        missing = next(item for item, data in dialog._choices() if data[0] == "missing")
        missing.setCheckState(0, Qt.CheckState.Checked)
        assert stale.checkState(0) == Qt.CheckState.Checked
        assert not dialog.apply_button.isEnabled()
        assert "Desmarque" in dialog.explanation.text()
        dialog.accept()
        assert dialog.result() == 0
        with pytest.raises(ValueError, match="incompatible attribute selections"):
            dialog.retrieval_filter()
        stale.setCheckState(0, Qt.CheckState.Unchecked)
        assert dialog.apply_button.isEnabled()
        assert dialog.retrieval_filter().documents.conditions == (
            AttributeCondition(env.info.sector, frozenset(), True),
        )
    finally:
        dialog.deleteLater()


@pytest.mark.parametrize(
    ("value", "witness"),
    [
        ("Paz", "U+0050 U+0061 U+007A"),
        ("\u0420az", "U+0420 U+0061 U+007A"),
        ("A\ufe0frea", "U+0041 U+FE0F U+0072 U+0065 U+0061"),
        ("A\ufdd0B", "U+0041 U+FDD0 U+0042"),
        ("A\ufdd1B", "U+0041 U+FDD1 U+0042"),
        (r"\uFDD0", "U+005C U+0075 U+0046 U+0044 U+0044 U+0030"),
    ],
)
def test_exact_value_identity_includes_every_alternative_and_distinguishes_missing(
    env: Env, value: str, witness: str
) -> None:
    condition = AttributeCondition(env.info.sector, frozenset({value, "Sin valor"}), True)
    env.apply(RetrievalFilter.of(documents=DocumentFilter.of([], [condition])))
    label = env.window.retrieval_filter_summary
    literal_missing = "\u00abSin valor\u00bb [U+0053 U+0069 U+006E U+0020 U+0076 U+0061 U+006C U+006F U+0072]"
    for surface in (details(env), label.accessibleDescription()):
        assert f"[{witness}]" in surface
        assert literal_missing in surface
        assert surface.count(" o Sin valor") == 1
    assert f"[{witness}]" not in label.text()


def test_incomplete_attribute_counts_do_not_prove_zero_matches(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.educacion())
    shown = w._exportable_retrieval()
    assert shown is not None and ids_of(w) == [env.info.q["e"]]

    def incomplete_options(session: ProjectSession) -> RetrievalFilterOptions:
        real = retrieval_filter_options(session)
        attributes = (replace(real.filters.attributes[0], values=()),)
        return replace(real, filters=replace(real.filters, attributes=attributes))

    monkeypatch.setattr(worker, "retrieval_filter_options", incomplete_options)
    env.prompts.retrieval_filter_choices.append(None)
    w.open_retrieval_filter_dialog()
    env.settle()
    assert w._exportable_retrieval() is shown and ids_of(w) == [env.info.q["e"]]


@pytest.mark.parametrize("kind", ["group", "attribute"])
def test_authoritative_zero_scope_retires_empty_quotations_with_positive_scope(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    info = build(tmp_path)
    opened = ProjectSession.open(info.path)
    assert isinstance(opened, SessionOpened)
    group = info.groups["Norte"]
    uno, dos = info.docs["Uno"], info.docs["Dos"]
    with opened.session as session:
        extra = tmp_path / "extra.txt"
        extra.write_text("Documento sint\u00e9tico", encoding="utf8")
        for index in range(13):
            import_text_document(session, extra, name=f"Extra {index}")
        set_group_members(session, group, expected_members=[uno, dos], members=[uno])
    env = Env(window, prompts, wait, info)
    prompts.open = info.path
    window.action_open.trigger()
    env.settle()
    assert window.documents.count() == 16
    env.code("Solo")  # no codings, even though one document passes either filter
    criteria = env.norte() if kind == "group" else env.educacion()
    env.apply(criteria)

    def assert_ready_scope(scope: int) -> None:
        snapshot = window._exportable_retrieval()
        assert snapshot is not None and window.action_export_retrieval.isEnabled()
        assert snapshot.is_empty and ids_of(window) == [] and state_of(window) == "ready"
        assert snapshot.counts is not None and snapshot.counts.documents_in_scope == scope
        assert f"Documentos en el filtro: {scope} de 16" in env.counts()

    def cancel_unchanged_scope(scope: int) -> None:
        previous = window._exportable_retrieval()
        requests = env.requested("LoadFilteredCodeRetrieval")
        prompts.retrieval_filter_choices.append(None)
        window.open_retrieval_filter_dialog()
        env.settle()
        assert_ready_scope(scope)
        assert window._exportable_retrieval() is previous
        assert env.requested("LoadFilteredCodeRetrieval") == requests

    assert_ready_scope(1)
    cancel_unchanged_scope(1)

    # Run the actual change on the worker, bypassing the normal GUI metadata-change notification.
    request = (
        SetGroupMembers(group, (uno,), ())
        if kind == "group"
        else SetDocumentAttributes(info.docs["Tres"], {info.sector: "Educaci\u00f3n"}, {info.sector: None})
    )
    changed: list[object] = []
    window._submit(request, changed.append)
    env.settle()
    assert len(changed) == 1
    assert_ready_scope(1)

    def assert_unavailable() -> None:
        assert window._retrieval_filter == criteria and not window._retrieval_filter_invalid
        assert state_of(window) == "unavailable" and env.summary() == "Citas no disponibles"
        assert ids_of(window) == [] and env.counts() == ""
        assert window._retrieval_shown is None and window._exportable_retrieval() is None
        assert not window.action_export_retrieval.isEnabled()

    def cancel(_parent: object, options: RetrievalFilterOptions, applied: RetrievalFilter) -> None:
        assert applied == criteria and options.filters.rules_out_documents(criteria.documents)
        assert_unavailable()

    loads = env.requested("LoadFilteredCodeRetrieval")
    with monkeypatch.context() as patch:
        patch.setattr(prompts, "choose_retrieval_filter", cancel)
        with Held(window) as held:
            window.open_retrieval_filter_dialog()
            wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1)
            (reply,) = held.of("LoadRetrievalFilterOptions")
            assert reply.error is None
            window._on_reply(reply)
    assert_unavailable()
    assert env.requested("LoadFilteredCodeRetrieval") == loads
    env.apply(criteria)
    assert env.requested("LoadFilteredCodeRetrieval") == loads + 1
    assert_ready_scope(0)
    cancel_unchanged_scope(0)


@pytest.mark.parametrize("order", ["old_first", "options_first", "options_first_error"])
def test_zero_scope_options_supersede_pending_pre_mutation_retrieval(
    env: Env, monkeypatch: pytest.MonkeyPatch, order: str
) -> None:
    w = env.window
    group = env.info.groups["Norte"]
    uno, dos = env.info.docs["Uno"], env.info.docs["Dos"]
    w._submit(SetGroupMembers(group, (uno, dos), (uno,)), lambda _: None)
    env.settle()
    env.code("Solo")
    env.apply(env.norte())
    assert ids_of(w) == [] and "Documentos en el filtro: 1 de 3" in env.counts()
    criteria = env.norte()
    queries = env.requested("LoadFilteredCodeRetrieval")

    def unavailable() -> None:
        assert state_of(w) == "unavailable" and env.summary() == "Citas no disponibles"
        assert w._retrieval_filter == criteria and not w._retrieval_filter_invalid
        assert ids_of(w) == [] and env.counts() == ""
        assert w._retrieval_shown is None and w._exportable_retrieval() is None
        assert not w.action_export_retrieval.isEnabled()

    with Held(w) as held:
        w.include_subcodes.setChecked(True)
        env.wait(lambda: len(held.of("LoadFilteredCodeRetrieval")) == 1)
        if order == "options_first_error":

            def fail(*_args: object) -> FilteredRetrieval:
                raise RuntimeError("synthetic pre-mutation retrieval error")

            monkeypatch.setattr(worker, "retrieve_filtered", fail)
        w.include_subcodes.setChecked(False)
        env.wait(lambda: len(held.of("LoadFilteredCodeRetrieval")) == 2)
        older, latest = held.of("LoadFilteredCodeRetrieval")
        assert isinstance(older.value, FilteredRetrieval) and older.value.documents_in_scope == 1
        if order == "options_first_error":
            assert latest.error is not None
        else:
            assert isinstance(latest.value, FilteredRetrieval) and latest.value.documents_in_scope == 1
        monkeypatch.setattr(worker, "retrieve_filtered", retrieve_filtered)
        pending_sequence = w._retrieval_seq
        assert w._retrieval_shown is None and ids_of(w) == [] and state_of(w) == "pending"
        w._submit(SetGroupMembers(group, (uno,), ()), lambda _: None)
        env.wait(lambda: len(held.of("SetGroupMembers")) == 1)
        (mutation,) = held.of("SetGroupMembers")
        assert mutation.error is None
        w._on_reply(mutation)
        w.open_retrieval_filter_dialog()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1)
        (options,) = held.of("LoadRetrievalFilterOptions")
        assert older.request_id < latest.request_id < mutation.request_id < options.request_id
        assert isinstance(options.value, RetrievalFilterOptions)
        assert next(g.member_count for g in options.value.filters.groups if g.group_id == group) == 0

        def cancel(_parent: object, _options: RetrievalFilterOptions, applied: RetrievalFilter) -> None:
            assert applied == criteria
            unavailable()

        with monkeypatch.context() as patch:
            patch.setattr(env.prompts, "choose_retrieval_filter", cancel)
            if order == "old_first":
                w._on_reply(latest)
                assert state_of(w) == "ready" and "Documentos en el filtro: 1 de 3" in env.counts()
            w._on_reply(options)
        assert w._retrieval_seq > pending_sequence
        unavailable()
        if order != "old_first":
            w._on_reply(latest)
            unavailable()
        w._on_reply(older)
        unavailable()
        assert [
            entry
            for entry in w.request_log
            if entry[2] == "discarded" and entry[0] in {older.request_id, latest.request_id}
        ] == [
            (reply.request_id, "LoadFilteredCodeRetrieval", "discarded")
            for reply in ((older,) if order == "old_first" else (latest, older))
        ]

    assert env.requested("LoadFilteredCodeRetrieval") == queries + 2
    env.apply(criteria)
    assert env.requested("LoadFilteredCodeRetrieval") == queries + 3
    assert state_of(w) == "ready" and "Documentos en el filtro: 0 de 3" in env.counts()
    snapshot = w._exportable_retrieval()
    assert snapshot is not None and snapshot.is_empty


def test_zero_scope_options_retire_retained_count_without_superseding_later_read(env: Env) -> None:
    w = env.window
    env.code("Solo")
    criteria = env.norte()
    env.apply(criteria)
    shown = w._exportable_retrieval()
    assert shown is not None and shown.is_empty and ids_of(w) == []
    assert shown.counts is not None and shown.counts.documents_in_scope == 2
    old_count = "Documentos en el filtro: 2 de 3"
    assert old_count in env.counts() and old_count in w.coded_counts.accessibleName()
    kind = "LoadFilteredCodeRetrieval"
    (producer_id,) = [i for i, name, state in w.request_log if name == kind and state == "completed"]
    requests = env.requested(kind)
    group = env.info.groups["Norte"]
    members = (env.info.docs["Uno"], env.info.docs["Dos"])

    with Held(w) as held:
        w._submit(SetGroupMembers(group, members, ()), lambda _: None)
        env.wait(lambda: len(held.of("SetGroupMembers")) == 1)
        (mutation,) = held.of("SetGroupMembers")
        assert mutation.error is None
        w._on_reply(mutation)
        env.prompts.retrieval_filter_choices.append(None)
        w.open_retrieval_filter_dialog()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1)
        (options,) = held.of("LoadRetrievalFilterOptions")
        assert isinstance(options.value, RetrievalFilterOptions)
        assert next(g.member_count for g in options.value.filters.groups if g.group_id == group) == 0
        w._reload_coded(env.info.codes["Solo"])
        env.wait(lambda: len(held.of(kind)) == 1)
        (later,) = held.of(kind)
        assert producer_id < mutation.request_id < options.request_id < later.request_id
        assert isinstance(later.value, FilteredRetrieval) and later.value.documents_in_scope == 0
        assert state_of(w) == "pending" and old_count in env.counts() and w._retrieval_shown is None

        w._on_reply(options)
        assert state_of(w) == "pending" and w._retrieval_filter == criteria
        assert ids_of(w) == [] and env.counts() == ""
        assert w.coded_counts.accessibleName() == w.coded_counts.toolTip() == ""
        assert w._retrieval_shown is None and w._exportable_retrieval() is None
        assert not w.action_export_retrieval.isEnabled()
        assert len(env.prompts.retrieval_filter_offered) == 2
        assert env.requested(kind) == requests + 1 and later.request_id in w._pending
        w._on_reply(later)

    assert state_of(w) == "ready" and w._retrieval_filter == criteria
    assert ids_of(w) == [] and "Documentos en el filtro: 0 de 3" in w.coded_counts.accessibleName()
    snapshot = w._exportable_retrieval()
    assert snapshot is not None and snapshot is not shown and snapshot.is_empty
    assert snapshot.counts is not None and snapshot.counts.documents_in_scope == 0
    assert w.action_export_retrieval.isEnabled() and env.requested(kind) == requests + 1


@pytest.mark.parametrize("empty_scope", [False, True])
def test_options_preserve_pending_retrieval_without_proof_against_its_read(env: Env, empty_scope: bool) -> None:
    w = env.window
    env.code("Solo")
    criteria = env.nobody() if empty_scope else env.norte()
    env.apply(criteria)

    def request_options() -> None:
        env.prompts.retrieval_filter_choices.append(None)
        w.open_retrieval_filter_dialog()

    with Held(w) as held:
        if empty_scope:
            request_options()
        w.include_subcodes.setChecked(True)
        sequence = w._retrieval_seq
        if not empty_scope:
            request_options()
        env.wait(
            lambda: len(held.of("LoadRetrievalFilterOptions")) == 1 and len(held.of("LoadFilteredCodeRetrieval")) == 1
        )
        (options,) = held.of("LoadRetrievalFilterOptions")
        (retrieval,) = held.of("LoadFilteredCodeRetrieval")
        assert isinstance(options.value, RetrievalFilterOptions)
        assert options.value.filters.rules_out_documents(criteria.documents) is empty_scope
        assert (options.request_id < retrieval.request_id) is empty_scope
        w._on_reply(options)
        assert w._retrieval_seq == sequence and state_of(w) == "pending"
        assert w._retrieval_shown is None and not w.action_export_retrieval.isEnabled()
        w._on_reply(retrieval)
    assert state_of(w) == "ready"
    assert f"Documentos en el filtro: {0 if empty_scope else 2} de 3" in env.counts()
    snapshot = w._exportable_retrieval()
    assert snapshot is not None and snapshot.is_empty


@pytest.mark.parametrize("order", ["options_first", "later_result_first", "later_result_retained"])
def test_zero_scope_options_do_not_supersede_a_later_read_with_retained_rows(env: Env, order: str) -> None:
    w = env.window
    group = env.info.groups["Norte"]
    members = (env.info.docs["Uno"], env.info.docs["Dos"])
    env.code("Raiz")
    env.apply(env.norte())
    expected_ids = env.shown("a", "c")
    assert set(ids_of(w)) == expected_ids
    w._submit(SetGroupMembers(group, members, ()), lambda _: None)
    env.settle()
    later_result_first = order != "options_first"
    kind = "LoadFilteredCodeRetrieval"
    requests = env.requested(kind)
    positive_count = "Documentos en el filtro: 2 de 3"

    with Held(w) as held:
        env.prompts.retrieval_filter_choices.append(None)
        w.open_retrieval_filter_dialog()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1)
        if later_result_first:
            w._submit(SetGroupMembers(group, (), members), lambda _: None)
        w._reload_coded(env.info.codes["Raiz"])  # refresh path that leaves old rows on screen
        assert set(ids_of(w)) == expected_ids and w._retrieval_shown is None
        env.wait(lambda: len(held.of(kind)) == 1)
        (options,) = held.of("LoadRetrievalFilterOptions")
        (retrieval,) = held.of(kind)
        assert options.request_id < retrieval.request_id and isinstance(options.value, RetrievalFilterOptions)
        assert next(g.member_count for g in options.value.filters.groups if g.group_id == group) == 0
        assert isinstance(retrieval.value, FilteredRetrieval)
        if later_result_first:
            (mutation,) = held.of("SetGroupMembers")
            assert mutation.error is None and options.request_id < mutation.request_id < retrieval.request_id
            assert {q.view.quotation_id for q in retrieval.value.retrieval.quotations} == expected_ids
            w._on_reply(mutation)
            w._on_reply(retrieval)
            assert state_of(w) == "ready" and set(ids_of(w)) == expected_ids
            assert positive_count in w.coded_counts.accessibleName()
            assert w._exportable_retrieval() is not None
        if order == "later_result_retained":
            w._reload_coded(env.info.codes["Raiz"])
            env.wait(lambda: len(held.of(kind)) == 2)
            (_, refresh) = held.of(kind)
            assert retrieval.request_id < refresh.request_id
        sequence = w._retrieval_seq
        w._on_reply(options)
        assert w._retrieval_seq == sequence
        if not later_result_first:
            assert ids_of(w) == [] and env.counts() == "" and state_of(w) == "pending"
            assert w._exportable_retrieval() is None
            w._on_reply(retrieval)
        if order == "later_result_retained":
            assert state_of(w) == "pending" and set(ids_of(w)) == expected_ids
            assert positive_count in env.counts() and positive_count in w.coded_counts.accessibleName()
            assert w._retrieval_shown is None and w._exportable_retrieval() is None
            assert not w.action_export_retrieval.isEnabled() and refresh.request_id in w._pending
            w._on_reply(refresh)

    scope = 2 if later_result_first else 0
    assert state_of(w) == "ready" and f"Documentos en el filtro: {scope} de 3" in env.counts()
    shown = w._exportable_retrieval()
    assert shown is not None and w.action_export_retrieval.isEnabled()
    assert set(ids_of(w)) == (expected_ids if later_result_first else set())
    assert env.requested(kind) == requests + (2 if order == "later_result_retained" else 1)
