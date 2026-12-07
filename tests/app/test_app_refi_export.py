"""REFI-QDA 1.0 ``.qdpx`` export, ``RefiExportReport``, structural & XSD 1.0 validation tests (Milestone A12 / A12.2).

Covers:

- Unconditional clean-room pure-Python structural validator checking deterministic ZIP layout, namespace
  ``urn:QDA-XML:project:1.0``, exact REFI-QDA 1.0 ``Project.xsd`` ``xs:sequence`` element order and attributes,
  uppercase GUID format/uniqueness/referential integrity, ``plainTextPath`` (``internal://<GUID>.txt``) resolution,
  exact ``sources/<GUID>.txt`` UTF-8 bytes (no BOM, no appended LF), exact ``text[startPosition:endPosition]``,
  nested ``<Code>`` hierarchy, ``<Coding>``/``<CodeRef>``, ``<Notes>`` + ``<NoteRef>``, and strict separation of
  ``quotation.comment`` (``<PlainTextSelection><Description>``) from linked memos (``<NoteRef>``).
- Offline REFI-QDA 1.0 ``Project.xsd`` validation (JAXP when JDK ``java`` is available, or offline .NET
  ``XmlSchemaSet`` on Windows; external DTD/schema/network resolution strictly prohibited), including a negative
  sanity check proving invalid XML is rejected.
- Hash-checked research-baseline fixtures: ``Interview_D_unicode`` (D1, D2), ``Interview_C_crlf`` (C1, C2),
  ``F12_Interview_Q_graphemes`` (S1, S2 split; S3 control), ``X06b_EXP006b_V1..V11`` (``non_nfc_documents``),
  and ``GEN_edge_cases``.
- Empty project minimal valid ``.qdpx``, historical revisions/quotations/codings/memo-links skipped & counted,
  D7 omitted groups/memberships/attributes/attribute-values exact counts, ``docx_originals_omitted``,
  D10 XML 1.0 disallowed control-character refusal in ``project.qde`` vs. bit-for-bit preservation in
  ``sources/<GUID>.txt``, grapheme fallback & undetermined reporting, fail-closed integrity errors, atomic publication
  guards, reopen byte-equality, single-read-transaction spy, and content-free privacy checks.
"""

import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest

from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.commands import (
    ImportReport,
    apply_code,
    create_code,
    create_quotation,
    import_text_document,
)
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.memos import MemoTarget, create_memo, link_memo
from aspicioqda.app.refi_export import refi_export_snapshot
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.errors import ErrorCode, IntegrityError, StorageError, UnsupportedContent, ValidationError
from aspicioqda.domain.ids import DocumentId, QuotationId, RevisionId, new_id
from aspicioqda.interchange.refi_export import (
    REFI_NAMESPACE,
    REFI_ORIGIN,
    RefiExportReport,
    RefiExportSummary,
    export_refi_qda,
    render_refi_qdpx,
)
from aspicioqda.storage import repo

REPO = Path(__file__).resolve().parents[2]
HARNESS = REPO / "docs" / "research-baseline" / "harness"
DEFAULT_XSD = REPO / "docs" / "research-baseline" / "Project.xsd"

_NS_PREFIX = f"{{{REFI_NAMESPACE}}}"
_UPPER_GUID_RE = re.compile(r"[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}")
_RGB_RE = re.compile(r"#([A-Fa-f0-9]{6}|[A-Fa-f0-9]{3})")
_DATETIME_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z")
_SOURCE_MEMBER_RE = re.compile(r"sources/([0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12})\.txt")


# --- Clean-room pure-Python REFI-QDA 1.0 structural validator --------------------------------------------------------


@dataclass(frozen=True)
class ParsedSelection:
    guid: str
    start: int
    end: int
    text: str
    description: str | None
    codings: tuple[tuple[str, str], ...]  # (coding_guid, code_guid)
    note_refs: tuple[str, ...]


@dataclass(frozen=True)
class ParsedSource:
    guid: str
    name: str
    plain_text_path: str
    raw_bytes: bytes
    text: str
    description: str | None
    selections: tuple[ParsedSelection, ...]
    note_refs: tuple[str, ...]


@dataclass(frozen=True)
class ParsedCode:
    guid: str
    parent_guid: str | None
    name: str
    is_codable: bool
    color: str | None
    description: str | None
    note_refs: tuple[str, ...]


@dataclass(frozen=True)
class ParsedNote:
    guid: str
    name: str
    content: str


@dataclass(frozen=True)
class ParsedQdpx:
    members: tuple[str, ...]
    qde_bytes: bytes
    project_name: str
    project_origin: str | None
    project_description: str | None
    project_note_refs: tuple[str, ...]
    users: dict[str, str]
    codes: dict[str, ParsedCode]
    sources: dict[str, ParsedSource]
    notes: dict[str, ParsedNote]


def _local(tag: str) -> str:
    assert tag.startswith(_NS_PREFIX), f"Unexpected namespace in tag: {tag!r}"
    return tag[len(_NS_PREFIX) :]


def _assert_upper_guid(value: str | None, label: str) -> str:
    assert value is not None and _UPPER_GUID_RE.fullmatch(value) is not None, (
        f"Invalid uppercase GUID for {label}: {value!r}"
    )
    return value


def _assert_datetime(value: str | None, label: str) -> None:
    if value is not None:
        assert _DATETIME_RE.fullmatch(value) is not None, f"Invalid xs:dateTime for {label}: {value!r}"


def _assert_attrs(el: ET.Element, *, required: set[str], allowed: set[str], label: str) -> None:
    keys = set(el.attrib)
    missing = required - keys
    extra = keys - allowed
    assert not missing, f"{label} missing required attributes: {sorted(missing)}"
    assert not extra, f"{label} has unexpected attributes: {sorted(extra)}"


def _assert_sequence_order(
    el: ET.Element, allowed_order: tuple[str, ...], *, singular: set[str], label: str
) -> list[str]:
    rank = {name: idx for idx, name in enumerate(allowed_order)}
    last_rank = -1
    seen_singular: set[str] = set()
    names: list[str] = []
    for child in el:
        name = _local(child.tag)
        assert name in rank, f"{label} contains disallowed child <{name}>"
        r = rank[name]
        assert r >= last_rank, f"{label} child <{name}> violates Project.xsd xs:sequence order"
        if name in singular:
            assert name not in seen_singular, f"{label} repeats singular child <{name}>"
            seen_singular.add(name)
        last_rank = r
        names.append(name)
    return names


def validate_qdpx_structure(qdpx_bytes: bytes) -> ParsedQdpx:
    """Clean-room structural & referential validator for AspicioQDA REFI-QDA 1.0 ``.qdpx`` archives."""
    with zipfile.ZipFile(io.BytesIO(qdpx_bytes), mode="r") as zf:
        infos = zf.infolist()
        assert infos, "Archive must not be empty"
        members = tuple(info.filename for info in infos)
        assert members[0] == "project.qde", f"First ZIP member must be project.qde, got {members[0]!r}"
        for info in infos:
            assert info.date_time == (1980, 1, 1, 0, 0, 0), f"Non-deterministic ZIP timestamp on {info.filename}"
            assert info.compress_type == zipfile.ZIP_DEFLATED, f"Unexpected compress_type on {info.filename}"
            assert info.external_attr == (0o644 << 16), f"Unexpected external_attr on {info.filename}"
            assert info.create_system == 3, f"Unexpected create_system on {info.filename}"
        for member in members[1:]:
            assert _SOURCE_MEMBER_RE.fullmatch(member) is not None, f"Unexpected ZIP member: {member!r}"

        qde_bytes = zf.read("project.qde")
        assert not qde_bytes.startswith(b"\xef\xbb\xbf"), "project.qde must not contain a UTF-8 BOM"
        qde_text = qde_bytes.decode("utf-8")
        assert qde_text.startswith('<?xml version="1.0" encoding="utf-8"?>'), "Missing UTF-8 XML declaration"
        source_payloads = {member: zf.read(member) for member in members[1:]}

    root = ET.fromstring(qde_bytes)
    assert _local(root.tag) == "Project", f"Root element must be Project, got {root.tag!r}"
    _assert_attrs(
        root,
        required={"name"},
        allowed={
            "name",
            "origin",
            "creatingUserGUID",
            "creationDateTime",
            "modifyingUserGUID",
            "modifiedDateTime",
            "basePath",
        },
        label="Project",
    )
    _assert_datetime(root.get("creationDateTime"), "Project@creationDateTime")
    _assert_datetime(root.get("modifiedDateTime"), "Project@modifiedDateTime")

    # D7: Variables, Cases, Links, Sets, Graphs must NOT be emitted in the strict textual subset.
    _assert_sequence_order(
        root,
        ("Users", "CodeBook", "Sources", "Notes", "Description", "NoteRef"),
        singular={"Users", "CodeBook", "Sources", "Notes", "Description"},
        label="Project",
    )

    all_entity_guids: set[str] = set()

    def _register_guid(guid: str, label: str) -> str:
        checked = _assert_upper_guid(guid, label)
        assert checked not in all_entity_guids, f"Duplicate entity GUID {checked} on {label}"
        all_entity_guids.add(checked)
        return checked

    # 1. Users
    users: dict[str, str] = {}
    users_el = root.find(f"{_NS_PREFIX}Users")
    if users_el is not None:
        _assert_attrs(users_el, required=set(), allowed=set(), label="Users")
        user_children = list(users_el)
        assert len(user_children) >= 1, "<Users> must contain at least one <User> per Project.xsd"
        for u_el in user_children:
            assert _local(u_el.tag) == "User"
            _assert_attrs(u_el, required={"guid"}, allowed={"guid", "name", "id"}, label="User")
            assert len(list(u_el)) == 0, "<User> must have no children"
            uguid = _register_guid(u_el.get("guid") or "", "User@guid")
            users[uguid] = u_el.get("name") or ""

    for attr in ("creatingUserGUID", "modifyingUserGUID"):
        val = root.get(attr)
        if val is not None:
            assert _assert_upper_guid(val, f"Project@{attr}") in users, f"Project@{attr} references unknown user {val}"

    def _check_user_ref(val: str | None, label: str) -> None:
        if val is not None:
            assert _assert_upper_guid(val, label) in users, f"{label} references unknown user {val}"

    # 2. Notes (parse first so we can verify NoteRef targetGUIDs everywhere)
    notes: dict[str, ParsedNote] = {}
    notes_el = root.find(f"{_NS_PREFIX}Notes")
    if notes_el is not None:
        _assert_attrs(notes_el, required=set(), allowed=set(), label="Notes")
        note_children = list(notes_el)
        assert len(note_children) >= 1, "<Notes> must contain at least one <Note> per Project.xsd"
        for n_el in note_children:
            assert _local(n_el.tag) == "Note"
            _assert_attrs(
                n_el,
                required={"guid"},
                allowed={
                    "guid",
                    "name",
                    "plainTextPath",
                    "creatingUser",
                    "creationDateTime",
                    "modifyingUser",
                    "modifiedDateTime",
                },
                label="Note",
            )
            assert n_el.get("plainTextPath") is None, "<Note> must use inline <PlainTextContent>, not plainTextPath"
            _check_user_ref(n_el.get("creatingUser"), "Note@creatingUser")
            _check_user_ref(n_el.get("modifyingUser"), "Note@modifyingUser")
            _assert_datetime(n_el.get("creationDateTime"), "Note@creationDateTime")
            _assert_datetime(n_el.get("modifiedDateTime"), "Note@modifiedDateTime")
            _assert_sequence_order(
                n_el,
                ("Description", "PlainTextContent", "PlainTextSelection", "Coding", "NoteRef"),
                singular={"Description", "PlainTextContent"},
                label="Note",
            )
            ptc = n_el.find(f"{_NS_PREFIX}PlainTextContent")
            assert ptc is not None, "<Note> must contain <PlainTextContent>"
            nguid = _register_guid(n_el.get("guid") or "", "Note@guid")
            notes[nguid] = ParsedNote(guid=nguid, name=n_el.get("name") or "", content=ptc.text or "")

    def _collect_note_refs(el: ET.Element, label: str) -> tuple[str, ...]:
        refs: list[str] = []
        for nr in el.findall(f"{_NS_PREFIX}NoteRef"):
            _assert_attrs(nr, required={"targetGUID"}, allowed={"targetGUID"}, label=f"{label}/NoteRef")
            assert len(list(nr)) == 0
            target = _assert_upper_guid(nr.get("targetGUID"), f"{label}/NoteRef@targetGUID")
            assert target in notes, f"{label}/NoteRef references unknown Note {target}"
            refs.append(target)
        return tuple(refs)

    # 3. CodeBook
    codes: dict[str, ParsedCode] = {}
    cb_el = root.find(f"{_NS_PREFIX}CodeBook")
    if cb_el is not None:
        _assert_attrs(cb_el, required=set(), allowed=set(), label="CodeBook")
        cb_children = list(cb_el)
        assert len(cb_children) == 1 and _local(cb_children[0].tag) == "Codes"
        codes_el = cb_children[0]
        _assert_attrs(codes_el, required=set(), allowed=set(), label="Codes")
        top_codes = list(codes_el)
        assert len(top_codes) >= 1, "<Codes> must contain at least one <Code> per Project.xsd"

        stack: list[tuple[ET.Element, str | None]] = [(c, None) for c in reversed(top_codes)]
        while stack:
            c_el, parent_guid = stack.pop()
            assert _local(c_el.tag) == "Code"
            _assert_attrs(
                c_el,
                required={"guid", "name", "isCodable"},
                allowed={"guid", "name", "isCodable", "color"},
                label="Code",
            )
            _assert_sequence_order(c_el, ("Description", "NoteRef", "Code"), singular={"Description"}, label="Code")
            cguid = _register_guid(c_el.get("guid") or "", "Code@guid")
            codable_raw = c_el.get("isCodable")
            assert codable_raw in ("true", "false"), f"Invalid isCodable: {codable_raw!r}"
            color = c_el.get("color")
            if color is not None:
                assert _RGB_RE.fullmatch(color) is not None, f"Invalid Code@color: {color!r}"
            desc_el = c_el.find(f"{_NS_PREFIX}Description")
            codes[cguid] = ParsedCode(
                guid=cguid,
                parent_guid=parent_guid,
                name=c_el.get("name") or "",
                is_codable=(codable_raw == "true"),
                color=color,
                description=None if desc_el is None else (desc_el.text or ""),
                note_refs=_collect_note_refs(c_el, "Code"),
            )
            for child_code in reversed(c_el.findall(f"{_NS_PREFIX}Code")):
                stack.append((child_code, cguid))

    # 4. Sources
    sources: dict[str, ParsedSource] = {}
    referenced_members: set[str] = set()
    sources_el = root.find(f"{_NS_PREFIX}Sources")
    if sources_el is not None:
        _assert_attrs(sources_el, required=set(), allowed=set(), label="Sources")
        src_children = list(sources_el)
        assert len(src_children) >= 1, "<Sources> must contain at least one source per Project.xsd"
        for s_el in src_children:
            assert _local(s_el.tag) == "TextSource", f"Unexpected source element: {s_el.tag!r}"
            _assert_attrs(
                s_el,
                required={"guid", "plainTextPath"},
                allowed={
                    "guid",
                    "name",
                    "richTextPath",
                    "plainTextPath",
                    "creatingUser",
                    "creationDateTime",
                    "modifyingUser",
                    "modifiedDateTime",
                },
                label="TextSource",
            )
            _check_user_ref(s_el.get("creatingUser"), "TextSource@creatingUser")
            _check_user_ref(s_el.get("modifyingUser"), "TextSource@modifyingUser")
            _assert_datetime(s_el.get("creationDateTime"), "TextSource@creationDateTime")
            _assert_datetime(s_el.get("modifiedDateTime"), "TextSource@modifiedDateTime")
            _assert_sequence_order(
                s_el,
                ("Description", "PlainTextSelection", "Coding", "NoteRef"),
                singular={"Description"},
                label="TextSource",
            )
            assert s_el.find(f"{_NS_PREFIX}PlainTextContent") is None, (
                "TextSource with plainTextPath must omit PlainTextContent"
            )
            sguid = _register_guid(s_el.get("guid") or "", "TextSource@guid")
            pt_path = s_el.get("plainTextPath") or ""
            assert pt_path == f"internal://{sguid}.txt", f"Unexpected plainTextPath: {pt_path!r}"
            member_name = f"sources/{sguid}.txt"
            assert member_name in source_payloads, f"Missing ZIP source member {member_name}"
            referenced_members.add(member_name)
            raw = source_payloads[member_name]
            assert not raw.startswith(b"\xef\xbb\xbf"), f"{member_name} must not start with UTF-8 BOM"
            text = raw.decode("utf-8")
            assert "\r" not in text, f"{member_name} canonical text must not contain CR"

            selections: list[ParsedSelection] = []
            for sel_el in s_el.findall(f"{_NS_PREFIX}PlainTextSelection"):
                _assert_attrs(
                    sel_el,
                    required={"guid", "startPosition", "endPosition"},
                    allowed={
                        "guid",
                        "name",
                        "startPosition",
                        "endPosition",
                        "creatingUser",
                        "creationDateTime",
                        "modifyingUser",
                        "modifiedDateTime",
                    },
                    label="PlainTextSelection",
                )
                _check_user_ref(sel_el.get("creatingUser"), "PlainTextSelection@creatingUser")
                _check_user_ref(sel_el.get("modifyingUser"), "PlainTextSelection@modifyingUser")
                _assert_datetime(sel_el.get("creationDateTime"), "PlainTextSelection@creationDateTime")
                _assert_datetime(sel_el.get("modifiedDateTime"), "PlainTextSelection@modifiedDateTime")
                _assert_sequence_order(
                    sel_el,
                    ("Description", "Coding", "NoteRef"),
                    singular={"Description"},
                    label="PlainTextSelection",
                )
                sel_guid = _register_guid(sel_el.get("guid") or "", "PlainTextSelection@guid")
                start = int(sel_el.get("startPosition") or "-1")
                end = int(sel_el.get("endPosition") or "-1")
                assert 0 <= start < end <= len(text), f"Out-of-bounds selection [{start}, {end}) for len={len(text)}"
                sel_desc_el = sel_el.find(f"{_NS_PREFIX}Description")

                codings: list[tuple[str, str]] = []
                for cod_el in sel_el.findall(f"{_NS_PREFIX}Coding"):
                    _assert_attrs(
                        cod_el,
                        required={"guid"},
                        allowed={"guid", "creatingUser", "creationDateTime"},
                        label="Coding",
                    )
                    _check_user_ref(cod_el.get("creatingUser"), "Coding@creatingUser")
                    _assert_datetime(cod_el.get("creationDateTime"), "Coding@creationDateTime")
                    _assert_sequence_order(cod_el, ("CodeRef", "NoteRef"), singular={"CodeRef"}, label="Coding")
                    cod_guid = _register_guid(cod_el.get("guid") or "", "Coding@guid")
                    cr_el = cod_el.find(f"{_NS_PREFIX}CodeRef")
                    assert cr_el is not None, "<Coding> must contain <CodeRef>"
                    _assert_attrs(cr_el, required={"targetGUID"}, allowed={"targetGUID"}, label="CodeRef")
                    assert len(list(cr_el)) == 0
                    code_target = _assert_upper_guid(cr_el.get("targetGUID"), "CodeRef@targetGUID")
                    assert code_target in codes, f"CodeRef references unknown Code {code_target}"
                    codings.append((cod_guid, code_target))

                selections.append(
                    ParsedSelection(
                        guid=sel_guid,
                        start=start,
                        end=end,
                        text=text[start:end],
                        description=None if sel_desc_el is None else (sel_desc_el.text or ""),
                        codings=tuple(codings),
                        note_refs=_collect_note_refs(sel_el, "PlainTextSelection"),
                    )
                )

            s_desc_el = s_el.find(f"{_NS_PREFIX}Description")
            sources[sguid] = ParsedSource(
                guid=sguid,
                name=s_el.get("name") or "",
                plain_text_path=pt_path,
                raw_bytes=raw,
                text=text,
                description=None if s_desc_el is None else (s_desc_el.text or ""),
                selections=tuple(selections),
                note_refs=_collect_note_refs(s_el, "TextSource"),
            )

    assert referenced_members == set(source_payloads), (
        f"Unreferenced ZIP source members: {sorted(set(source_payloads) - referenced_members)}"
    )

    proj_desc_el = root.find(f"{_NS_PREFIX}Description")
    return ParsedQdpx(
        members=members,
        qde_bytes=qde_bytes,
        project_name=root.get("name") or "",
        project_origin=root.get("origin"),
        project_description=None if proj_desc_el is None else (proj_desc_el.text or ""),
        project_note_refs=_collect_note_refs(root, "Project"),
        users=users,
        codes=codes,
        sources=sources,
        notes=notes,
    )


# --- Offline REFI-QDA 1.0 Project.xsd schema validator hook ----------------------------------------------------------


def _resolve_xsd_path() -> Path | None:
    env_path = os.environ.get("ASPICIOQDA_REFI_XSD_PATH")
    if env_path:
        candidate = Path(env_path)
        return candidate if candidate.is_file() else None
    return DEFAULT_XSD if DEFAULT_XSD.is_file() else None


def _resolve_java_executable() -> str | None:
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        for name in ("java.exe", "java"):
            candidate = Path(java_home) / "bin" / name
            if candidate.is_file():
                return str(candidate)
    return shutil.which("java")


_JAXP_VALIDATOR_JAVA = """
import java.io.File;
import java.util.ArrayList;
import java.util.List;
import javax.xml.XMLConstants;
import javax.xml.transform.stream.StreamSource;
import javax.xml.validation.Schema;
import javax.xml.validation.SchemaFactory;
import javax.xml.validation.Validator;
import org.xml.sax.ErrorHandler;
import org.xml.sax.SAXParseException;

public final class OfflineXsdCheck {
    public static void main(String[] args) throws Exception {
        SchemaFactory sf = SchemaFactory.newInstance(XMLConstants.W3C_XML_SCHEMA_NS_URI);
        sf.setProperty(XMLConstants.ACCESS_EXTERNAL_DTD, "");
        sf.setProperty(XMLConstants.ACCESS_EXTERNAL_SCHEMA, "");
        Schema schema = sf.newSchema(new File(args[0]));
        Validator v = schema.newValidator();
        v.setProperty(XMLConstants.ACCESS_EXTERNAL_DTD, "");
        v.setProperty(XMLConstants.ACCESS_EXTERNAL_SCHEMA, "");
        List<String> errors = new ArrayList<>();
        v.setErrorHandler(new ErrorHandler() {
            public void warning(SAXParseException e) { }
            public void error(SAXParseException e) {
                errors.add("ERROR:" + e.getLineNumber() + ":" + e.getMessage());
            }
            public void fatalError(SAXParseException e) {
                errors.add("FATAL:" + e.getLineNumber() + ":" + e.getMessage());
            }
        });
        try {
            v.validate(new StreamSource(new File(args[1])));
        } catch (SAXParseException e) {
            if (errors.isEmpty()) {
                errors.add("FATAL:" + e.getLineNumber() + ":" + e.getMessage());
            }
        }
        for (String err : errors) {
            System.err.println(err);
        }
        System.exit(errors.isEmpty() ? 0 : 1);
    }
}
""".strip()


def validate_qde_against_xsd(qde_bytes: bytes, xsd_path: Path, work_dir: Path) -> tuple[bool, str, str]:
    """Validate ``qde_bytes`` against local ``Project.xsd`` with all external DTD/schema/network access disabled.

    Returns ``(ok, engine_name, stderr_text)``. Uses JDK JAXP when ``java`` is available, or offline .NET
    ``System.Xml.Schema.XmlSchemaSet`` on Windows when ``java`` is not on ``PATH``.
    """
    qde_file = work_dir / "check_project.qde"
    qde_file.write_bytes(qde_bytes)

    java_exe = _resolve_java_executable()
    if java_exe is not None:
        java_src = work_dir / "OfflineXsdCheck.java"
        java_src.write_text(_JAXP_VALIDATOR_JAVA, encoding="utf-8")
        proc = subprocess.run(
            [java_exe, str(java_src), str(xsd_path), str(qde_file)],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode == 0, "jaxp", (proc.stderr or proc.stdout).strip()

    if sys.platform == "win32" and shutil.which("powershell.exe"):
        ps_script = work_dir / "offline_xsd_check.ps1"
        ps_script.write_text(
            "param([string]$XsdPath, [string]$XmlPath)\n"
            "$errors = New-Object System.Collections.Generic.List[string]\n"
            "$schemas = New-Object System.Xml.Schema.XmlSchemaSet\n"
            "$schemas.XmlResolver = $null\n"
            "$xsdSettings = New-Object System.Xml.XmlReaderSettings\n"
            "$xsdSettings.DtdProcessing = [System.Xml.DtdProcessing]::Prohibit\n"
            "$xsdSettings.XmlResolver = $null\n"
            "$xr = [System.Xml.XmlReader]::Create($XsdPath, $xsdSettings)\n"
            "try { [void]$schemas.Add('urn:QDA-XML:project:1.0', $xr) } finally { $xr.Close() }\n"
            "$schemas.Compile()\n"
            "$settings = New-Object System.Xml.XmlReaderSettings\n"
            "$settings.ValidationType = [System.Xml.ValidationType]::Schema\n"
            "$settings.Schemas = $schemas\n"
            "$settings.DtdProcessing = [System.Xml.DtdProcessing]::Prohibit\n"
            "$settings.XmlResolver = $null\n"
            "$settings.add_ValidationEventHandler({\n"
            "    param($sender, $e)\n"
            "    if ($e.Severity -eq [System.Xml.Schema.XmlSeverityType]::Error) {\n"
            "        $errors.Add($e.Message)\n"
            "    }\n"
            "})\n"
            "$reader = [System.Xml.XmlReader]::Create($XmlPath, $settings)\n"
            "try { while ($reader.Read()) {} }\n"
            "catch { $errors.Add($_.Exception.Message) }\n"
            "finally { $reader.Close() }\n"
            'if ($errors.Count -gt 0) { [Console]::Error.WriteLine(($errors -join "`n")); exit 1 }\n'
            "exit 0\n",
            encoding="utf-8",
        )
        proc = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(ps_script),
                str(xsd_path),
                str(qde_file),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode == 0, "dotnet-xmlschemaset", (proc.stderr or proc.stdout).strip()

    pytest.skip("No offline XSD 1.0 engine (java or Windows PowerShell .NET XmlSchemaSet) available")


# --- Helpers ---------------------------------------------------------------------------------------------------------


def _open_new(
    tmp_path: Path,
    name: str = "Proyecto REFI",
    description: str = "Desc proyecto",
    author_name: str = "Investigadora",
) -> tuple[ProjectSession, Path]:
    project_path = tmp_path / "study.aspicio"
    created = ProjectSession.create(project_path, project_name=name, author_name=author_name, description=description)
    assert isinstance(created, SessionOpened)
    return created.session, project_path


def _import_bytes(
    session: ProjectSession, tmp_path: Path, filename: str, raw: bytes, *, name: str | None = None
) -> ImportReport:
    src_dir = tmp_path / "_inputs"
    src_dir.mkdir(exist_ok=True)
    path = src_dir / filename
    path.write_bytes(raw)
    return import_text_document(session, path, name=name)


def _load_quotations_json() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((HARNESS / "quotations.json").read_text(encoding="utf-8"))
    return data


def _raw_fixture(name: str) -> bytes:
    return (HARNESS / "fixtures" / f"{name}.raw").read_bytes()


def _canonical_fixture(name: str) -> bytes:
    return (HARNESS / "fixtures" / f"{name}.canonical.txt").read_bytes()


def _create_quotation_for(
    session: ProjectSession, doc_id: DocumentId, start: int, end: int, *, comment: str = ""
) -> QuotationId:
    return create_quotation(session, doc_id, start, end, comment=comment).quotation_id


# --- Tests -----------------------------------------------------------------------------------------------------------


def test_empty_project_produces_minimal_valid_qdpx_and_xsd(tmp_path: Path) -> None:
    session, _ = _open_new(tmp_path, name="Proyecto vac\u00edo", description="")
    target = tmp_path / "empty.qdpx"
    try:
        summary = export_refi_qda(session, target)
    finally:
        session.close()

    assert isinstance(summary, RefiExportSummary)
    assert summary.size == target.stat().st_size
    assert summary.sha256 == sha256_bytes(target.read_bytes())
    r = summary.report
    assert r == RefiExportReport(
        users=1,
        documents=0,
        quotations=0,
        codes=0,
        codings=0,
        notes=0,
        note_refs=0,
        historical_revisions_omitted=0,
        historical_quotations_skipped=0,
        historical_codings_skipped=0,
        historical_memo_links_skipped=0,
        groups_omitted=0,
        group_memberships_omitted=0,
        attributes_omitted=0,
        attribute_values_omitted=0,
        non_nfc_documents=(),
        split_cluster_quotations=(),
        undetermined_cluster_quotations=(),
        original_bytes_differ_from_canonical=0,
        docx_originals_omitted=0,
    )
    assert not r.has_warnings

    parsed = validate_qdpx_structure(target.read_bytes())
    assert parsed.members == ("project.qde",)
    assert parsed.project_name == "Proyecto vac\u00edo"
    assert parsed.project_origin == REFI_ORIGIN
    assert parsed.project_description is None
    assert len(parsed.users) == 1
    assert parsed.codes == {}
    assert parsed.sources == {}
    assert parsed.notes == {}
    assert parsed.project_note_refs == ()

    xsd = _resolve_xsd_path()
    if xsd is not None:
        ok, _engine, err = validate_qde_against_xsd(parsed.qde_bytes, xsd, tmp_path)
        assert ok, f"Empty project project.qde failed XSD 1.0: {err}"


def test_full_textual_subset_hierarchy_comments_memos_and_xsd_sanity(tmp_path: Path) -> None:
    session, _ = _open_new(tmp_path, name="Estudio \t Completo & <XML>", description="Descripci\u00f3n\ncon salto")
    target = tmp_path / "full.qdpx"
    try:
        doc_a = _import_bytes(
            session, tmp_path, "doc_a.txt", "Primera l\u00ednea\nSegunda l\u00ednea.".encode("utf-8"), name="Doc A"
        ).document_id
        doc_b = _import_bytes(
            session, tmp_path, "doc_b.md", "# T\u00edtulo\nTexto de prueba".encode("utf-8"), name="Doc B"
        ).document_id

        cat = create_code(
            session, "Categor\u00eda ra\u00edz", description="No aplicable", color="#112233", is_codable=False
        )
        child_a = create_code(
            session, "Subc\u00f3digo A", parent_id=cat, description="Desc A", color="#445566", is_codable=True
        )
        child_b = create_code(session, "Subc\u00f3digo B", parent_id=cat, is_codable=True)
        grandchild = create_code(session, "Nieto", parent_id=child_a, color="#abcdef", is_codable=True)

        q1 = _create_quotation_for(session, doc_a, 0, 13, comment="Comentario literal de la cita 1")
        q2 = _create_quotation_for(session, doc_a, 14, 28)
        c1 = apply_code(session, q1, child_a)
        c2 = apply_code(session, q1, grandchild)
        _ = c1, c2

        m_proj = create_memo(session, "Memo proyecto", "Texto del memo de proyecto.\nL\u00ednea 2")
        m_empty = create_memo(session, "Memo vac\u00edo", "")
        m_doc = create_memo(session, "Memo documento", "Nota sobre Doc A")
        m_quo = create_memo(session, "Memo cita", "Nota anal\u00edtica vinculada a q1")
        m_code = create_memo(session, "Memo c\u00f3digo", "Definici\u00f3n ampliada")
        link_memo(session, m_doc, MemoTarget.document(doc_a))
        link_memo(session, m_quo, MemoTarget.quotation(q1))
        link_memo(session, m_code, MemoTarget.code(child_a))

        # Add D7 omitted items: document groups + memberships + typed attributes + values
        g1 = create_document_group(session, "Grupo 1")
        g2 = create_document_group(session, "Grupo 2")
        set_group_members(session, g1, expected_members=(), members=[doc_a, doc_b])
        set_group_members(session, g2, expected_members=(), members=[doc_b])
        a_text = create_attribute(session, "Regi\u00f3n", "text")
        a_bool = create_attribute(session, "Verificado", "boolean")
        set_document_attributes(session, doc_a, expected_values={}, changes={a_text: "Norte", a_bool: "true"})
        set_document_attributes(session, doc_b, expected_values={}, changes={a_text: "Sur"})

        summary = export_refi_qda(session, target)
    finally:
        session.close()

    r = summary.report
    assert (r.users, r.documents, r.quotations, r.codes, r.codings, r.notes, r.note_refs) == (1, 2, 2, 4, 2, 5, 5)
    assert (r.groups_omitted, r.group_memberships_omitted, r.attributes_omitted, r.attribute_values_omitted) == (
        2,
        3,
        2,
        3,
    )
    assert r.has_warnings  # D7 omissions are reported

    parsed = validate_qdpx_structure(target.read_bytes())
    assert parsed.project_name == "Estudio \t Completo & <XML>"
    assert parsed.project_description == "Descripci\u00f3n\ncon salto"
    assert parsed.members == (
        "project.qde",
        f"sources/{doc_a.upper()}.txt",
        f"sources/{doc_b.upper()}.txt",
    )

    # Strict hierarchy, color, description, isCodable, and code NoteRef
    assert parsed.codes[cat.upper()].parent_guid is None
    assert parsed.codes[cat.upper()].is_codable is False
    assert parsed.codes[cat.upper()].color == "#112233"
    assert parsed.codes[cat.upper()].description == "No aplicable"
    assert parsed.codes[child_a.upper()].parent_guid == cat.upper()
    assert parsed.codes[child_a.upper()].is_codable is True
    assert parsed.codes[child_a.upper()].note_refs == (m_code.upper(),)
    assert parsed.codes[child_b.upper()].color is None
    assert parsed.codes[grandchild.upper()].parent_guid == child_a.upper()

    # Strict comment vs memo separation on q1
    src_a = parsed.sources[doc_a.upper()]
    assert src_a.raw_bytes == "Primera l\u00ednea\nSegunda l\u00ednea.".encode("utf-8")
    assert src_a.note_refs == (m_doc.upper(),)
    sel_by_guid = {s.guid: s for s in src_a.selections}
    sel1 = sel_by_guid[q1.upper()]
    assert sel1.text == "Primera l\u00ednea"
    assert sel1.description == "Comentario literal de la cita 1"
    assert sel1.note_refs == (m_quo.upper(),)
    assert {cid for _, cid in sel1.codings} == {child_a.upper(), grandchild.upper()}
    sel2 = sel_by_guid[q2.upper()]
    assert sel2.text == "Segunda l\u00ednea."
    assert sel2.description is None
    assert sel2.codings == ()
    assert sel2.note_refs == ()

    # Unlinked memos are project NoteRefs
    assert parsed.project_note_refs == (m_proj.upper(), m_empty.upper())
    assert parsed.notes[m_proj.upper()].content == "Texto del memo de proyecto.\nL\u00ednea 2"
    assert parsed.notes[m_empty.upper()].content == ""
    assert parsed.notes[m_quo.upper()].content == "Nota anal\u00edtica vinculada a q1"

    # Offline Project.xsd 1.0 schema validation + negative sanity check
    xsd = _resolve_xsd_path()
    assert xsd is not None, "Expected local docs/research-baseline/Project.xsd"
    ok, _engine, err = validate_qde_against_xsd(parsed.qde_bytes, xsd, tmp_path)
    assert ok, f"Full project project.qde failed XSD 1.0: {err}"

    # Negative sanity: illegal guid attribute on <Project> MUST be rejected by the XSD validator!
    bad_qde = parsed.qde_bytes.replace(
        b'<Project xmlns="urn:QDA-XML:project:1.0" ',
        b'<Project xmlns="urn:QDA-XML:project:1.0" guid="00000000-0000-0000-0000-000000000000" ',
        1,
    )
    bad_ok, _, _ = validate_qde_against_xsd(bad_qde, xsd, tmp_path)
    assert not bad_ok, "XSD validator must reject illegal Project@guid attribute"

    # Negative sanity: wrong xs:sequence order (<Notes> before <Sources>) MUST be rejected!
    qde_str = parsed.qde_bytes.decode("utf-8")
    notes_start = qde_str.index("  <Notes>")
    notes_end = qde_str.index("  </Notes>") + len("  </Notes>\n")
    sources_start = qde_str.index("  <Sources>")
    reordered = (
        qde_str[:sources_start]
        + qde_str[notes_start:notes_end]
        + qde_str[sources_start:notes_start]
        + qde_str[notes_end:]
    ).encode("utf-8")
    reordered_ok, _, _ = validate_qde_against_xsd(reordered, xsd, tmp_path)
    assert not reordered_ok, "XSD validator must reject out-of-order <Notes> before <Sources>"


def test_baseline_fixtures_d_c_f12_and_exp006b(tmp_path: Path) -> None:
    data = _load_quotations_json()
    session, _ = _open_new(tmp_path, name="Baseline REFI")
    target = tmp_path / "baseline.qdpx"
    doc_ids: dict[str, DocumentId] = {}
    quo_ids: dict[str, QuotationId] = {}
    expected_non_nfc: list[DocumentId] = []
    try:
        fixture_names = [
            "Interview_D_unicode",
            "Interview_C_crlf",
            "F12_Interview_Q_graphemes",
            *(f"X06b_EXP006b_V{i}" for i in range(1, 12)),
            "GEN_edge_cases",
        ]
        for fname in fixture_names:
            raw = _raw_fixture(fname)
            imported = _import_bytes(session, tmp_path, f"{fname}.txt", raw, name=fname)
            doc_ids[fname] = imported.document_id
            if not imported.nfc_stable:
                expected_non_nfc.append(imported.document_id)

        code_id = create_code(session, "Cita de l\u00ednea base")
        for q in data["quotations"]:
            fname = q["fixture"]
            if fname not in doc_ids:
                continue
            qid = _create_quotation_for(session, doc_ids[fname], q["start_cp"], q["end_cp"])
            apply_code(session, qid, code_id)
            quo_ids[q["id"]] = qid

        summary = export_refi_qda(session, target)
    finally:
        session.close()

    parsed = validate_qdpx_structure(target.read_bytes())
    r = summary.report

    # Exact canonical bytes (no BOM, no appended LF) for every fixture including Interview_C_crlf and GEN_edge_cases
    for fname, did in doc_ids.items():
        assert parsed.sources[did.upper()].raw_bytes == _canonical_fixture(fname), fname

    # original_bytes_differ_from_canonical: Interview_C_crlf (CRLF) + GEN_edge_cases (BOM + mixed EOL) = 2
    assert r.original_bytes_differ_from_canonical == 2

    # non_nfc_documents matches stored nfc_stable=False (EXP006b non-NFC docs + F12 + GEN_edge_cases etc.)
    assert r.non_nfc_documents == tuple(expected_non_nfc)
    assert len(r.non_nfc_documents) >= 1
    # Interview_D_unicode and Interview_C_crlf are NFC-stable
    assert doc_ids["Interview_D_unicode"] not in r.non_nfc_documents
    assert doc_ids["Interview_C_crlf"] not in r.non_nfc_documents

    # F12 grapheme split: S1 (65-69) and S2 (93-94) flagged; S3 (99-118) NOT flagged!
    s1_id = quo_ids["F12_Interview_Q_graphemes:S1 ends between e and combining accent"]
    s2_id = quo_ids["F12_Interview_Q_graphemes:S2 first code point of ZWJ sequence"]
    s3_id = quo_ids["F12_Interview_Q_graphemes:S3 control"]
    assert s1_id in r.split_cluster_quotations
    assert s2_id in r.split_cluster_quotations
    assert s3_id not in r.split_cluster_quotations
    assert r.undetermined_cluster_quotations == ()

    # Every recorded quotation (D1, D2, C1, C2, S1-S3, V1-V11, GEN_edge_cases) has exact text[start:end] == expected
    sel_by_guid = {sel.guid: sel for src in parsed.sources.values() for sel in src.selections}
    for q in data["quotations"]:
        qid_opt = quo_ids.get(q["id"])
        if qid_opt is None:
            continue
        sel = sel_by_guid[qid_opt.upper()]
        assert (sel.start, sel.end) == (q["start_cp"], q["end_cp"]), q["id"]
        assert sel.text == q["text"], q["id"]

    # Validate baseline package against official Project.xsd 1.0
    xsd = _resolve_xsd_path()
    assert xsd is not None
    ok, _engine, err = validate_qde_against_xsd(parsed.qde_bytes, xsd, tmp_path)
    assert ok, f"Baseline fixtures project.qde failed XSD 1.0: {err}"


def test_stored_nfc_stable_flag_is_preserved_never_recomputed(tmp_path: Path) -> None:
    """UNICODE_CONTRACT §2a: stored nfc_stable is historical and kept as-is on export."""
    session, project_path = _open_new(tmp_path)
    try:
        doc_id = _import_bytes(session, tmp_path, "ascii.txt", b"Pure ASCII text", name="ASCII").document_id
    finally:
        session.close()

    # Flip stored nfc_stable from 1 to 0 directly in SQLite (simulating an older Unicode DB decision)
    with sqlite3.connect(project_path) as conn:
        conn.execute("UPDATE source_revision SET nfc_stable = 0 WHERE document_id = ?", (doc_id,))

    opened = ProjectSession.open(project_path)
    assert isinstance(opened, SessionOpened)
    try:
        summary = export_refi_qda(opened.session, tmp_path / "nfc_preserved.qdpx")
    finally:
        opened.session.close()

    assert summary.report.non_nfc_documents == (doc_id,)


def test_historical_revisions_quotations_codings_and_memo_links_skipped_and_reported(tmp_path: Path) -> None:
    session, project_path = _open_new(tmp_path)
    try:
        doc_id = _import_bytes(session, tmp_path, "evolving.txt", b"Alpha Beta Gamma", name="Doc Evolving").document_id
        code_a = create_code(session, "Code A")
        code_b = create_code(session, "Code B")
        q_old = _create_quotation_for(session, doc_id, 0, 5)  # "Alpha" on seq=1
        apply_code(session, q_old, code_a)
        apply_code(session, q_old, code_b)
        m_hist_only = create_memo(session, "Memo sobre cita antigua", "Solo vinculada a rev 1")
        link_memo(session, m_hist_only, MemoTarget.quotation(q_old))
        m_mixed = create_memo(session, "Memo mixto", "Vinculado a doc y cita antigua")
        link_memo(session, m_mixed, MemoTarget.document(doc_id))
        link_memo(session, m_mixed, MemoTarget.quotation(q_old))
    finally:
        session.close()

    # Append revision seq=2 (immutable history) directly in SQLite with valid hashes
    rev2_id = RevisionId(new_id())
    rev2_text = "Completely Revised Content"
    rev2_bytes = rev2_text.encode("utf-8")
    with sqlite3.connect(project_path) as conn:
        conn.execute(
            "INSERT INTO source_revision ("
            "id, document_id, seq, original_bytes, original_sha256, original_filename, source_format,"
            " extractor_version, encoding, had_bom, eol_style, text, text_sha256, cp_length, nfc_stable, created_at"
            ") VALUES (?, ?, 2, ?, ?, 'evolving_v2.txt', 'txt', NULL, 'utf-8', 0, 'none', ?, ?, ?, 1,"
            " '2026-12-06T12:00:00.000Z')",
            (
                rev2_id,
                doc_id,
                rev2_bytes,
                sha256_bytes(rev2_bytes),
                rev2_text,
                sha256_text(rev2_text),
                len(rev2_text),
            ),
        )

    opened = ProjectSession.open(project_path)
    assert isinstance(opened, SessionOpened)
    target = tmp_path / "historical.qdpx"
    try:
        q_curr = _create_quotation_for(opened.session, doc_id, 0, 10)  # "Completely" on seq=2
        apply_code(opened.session, q_curr, code_a)
        summary = export_refi_qda(opened.session, target)
    finally:
        opened.session.close()

    r = summary.report
    assert r.documents == 1
    assert r.quotations == 1
    assert r.codings == 1
    assert r.notes == 2
    assert r.note_refs == 1  # only m_mixed -> doc_id; neither memo becomes a project NoteRef!
    assert r.historical_revisions_omitted == 1
    assert r.historical_quotations_skipped == 1
    assert r.historical_codings_skipped == 2
    assert r.historical_memo_links_skipped == 2

    parsed = validate_qdpx_structure(target.read_bytes())
    src = parsed.sources[doc_id.upper()]
    assert src.text == rev2_text
    assert [s.guid for s in src.selections] == [q_curr.upper()]
    assert parsed.project_note_refs == ()
    assert src.note_refs == (m_mixed.upper(),)
    assert set(parsed.notes) == {m_hist_only.upper(), m_mixed.upper()}


def test_docx_originals_omitted_count(tmp_path: Path) -> None:
    session, project_path = _open_new(tmp_path)
    try:
        doc_id = _import_bytes(session, tmp_path, "sample.txt", b"Extracted body", name="Docx Sample").document_id
    finally:
        session.close()

    with sqlite3.connect(project_path) as conn:
        conn.execute(
            "UPDATE source_revision SET source_format = 'docx', extractor_version = 'synthetic/1.0'"
            " WHERE document_id = ?",
            (doc_id,),
        )

    opened = ProjectSession.open(project_path)
    assert isinstance(opened, SessionOpened)
    try:
        summary = export_refi_qda(opened.session, tmp_path / "docx_report.qdpx")
    finally:
        opened.session.close()

    assert summary.report.docx_originals_omitted == 1
    parsed = validate_qdpx_structure((tmp_path / "docx_report.qdpx").read_bytes())
    assert parsed.sources[doc_id.upper()].text == "Extracted body"


@pytest.mark.parametrize(
    ("bad_char", "expected_cp"),
    [
        ("\x01", 0x0001),
        ("\x08", 0x0008),
        ("\x0b", 0x000B),
        ("\x0c", 0x000C),
        ("\x1f", 0x001F),
        ("\ufffe", 0xFFFE),
        ("\uffff", 0xFFFF),
    ],
)
def test_d10_xml_disallowed_control_chars_fail_closed_in_qde(tmp_path: Path, bad_char: str, expected_cp: int) -> None:
    """D10: any XML 1.0 disallowed character serialized into project.qde fails closed with UnsupportedContent."""
    sentinel = f"CONFIDENTIAL_{bad_char}_SECRET"
    session, _ = _open_new(tmp_path)
    target = tmp_path / "refused.qdpx"
    try:
        memo_id = create_memo(session, "Memo valido", sentinel)
        with pytest.raises(UnsupportedContent) as exc_info:
            export_refi_qda(session, target)
    finally:
        session.close()

    err = exc_info.value
    assert err.code is ErrorCode.INVALID_TEXT_VALUE
    assert err.entity_ids == (memo_id,)
    assert err.detail["entity"] == "memo"
    assert err.detail["field"] == "body"
    assert err.detail["reason"] == "xml_disallowed_char"
    assert err.detail["codepoint"] == expected_cp
    assert "CONFIDENTIAL" not in str(err) and "SECRET" not in str(err)
    assert not target.exists()
    assert not list(tmp_path.glob("*.partial"))


def test_d10_disallowed_xml_chars_in_source_text_preserved_bit_for_bit(tmp_path: Path) -> None:
    """D10: sources/<GUID>.txt stores raw canonical UTF-8 untouched by XML 1.0 control-char rules."""
    raw_text = "Line1\x0cFormFeed\x0bVerticalTab\x1fUnitSep\ufffeNonChar\uffffEnd"
    raw_bytes = raw_text.encode("utf-8")
    session, _ = _open_new(tmp_path)
    target = tmp_path / "controls_in_source.qdpx"
    try:
        doc_id = _import_bytes(session, tmp_path, "controls.txt", raw_bytes, name="Doc Controls").document_id
        q_id = _create_quotation_for(session, doc_id, 5, 14)  # "\x0cFormFeed"
        summary = export_refi_qda(session, target)
    finally:
        session.close()

    assert summary.report.documents == 1
    assert summary.report.quotations == 1
    parsed = validate_qdpx_structure(target.read_bytes())
    src = parsed.sources[doc_id.upper()]
    assert src.raw_bytes == raw_bytes
    assert src.selections[0].guid == q_id.upper()
    assert src.selections[0].text == "\x0cFormFeed"

    xsd = _resolve_xsd_path()
    assert xsd is not None
    ok, _engine, err = validate_qde_against_xsd(parsed.qde_bytes, xsd, tmp_path)
    assert ok, f"project.qde with control chars in source file failed XSD 1.0: {err}"


def test_d10_xml_disallowed_checks_every_xml_serialized_field(tmp_path: Path) -> None:
    """Verify D10 catches XML 1.0 disallowed characters across project, author, doc, code, comment, and memo fields."""
    cases = [
        ("project_info", "name"),
        ("project_info", "description"),
        ("author", "display_name"),
        ("document", "name"),
        ("document", "description"),
        ("code", "name"),
        ("code", "description"),
        ("quotation", "comment"),
        ("memo", "title"),
    ]
    for entity, field in cases:
        case_dir = tmp_path / f"{entity}_{field}"
        case_dir.mkdir()
        session, project_path = _open_new(case_dir)
        try:
            doc_id = _import_bytes(session, case_dir, "d.txt", b"Hello world", name="Doc").document_id
            code_id = create_code(session, "Code", description="Desc")
            quo_id = _create_quotation_for(session, doc_id, 0, 5)
            memo_id = create_memo(session, "Title", "Body")
            store, _ = session_store(session)
            with store.read() as read:
                proj_id = repo.get_project_info(read).id
                author_id = repo.list_authors(read)[0].id
        finally:
            session.close()

        expected_id = {
            "project_info": proj_id,
            "author": author_id,
            "document": doc_id,
            "code": code_id,
            "quotation": quo_id,
            "memo": memo_id,
        }[entity]

        with sqlite3.connect(project_path) as conn:
            conn.execute(f"UPDATE {entity} SET {field} = ? WHERE id = ?", ("bad\x0cvalue", expected_id))

        opened = ProjectSession.open(project_path)
        assert isinstance(opened, SessionOpened)
        try:
            with pytest.raises(UnsupportedContent) as exc_info:
                export_refi_qda(opened.session, case_dir / "out.qdpx")
        finally:
            opened.session.close()

        assert exc_info.value.entity_ids == (expected_id,)
        assert exc_info.value.detail["entity"] == entity
        assert exc_info.value.detail["field"] == field
        assert exc_info.value.detail["reason"] == "xml_disallowed_char"
        assert exc_info.value.detail["codepoint"] == 0x0C


def test_grapheme_fallback_and_undetermined_cluster_quotations(tmp_path: Path) -> None:
    """Long non-ASCII run (> LOCATE_CAP) falls back to GraphemeBoundaries, or reports undetermined without guessing."""
    # 1200 base 'e' + U+0301 pairs (2400 code points, zero SAFE ASCII chars so locate() hits LOCATE_CAP=1024).
    text = "\u00e9\u0301" * 1200  # each cluster is 2 code points: U+00E9 + U+0301
    session, _ = _open_new(tmp_path)
    try:
        doc_id = _import_bytes(session, tmp_path, "long_marks.txt", text.encode("utf-8"), name="Long Marks").document_id
        # Clean cluster boundaries deep inside the run (past LOCATE_CAP = 1024)
        q_clean = _create_quotation_for(session, doc_id, 2200, 2210)
        # Split boundary deep inside the run (2201 splits cluster [2200, 2202))
        q_split = _create_quotation_for(session, doc_id, 2201, 2210)

        # 1. Default fallback cap (200_000): GraphemeBoundaries resolves both exactly!
        snap_exact = refi_export_snapshot(session)
        pkg_exact = render_refi_qdpx(snap_exact)
        assert pkg_exact.report.split_cluster_quotations == (q_split,)
        assert pkg_exact.report.undetermined_cluster_quotations == ()

        # 2. Tight fallback cap (smaller than len(text)=2400): neither boundary is guessed!
        snap_undet = refi_export_snapshot(session, grapheme_fallback_max_cp=100)
        pkg_undet = render_refi_qdpx(snap_undet)
        assert pkg_undet.report.split_cluster_quotations == ()
        assert pkg_undet.report.undetermined_cluster_quotations == (q_clean, q_split)
        assert pkg_undet.report.has_warnings
    finally:
        session.close()


def test_damaged_code_hierarchy_cycle_fails_closed(tmp_path: Path) -> None:
    session, project_path = _open_new(tmp_path)
    try:
        c1 = create_code(session, "Uno")
        c2 = create_code(session, "Dos", parent_id=c1)
    finally:
        session.close()

    with sqlite3.connect(project_path) as conn:
        conn.execute("UPDATE code SET parent_id = ? WHERE id = ?", (c2, c1))

    opened = ProjectSession.open(project_path)
    assert isinstance(opened, SessionOpened)
    target = tmp_path / "cycle.qdpx"
    try:
        with pytest.raises(IntegrityError) as exc_info:
            export_refi_qda(opened.session, target)
    finally:
        opened.session.close()

    assert exc_info.value.code is ErrorCode.INVALID_STORED_RECORD
    assert exc_info.value.detail.get("reason") == "code_hierarchy"
    assert not target.exists()


def test_tampered_snapshot_and_tampered_revision_fail_closed(tmp_path: Path) -> None:
    # 1. Tampered quotation text_snapshot (same length, different characters)
    dir1 = tmp_path / "snap"
    dir1.mkdir()
    session, project_path = _open_new(dir1)
    try:
        doc_id = _import_bytes(session, dir1, "d.txt", b"Hello world", name="Doc").document_id
        q_id = _create_quotation_for(session, doc_id, 0, 5)
    finally:
        session.close()

    with sqlite3.connect(project_path) as conn:
        conn.execute("UPDATE quotation SET text_snapshot = 'XXXXX' WHERE id = ?", (q_id,))

    opened = ProjectSession.open(project_path)
    assert isinstance(opened, SessionOpened)
    try:
        with pytest.raises(IntegrityError) as exc_info:
            export_refi_qda(opened.session, dir1 / "out.qdpx")
    finally:
        opened.session.close()
    assert exc_info.value.code is ErrorCode.SNAPSHOT_MISMATCH
    assert exc_info.value.entity_ids == (q_id,)

    # 2. Tampered revision text (digest mismatch caught fail-closed)
    dir2 = tmp_path / "rev"
    dir2.mkdir()
    session2, project_path2 = _open_new(dir2)
    try:
        _import_bytes(session2, dir2, "d.txt", b"Hello world", name="Doc")
    finally:
        session2.close()

    with sqlite3.connect(project_path2) as conn:
        conn.execute("UPDATE source_revision SET text = 'Jello world'")

    opened2 = ProjectSession.open(project_path2)
    assert isinstance(opened2, SessionOpened)
    try:
        with pytest.raises(IntegrityError) as exc_info2:
            export_refi_qda(opened2.session, dir2 / "out.qdpx")
    finally:
        opened2.session.close()
    assert exc_info2.value.code is ErrorCode.INVALID_STORED_RECORD


def test_publication_guards_suffix_overwrite_backups_recovery_reopen_and_single_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, project_path = _open_new(tmp_path)
    try:
        doc_id = _import_bytes(session, tmp_path, "d.txt", b"Texto de prueba", name="Doc 1").document_id
        code_id = create_code(session, "Tema")
        q_id = _create_quotation_for(session, doc_id, 0, 5)
        apply_code(session, q_id, code_id)

        # Wrong suffix refused
        with pytest.raises(ValidationError) as exc_suf:
            export_refi_qda(session, tmp_path / "wrong.zip")
        assert exc_suf.value.code is ErrorCode.INVALID_FILE_NAME

        # Existing file refused without overwriting
        existing = tmp_path / "exists.qdpx"
        existing.write_bytes(b"sentinel-bytes")
        with pytest.raises(StorageError) as exc_exists:
            export_refi_qda(session, existing)
        assert exc_exists.value.code is ErrorCode.ALREADY_EXISTS
        assert existing.read_bytes() == b"sentinel-bytes"

        # Backup and recovery folders refused
        backup_dir = project_path.with_name(f"{project_path.name}.backups")
        backup_dir.mkdir(exist_ok=True)
        with pytest.raises(ValidationError) as exc_bak:
            export_refi_qda(session, backup_dir / "nope.qdpx")
        assert exc_bak.value.code is ErrorCode.INVALID_FILE_NAME
        assert exc_bak.value.detail.get("reason") == "inside_project_folders"

        recovery_dir = project_path.with_name(f"{project_path.name}.recovery")
        recovery_dir.mkdir(exist_ok=True)
        with pytest.raises(ValidationError) as exc_rec:
            export_refi_qda(session, recovery_dir / "nope.qdpx")
        assert exc_rec.value.code is ErrorCode.INVALID_FILE_NAME
        assert exc_rec.value.detail.get("reason") == "inside_project_folders"

        # Single-read-transaction spy
        store, _ = session_store(session)
        store_cls = type(store)
        reads = 0
        writes = 0
        orig_read = store_cls.read
        orig_tx = store_cls.transaction

        def spy_read(self: Any) -> Any:
            nonlocal reads
            if self is store:
                reads += 1
            return orig_read(self)

        def spy_tx(self: Any) -> Any:
            nonlocal writes
            if self is store:
                writes += 1
            return orig_tx(self)

        monkeypatch.setattr(store_cls, "read", spy_read)
        monkeypatch.setattr(store_cls, "transaction", spy_tx)
        try:
            first_path = tmp_path / "first.qdpx"
            first_summary = export_refi_qda(session, first_path)
        finally:
            monkeypatch.undo()
        assert reads == 1 and writes == 0
    finally:
        session.close()

    # Reopen byte-equality
    opened = ProjectSession.open(project_path)
    assert isinstance(opened, SessionOpened)
    second_path = tmp_path / "second.qdpx"
    try:
        second_summary = export_refi_qda(opened.session, second_path)
    finally:
        opened.session.close()

    assert first_path.read_bytes() == second_path.read_bytes()
    assert first_summary == second_summary
    assert first_summary.sha256 == hashlib.sha256(first_path.read_bytes()).hexdigest()


def test_report_and_summary_are_strictly_content_free(tmp_path: Path) -> None:
    sentinels = [
        "PROJ_SENTINEL_ALPHA",
        "PROJ_DESC_BETA",
        "AUTHOR_GAMMA",
        "DOC_NAME_DELTA",
        "CORPUS_TEXT_EPSILON",
        "CODE_NAME_ZETA",
        "CODE_DESC_ETA",
        "COMMENT_THETA",
        "MEMO_TITLE_IOTA",
        "MEMO_BODY_KAPPA",
        "EXPORT_PATH_LAMBDA",
    ]
    session, _ = _open_new(
        tmp_path,
        name="PROJ_SENTINEL_ALPHA",
        author_name="AUTHOR_GAMMA",
        description="PROJ_DESC_BETA",
    )
    target = tmp_path / "EXPORT_PATH_LAMBDA.qdpx"
    try:
        doc_id = _import_bytes(
            session, tmp_path, "secret.txt", b"CORPUS_TEXT_EPSILON\r\n", name="DOC_NAME_DELTA"
        ).document_id
        code_id = create_code(session, "CODE_NAME_ZETA", description="CODE_DESC_ETA")
        q_id = _create_quotation_for(session, doc_id, 0, 19, comment="COMMENT_THETA")
        apply_code(session, q_id, code_id)
        m_id = create_memo(session, "MEMO_TITLE_IOTA", "MEMO_BODY_KAPPA")
        link_memo(session, m_id, MemoTarget.quotation(q_id))

        summary = export_refi_qda(session, target)
    finally:
        session.close()

    rendered_summary = f"{summary!r} {summary} {summary.report!r} {summary.report}"
    for token in sentinels:
        assert token not in rendered_summary, f"Leaked sentinel {token!r} into RefiExportSummary/Report"
    assert str(tmp_path) not in rendered_summary
    assert str(target) not in rendered_summary
