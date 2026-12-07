"""Deterministic pure-stdlib REFI-QDA 1.0 ``.qdpx`` exporter (Milestone A12 / A12.2; D4, D6, D7, D10).

Builds REFI-QDA 1.0 ``.qdpx`` packages 100% in memory using Python 3.15 stdlib only (``io``, ``re``, ``zipfile``,
``xml.sax.saxutils``). Zero system temporary files (PRIVACY_SECURITY P4), zero third-party packages, and zero
wall-clock timestamps in ZIP headers so identical committed snapshots always produce byte-identical ``.qdpx``
archives before closing and after reopening.

Key contracts:

- **Namespace and schema order:** ``project.qde`` uses UTF-8 without BOM (``<?xml version="1.0" encoding="utf-8"?>``),
  default namespace ``urn:QDA-XML:project:1.0``, and exact REFI-QDA 1.0 ``Project.xsd`` ``xs:sequence`` element order
  and attribute names.
- **Uppercase canonical GUIDs (ADR-006, DATA_MODEL §2.1):** every GUID attribute, ``internal://<GUID>.txt`` reference,
  and ``sources/<GUID>.txt`` member path uses uppercase ``XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX``.
- **Deterministic ZIP archive:** every ``ZipInfo`` uses fixed ``date_time = (1980, 1, 1, 0, 0, 0)``,
  ``compress_type = zipfile.ZIP_DEFLATED``, ``external_attr = 0o644 << 16``, and ``create_system = 3``, written in fixed
  member order: ``project.qde`` followed by ``sources/<UPPER-GUID>.txt`` in document creation order.
- **Verbatim canonical source text (UNICODE_CONTRACT §2, ADR-003):** each ``sources/<UPPER-GUID>.txt`` member stores
  exact ``revision.text.encode("utf-8")`` (UTF-8 without BOM, no appended LF, unaffected by XML 1.0 control-character
  restrictions).
- **Fail-closed XML 1.0 control-character guard (D10):** any string serialized into ``project.qde`` XML that contains
  an XML 1.0 disallowed code point (``U+0000..U+0008``, ``U+000B``, ``U+000C``, ``U+000E..U+001F``, ``U+D800..U+DFFF``,
  ``U+FFFE``, ``U+FFFF``) raises a content-free ``UnsupportedContent`` error naming only the entity/field tokens,
  disallowed code point integer, and canonical entity ID.
- **Content-free reporting (CLAUDE.md, PRIVACY_SECURITY P3):** ``RefiExportReport`` and ``RefiExportSummary`` carry
  only counts, canonical IDs, archive size, and SHA-256 digest -- never corpus text, names, or file paths.
- **Atomic publication:** ``export_refi_qda`` publishes via ``app.exports.write_export``, never overwriting existing
  files and refusing backup/recovery folders.
"""

import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final
from xml.sax.saxutils import escape as xml_escape

from aspicioqda.app.exports import write_export
from aspicioqda.app.refi_export import (
    RefiCode,
    RefiDocument,
    RefiExportSnapshot,
    RefiNote,
    RefiQuotation,
    refi_export_snapshot,
)
from aspicioqda.app.session import ProjectSession
from aspicioqda.domain.errors import ErrorCode, UnsupportedContent, ValidationError
from aspicioqda.domain.ids import DocumentId, QuotationId, parse_id

REFI_NAMESPACE: Final = "urn:QDA-XML:project:1.0"
REFI_ORIGIN: Final = "AspicioQDA"

_XML_HEADER: Final = '<?xml version="1.0" encoding="utf-8"?>'
_ZIP_DATE_TIME: Final = (1980, 1, 1, 0, 0, 0)
_ZIP_EXTERNAL_ATTR: Final = 0o644 << 16

#: XML 1.0 (Fifth Edition, section 2.2) disallowed code points (D10).
_XML_1_0_DISALLOWED_RE: Final = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


@dataclass(frozen=True, slots=True)
class RefiExportReport:
    """Content-free report of exported REFI-QDA entities, omissions, and fidelity warnings (PRIVACY_SECURITY P3)."""

    users: int
    documents: int
    quotations: int
    codes: int
    codings: int
    notes: int
    note_refs: int
    historical_revisions_omitted: int
    historical_quotations_skipped: int
    historical_codings_skipped: int
    historical_memo_links_skipped: int
    groups_omitted: int
    group_memberships_omitted: int
    attributes_omitted: int
    attribute_values_omitted: int
    non_nfc_documents: tuple[DocumentId, ...]
    split_cluster_quotations: tuple[QuotationId, ...]
    undetermined_cluster_quotations: tuple[QuotationId, ...]
    original_bytes_differ_from_canonical: int
    docx_originals_omitted: int

    @property
    def has_warnings(self) -> bool:
        return bool(
            self.non_nfc_documents
            or self.split_cluster_quotations
            or self.undetermined_cluster_quotations
            or self.original_bytes_differ_from_canonical
            or self.docx_originals_omitted
            or self.historical_revisions_omitted
            or self.historical_quotations_skipped
            or self.historical_codings_skipped
            or self.historical_memo_links_skipped
            or self.groups_omitted
            or self.group_memberships_omitted
            or self.attributes_omitted
            or self.attribute_values_omitted
        )


@dataclass(frozen=True, slots=True)
class RefiQdpxPackage:
    """In-memory deterministic ``.qdpx`` archive bytes and its content-free ``RefiExportReport``."""

    data: bytes
    report: RefiExportReport


@dataclass(frozen=True, slots=True)
class RefiExportSummary:
    """A published REFI-QDA ``.qdpx`` export (content-free: report, size in bytes, and SHA-256 digest)."""

    report: RefiExportReport
    size: int
    sha256: str


def _upper_guid(value: str) -> str:
    """Format a canonical UUID in uppercase as required by REFI-QDA export (ADR-006, DATA_MODEL §2.1)."""
    return parse_id(value).upper()


def _check_xml_1_0(value: str, *, entity: str, field: str, entity_id: str) -> str:
    """Refuse any XML 1.0 disallowed character fail-closed with a content-free ``UnsupportedContent`` error (D10)."""
    match = _XML_1_0_DISALLOWED_RE.search(value)
    if match is not None:
        raise UnsupportedContent(
            ErrorCode.INVALID_TEXT_VALUE,
            entity_ids=(entity_id,),
            detail={
                "entity": entity,
                "field": field,
                "reason": "xml_disallowed_char",
                "codepoint": ord(match.group(0)),
            },
        )
    return value


def _xml_text(value: str) -> str:
    """Escape XML element text while preserving literal CR (``U+000D``) as ``&#13;``."""
    escaped = xml_escape(value)
    if "\r" in escaped:
        escaped = escaped.replace("\r", "&#13;")
    return escaped


def _xml_attr(value: str) -> str:
    """Escape XML attribute value while preserving TAB, LF, and CR via numeric character references."""
    escaped = xml_escape(value, {'"': "&quot;"})
    if "\t" in escaped:
        escaped = escaped.replace("\t", "&#9;")
    if "\n" in escaped:
        escaped = escaped.replace("\n", "&#10;")
    if "\r" in escaped:
        escaped = escaped.replace("\r", "&#13;")
    return escaped


def _append_codes_xml(lines: list[str], snapshot: RefiExportSnapshot) -> None:
    """Serialize ``<CodeBook><Codes>...</Codes></CodeBook>`` iteratively in strict ``Project.xsd`` sequence order."""
    roots = snapshot.codes_by_parent.get(None, ())
    if not roots:
        return
    lines.append("  <CodeBook>")
    lines.append("    <Codes>")
    stack: list[tuple[str, RefiCode, int]] = [("open", code, 3) for code in reversed(roots)]
    while stack:
        action, code, level = stack.pop()
        indent = "  " * level
        if action == "close":
            lines.append(f"{indent}</Code>")
            continue
        code_name = _check_xml_1_0(code.name, entity="code", field="name", entity_id=code.code_id)
        code_desc = _check_xml_1_0(code.description, entity="code", field="description", entity_id=code.code_id)
        attrs = [
            f'guid="{_upper_guid(code.code_id)}"',
            f'name="{_xml_attr(code_name)}"',
            f'isCodable="{"true" if code.is_codable else "false"}"',
        ]
        if code.color is not None:
            attrs.append(f'color="{_xml_attr(code.color)}"')
        subcodes = snapshot.codes_by_parent.get(code.code_id, ())
        has_children = bool(code_desc or code.note_ids or subcodes)
        if not has_children:
            lines.append(f"{indent}<Code {' '.join(attrs)}/>")
            continue
        lines.append(f"{indent}<Code {' '.join(attrs)}>")
        # Project.xsd CodeType xs:sequence: Description? -> NoteRef* -> Code*
        if code_desc:
            lines.append(f"{indent}  <Description>{_xml_text(code_desc)}</Description>")
        for memo_id in code.note_ids:
            lines.append(f'{indent}  <NoteRef targetGUID="{_upper_guid(memo_id)}"/>')
        stack.append(("close", code, level))
        for sub in reversed(subcodes):
            stack.append(("open", sub, level + 1))
    lines.append("    </Codes>")
    lines.append("  </CodeBook>")


def _append_selection_xml(lines: list[str], quotation: RefiQuotation) -> None:
    """Serialize one ``<PlainTextSelection>`` in strict ``Project.xsd`` sequence order."""
    comment = _check_xml_1_0(quotation.comment, entity="quotation", field="comment", entity_id=quotation.quotation_id)
    attrs = (
        f'guid="{_upper_guid(quotation.quotation_id)}" '
        f'startPosition="{quotation.start}" '
        f'endPosition="{quotation.end}" '
        f'creatingUser="{_upper_guid(quotation.created_by)}" '
        f'creationDateTime="{quotation.created_at}" '
        f'modifyingUser="{_upper_guid(quotation.modified_by)}" '
        f'modifiedDateTime="{quotation.modified_at}"'
    )
    if not (comment or quotation.codings or quotation.note_ids):
        lines.append(f"      <PlainTextSelection {attrs}/>")
        return
    lines.append(f"      <PlainTextSelection {attrs}>")
    # Project.xsd PlainTextSelectionType xs:sequence: Description? -> Coding* -> NoteRef*
    if comment:
        lines.append(f"        <Description>{_xml_text(comment)}</Description>")
    for coding in quotation.codings:
        lines.append(
            f'        <Coding guid="{_upper_guid(coding.coding_id)}" '
            f'creatingUser="{_upper_guid(coding.created_by)}" '
            f'creationDateTime="{coding.created_at}">'
        )
        lines.append(f'          <CodeRef targetGUID="{_upper_guid(coding.code_id)}"/>')
        lines.append("        </Coding>")
    for memo_id in quotation.note_ids:
        lines.append(f'        <NoteRef targetGUID="{_upper_guid(memo_id)}"/>')
    lines.append("      </PlainTextSelection>")


def _append_document_xml(lines: list[str], doc: RefiDocument) -> None:
    """Serialize one ``<TextSource>`` in strict ``Project.xsd`` sequence order."""
    doc_guid = _upper_guid(doc.document_id)
    doc_name = _check_xml_1_0(doc.name, entity="document", field="name", entity_id=doc.document_id)
    doc_desc = _check_xml_1_0(doc.description, entity="document", field="description", entity_id=doc.document_id)
    attrs = (
        f'guid="{doc_guid}" '
        f'name="{_xml_attr(doc_name)}" '
        f'plainTextPath="internal://{doc_guid}.txt" '
        f'creatingUser="{_upper_guid(doc.created_by)}" '
        f'creationDateTime="{doc.created_at}" '
        f'modifyingUser="{_upper_guid(doc.modified_by)}" '
        f'modifiedDateTime="{doc.modified_at}"'
    )
    if not (doc_desc or doc.quotations or doc.note_ids):
        lines.append(f"    <TextSource {attrs}/>")
        return
    lines.append(f"    <TextSource {attrs}>")
    # Project.xsd TextSourceType xs:sequence:
    # Description? -> PlainTextContent? (omitted: plainTextPath is set) -> PlainTextSelection* -> Coding* -> NoteRef*
    if doc_desc:
        lines.append(f"      <Description>{_xml_text(doc_desc)}</Description>")
    for quotation in doc.quotations:
        _append_selection_xml(lines, quotation)
    for memo_id in doc.note_ids:
        lines.append(f'      <NoteRef targetGUID="{_upper_guid(memo_id)}"/>')
    lines.append("    </TextSource>")


def _append_note_xml(lines: list[str], note: RefiNote) -> None:
    """Serialize one ``<Note>`` (``TextSourceType``) with inline ``<PlainTextContent>``."""
    title = _check_xml_1_0(note.title, entity="memo", field="title", entity_id=note.memo_id)
    body = _check_xml_1_0(note.body, entity="memo", field="body", entity_id=note.memo_id)
    attrs = (
        f'guid="{_upper_guid(note.memo_id)}" '
        f'name="{_xml_attr(title)}" '
        f'creatingUser="{_upper_guid(note.created_by)}" '
        f'creationDateTime="{note.created_at}" '
        f'modifyingUser="{_upper_guid(note.modified_by)}" '
        f'modifiedDateTime="{note.modified_at}"'
    )
    lines.append(f"    <Note {attrs}>")
    lines.append(f"      <PlainTextContent>{_xml_text(body)}</PlainTextContent>")
    lines.append("    </Note>")


def render_project_qde(snapshot: RefiExportSnapshot) -> bytes:
    """Serialize ``snapshot`` to deterministic UTF-8 (no BOM) REFI-QDA 1.0 ``project.qde`` XML bytes."""
    project_name = _check_xml_1_0(
        snapshot.project_name, entity="project_info", field="name", entity_id=snapshot.project_id
    )
    project_desc = _check_xml_1_0(
        snapshot.project_description, entity="project_info", field="description", entity_id=snapshot.project_id
    )
    lines: list[str] = [
        _XML_HEADER,
        (
            f'<Project xmlns="{REFI_NAMESPACE}" '
            f'name="{_xml_attr(project_name)}" '
            f'origin="{REFI_ORIGIN}" '
            f'creatingUserGUID="{_upper_guid(snapshot.project_created_by)}" '
            f'creationDateTime="{snapshot.project_created_at}" '
            f'modifyingUserGUID="{_upper_guid(snapshot.project_modified_by)}" '
            f'modifiedDateTime="{snapshot.project_modified_at}">'
        ),
    ]

    # Project.xsd ProjectType xs:sequence:
    # Users? -> CodeBook? -> [Variables, Cases omitted] -> Sources? -> Notes? -> [Links, Sets, Graphs omitted]
    # -> Description? -> NoteRef*
    if snapshot.authors:
        lines.append("  <Users>")
        for author in snapshot.authors:
            display_name = _check_xml_1_0(
                author.display_name, entity="author", field="display_name", entity_id=author.id
            )
            lines.append(f'    <User guid="{_upper_guid(author.id)}" name="{_xml_attr(display_name)}"/>')
        lines.append("  </Users>")

    if snapshot.code_count > 0:
        _append_codes_xml(lines, snapshot)

    if snapshot.documents:
        lines.append("  <Sources>")
        for doc in snapshot.documents:
            _append_document_xml(lines, doc)
        lines.append("  </Sources>")

    if snapshot.notes:
        lines.append("  <Notes>")
        for note in snapshot.notes:
            _append_note_xml(lines, note)
        lines.append("  </Notes>")

    if project_desc:
        lines.append(f"  <Description>{_xml_text(project_desc)}</Description>")

    for memo_id in snapshot.project_note_ids:
        lines.append(f'  <NoteRef targetGUID="{_upper_guid(memo_id)}"/>')

    lines.append("</Project>")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _write_member(zf: zipfile.ZipFile, name: str, payload: bytes) -> None:
    info = zipfile.ZipInfo(filename=name, date_time=_ZIP_DATE_TIME)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = _ZIP_EXTERNAL_ATTR
    info.create_system = 3
    zf.writestr(info, payload)


def render_refi_qdpx(snapshot: RefiExportSnapshot) -> RefiQdpxPackage:
    """Serialize ``snapshot`` into a deterministic in-memory ``.qdpx`` archive and content-free report."""
    qde_bytes = render_project_qde(snapshot)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        _write_member(zf, "project.qde", qde_bytes)
        for doc in snapshot.documents:
            member_name = f"sources/{_upper_guid(doc.document_id)}.txt"
            # Exact canonical UTF-8 bytes: no BOM, no appended LF (UNICODE_CONTRACT §2, ADR-003).
            _write_member(zf, member_name, doc.text.encode("utf-8"))

    quotation_count = sum(len(doc.quotations) for doc in snapshot.documents)
    coding_count = sum(len(q.codings) for doc in snapshot.documents for q in doc.quotations)
    note_ref_count = (
        len(snapshot.project_note_ids)
        + sum(len(doc.note_ids) for doc in snapshot.documents)
        + sum(len(q.note_ids) for doc in snapshot.documents for q in doc.quotations)
        + sum(len(c.note_ids) for siblings in snapshot.codes_by_parent.values() for c in siblings)
    )
    report = RefiExportReport(
        users=len(snapshot.authors),
        documents=len(snapshot.documents),
        quotations=quotation_count,
        codes=snapshot.code_count,
        codings=coding_count,
        notes=len(snapshot.notes),
        note_refs=note_ref_count,
        historical_revisions_omitted=snapshot.historical_revisions_omitted,
        historical_quotations_skipped=snapshot.historical_quotations_skipped,
        historical_codings_skipped=snapshot.historical_codings_skipped,
        historical_memo_links_skipped=snapshot.historical_memo_links_skipped,
        groups_omitted=snapshot.groups_omitted,
        group_memberships_omitted=snapshot.group_memberships_omitted,
        attributes_omitted=snapshot.attributes_omitted,
        attribute_values_omitted=snapshot.attribute_values_omitted,
        non_nfc_documents=snapshot.non_nfc_documents,
        split_cluster_quotations=snapshot.split_cluster_quotations,
        undetermined_cluster_quotations=snapshot.undetermined_cluster_quotations,
        original_bytes_differ_from_canonical=snapshot.original_bytes_differ_from_canonical,
        docx_originals_omitted=snapshot.docx_originals_omitted,
    )
    return RefiQdpxPackage(data=buf.getvalue(), report=report)


def export_refi_qda(session: ProjectSession, target: Path) -> RefiExportSummary:
    """Snapshot, serialize, and atomically publish a REFI-QDA 1.0 ``.qdpx`` package (read-only for the project)."""
    if target.suffix.lower() != ".qdpx":
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "export_suffix"})
    snapshot = refi_export_snapshot(session)
    package = render_refi_qdpx(snapshot)
    published = write_export(session, target, package.data)
    return RefiExportSummary(
        report=package.report,
        size=published.size,
        sha256=published.sha256,
    )
