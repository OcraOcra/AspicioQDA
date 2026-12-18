"""A9.1a baseline goldens: full DTO outputs of ``filter_documents`` and ``retrieve_by_code`` (synthetic world).

Purpose (Stage A9.1a): freeze what the code did **before** the shared document-filter reader was extracted, so the
refactor can be compared field for field. The expected values in ``tests/app/golden/a9_1a_baseline.json`` were produced
by this module against the untouched Stage A7.6 code (commit recorded in the file) and are never regenerated to make a
test pass: a difference is a behaviour change and must be investigated.

Determinism. Every id is a random UUID, so ids never appear in the golden: each one is replaced by a stable label
(``doc:Uno``, ``q:a``, ``code:Raiz/Hijo A``, ...). Timestamps are not part of any captured DTO. Two quotations with
the same range are ordered by id (a documented rule); because ids are random, the golden lists such a tied run in
label order and the builder **asserts** that the real order was ascending by id. DTOs are walked generically (every
dataclass field), not hand-picked, so a field added later changes the golden.

Synthetic data only (ASCII source; other characters are built with ``chr``). No network, no real research content.

Usage::

    python -I tools/a91a_golden.py capture --scratch <empty folder> --out <file.json> --commit <hash>
"""

import argparse
import hashlib
import json
import sqlite3
import sys
import time
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from enum import Enum
from functools import partial
from pathlib import Path
from typing import Any, Final

from aspicioqda.app.attributes import create_attribute, document_attributes, set_document_attributes
from aspicioqda.app.commands import apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.document_filters import document_filter_options, filter_documents, include_selected
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.queries import QuotationView, coded_quotations, list_authors, list_documents
from aspicioqda.app.retrieval import retrieve_by_code
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.errors import AppError
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, DocumentId, QuotationId, new_id
from aspicioqda.domain.records import parse_timestamp

SCHEMA: Final = "a9-1a-golden/1"

ASTRAL: Final = chr(0x1F600)
ZWJ_SEQUENCE: Final = chr(0x1F469) + chr(0x200D) + chr(0x1F4BB)
ACUTE: Final = chr(0x301)
NBSP: Final = chr(0xA0)
EDUCATION: Final = "Educaci" + chr(0xF3) + "n"  # precomposed (NFC)
EDUCATION_NFD: Final = unicodedata.normalize("NFD", EDUCATION)
TWENTY_EIGHT: Final = "1234567890123456789012345678"
NEIGHBOUR: Final = "1234567890123456789012345679"

TEXT_ONE: Final = f"Uno {ASTRAL} dos\ncafe{ACUTE} tres {ZWJ_SEQUENCE} fin\nsiete ocho nueve diez once doce\n"
TEXT_TWO: Final = "dos uno tres cuatro cinco seis\n"
TEXT_THREE: Final = f"Tres {ASTRAL}{ASTRAL} cafe{ACUTE} fin\nuna linea mas\n"

#: Documents in import order: (name, text).
DOCUMENTS: Final = (
    ("Uno", TEXT_ONE),
    ("Dos", TEXT_TWO),
    ("Tres", TEXT_THREE),
    ("Cuatro", "Cuatro sin codigos\n"),
    ("Cinco", f"Cinco {ZWJ_SEQUENCE} y {ASTRAL}\n"),
    ("Seis", "Seis\n"),
)

#: Codes in creation order: (key, name, parent key or None, codable). The label of a code is its name path.
CODES: Final = (
    ("Raiz", "Raiz", None, True),
    ("A", "Hijo A", "Raiz", True),
    ("N", "Nieto", "A", True),
    ("B", "Hijo B", "Raiz", True),
    ("I1", "Igual", "Raiz", True),
    ("K", "Categoria", None, False),
    ("I2", "Igual", "K", True),
    ("KN", "Nieta", "K", True),
    ("S", "Solo", None, True),
)

_CAFE = TEXT_ONE.index("cafe")
_ASTRAL = TEXT_ONE.index(ASTRAL)
_ZWJ = TEXT_ONE.index(ZWJ_SEQUENCE)
_SIETE = TEXT_ONE.index("siete")
_NUEVE = TEXT_ONE.index("nueve")
_DIEZ = TEXT_ONE.index("diez")
_TRES_TWO = TEXT_TWO.index("tres")
_CAFE_THREE = TEXT_THREE.index("cafe")

#: Quotations in creation order: (key, document, start, end), code-point ranges.
SPANS: Final = (
    ("a", "Uno", 0, 3),
    ("b", "Uno", _ASTRAL, _ASTRAL + 1),  # one astral character
    ("c", "Uno", TEXT_ONE.index("dos"), TEXT_ONE.index("dos") + 3),
    ("d", "Uno", _CAFE, _CAFE + 5),  # "cafe" + combining acute
    ("e", "Uno", _CAFE, _CAFE + 4),  # ends between "e" and its acute: a split cluster, stored exactly
    ("f", "Uno", _ZWJ, _ZWJ + 1),  # first code point of a ZWJ sequence
    ("g", "Uno", _SIETE, _SIETE + 10),
    ("h", "Uno", _NUEVE, _NUEVE + 5),
    ("i", "Uno", _DIEZ, _DIEZ + 4),  # never coded
    ("j", "Dos", 0, 7),
    ("k", "Dos", 0, 7),  # the same range as j: ordered by id (see the module docstring)
    ("l", "Dos", _TRES_TWO, _TRES_TWO + 4),
    ("m", "Tres", 5, 7),  # two astral characters
    ("n", "Tres", _CAFE_THREE, _CAFE_THREE + 5),
    ("o", "Cinco", 0, 5),
)

#: Codings in creation order: quotation key -> code keys (several matching codings on one quotation are covered).
CODINGS: Final = (
    ("a", ("Raiz", "N")),  # the parent and a grandchild
    ("b", ("A", "B")),  # two descendants of Raiz, none of Raiz itself
    ("c", ("N",)),
    ("d", ("Raiz", "S")),  # one matching and one unrelated coding
    ("e", ("I1", "S")),
    ("f", ("I2",)),
    ("g", ("KN",)),
    ("h", ("A",)),
    ("j", ("B",)),
    ("k", ("Raiz",)),
    ("l", ("A", "N")),
    ("m", ("Raiz", "B")),
    ("n", ("S",)),
    ("o", ("A", "I2")),
)

#: Groups: (name, member documents). "Sin miembros" is an empty group.
GROUPS: Final = (
    ("Municipio A", ("Uno", "Dos", "Tres")),
    ("Municipio B", ("Tres", "Cuatro")),
    ("Sin miembros", ()),
)

#: Attributes: (name, type, {document: canonical value}). Documents not listed have no value (no row).
ATTRIBUTES: Final = (
    (
        "Sector",
        AttributeType.TEXT,
        {"Uno": EDUCATION, "Dos": EDUCATION_NFD, "Tres": "Salud", "Cinco": "Salud", "Seis": "Salud" + NBSP},
    ),
    ("Cifra", AttributeType.NUMBER, {"Uno": "3.5", "Dos": TWENTY_EIGHT, "Tres": "-0.25"}),
    ("Fecha", AttributeType.DATE, {"Uno": "2026-11-07", "Dos": "2026-11-07", "Tres": "2026-02-28"}),
    ("Activo", AttributeType.BOOLEAN, {"Uno": "true", "Dos": "false", "Tres": "true"}),
)

type Conditions = dict[str, tuple[tuple[str, ...], bool]]

#: Valid filters: (case name, group names, attribute name -> (values, include "Sin valor")).
FILTER_CASES: Final[tuple[tuple[str, tuple[str, ...], Conditions], ...]] = (
    ("empty", (), {}),
    ("group_a", ("Municipio A",), {}),
    ("group_b", ("Municipio B",), {}),
    ("group_empty", ("Sin miembros",), {}),
    ("groups_a_or_b_tres_once", ("Municipio A", "Municipio B"), {}),
    ("sector_nfc", (), {"Sector": ((EDUCATION,), False)}),
    ("sector_nfd", (), {"Sector": ((EDUCATION_NFD,), False)}),
    ("sector_nfc_or_nfd", (), {"Sector": ((EDUCATION, EDUCATION_NFD), False)}),
    ("sector_salud", (), {"Sector": (("Salud",), False)}),
    ("sector_salud_nbsp", (), {"Sector": (("Salud" + NBSP,), False)}),
    ("sector_lowercase_matches_nothing", (), {"Sector": (("salud",), False)}),
    ("sector_without_accent_matches_nothing", (), {"Sector": (("Educacion",), False)}),
    ("sector_missing_only", (), {"Sector": ((), True)}),
    ("sector_salud_or_missing", (), {"Sector": (("Salud",), True)}),
    ("cifra_28_digits_exact", (), {"Cifra": ((TWENTY_EIGHT,), False)}),
    ("cifra_neighbour_matches_nothing", (), {"Cifra": ((NEIGHBOUR,), False)}),
    ("cifra_decimal", (), {"Cifra": (("3.5",), False)}),
    ("cifra_missing", (), {"Cifra": ((), True)}),
    ("fecha_shared", (), {"Fecha": (("2026-11-07",), False)}),
    ("fecha_or_missing", (), {"Fecha": (("2026-02-28",), True)}),
    ("activo_true", (), {"Activo": (("true",), False)}),
    ("activo_false_is_not_missing", (), {"Activo": (("false",), False)}),
    ("activo_missing", (), {"Activo": ((), True)}),
    ("activo_true_or_false", (), {"Activo": (("true", "false"), False)}),
    ("group_a_and_salud", ("Municipio A",), {"Sector": (("Salud",), False)}),
    ("groups_a_b_and_sector_missing", ("Municipio A", "Municipio B"), {"Sector": ((), True)}),
    ("salud_and_true", (), {"Sector": (("Salud",), False), "Activo": (("true",), False)}),
    ("salud_and_fecha_shared", (), {"Sector": (("Salud",), False), "Fecha": (("2026-11-07",), False)}),
    (
        "four_conditions_and_group",
        ("Municipio B",),
        {
            "Activo": (("true",), False),
            "Fecha": (("2026-02-28",), False),
            "Cifra": (("-0.25",), False),
            "Sector": (("Salud",), False),
        },
    ),
    ("empty_group_and_missing_sector", ("Sin miembros",), {"Sector": ((), True)}),
)

#: A selected value that nobody holds: valid, matches nothing (used for ``include_selected`` too).
VANISHED: Final[tuple[str, tuple[str, ...], Conditions]] = (
    "vanished_value",
    (),
    {"Sector": (("Valor que nadie tiene",), False)},
)


class GoldenError(Exception):
    """The synthetic world did not have the shape the golden requires (never a product behaviour)."""


def canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def inputs_spec() -> dict[str, object]:
    """Every deterministic input of the golden, as plain data (its hash goes into the file)."""
    cases = [*FILTER_CASES, VANISHED]
    return {
        "documents": [[name, text] for name, text in DOCUMENTS],
        "codes": [list(row) for row in CODES],
        "spans": [list(row) for row in SPANS],
        "codings": [[key, list(codes)] for key, codes in CODINGS],
        "groups": [[name, list(members)] for name, members in GROUPS],
        "attributes": [[name, str(kind), values] for name, kind, values in ATTRIBUTES],
        "filter_cases": [
            [name, list(groups), {a: [list(v), m] for a, (v, m) in conds.items()}] for name, groups, conds in cases
        ],
    }


@dataclass
class World:
    """The built project plus the labels that replace its random ids."""

    session: ProjectSession
    path: Path
    labels: dict[str, str] = field(default_factory=dict)
    documents: dict[str, DocumentId] = field(default_factory=dict)
    codes: dict[str, CodeId] = field(default_factory=dict)
    quotations: dict[str, QuotationId] = field(default_factory=dict)
    groups: dict[str, DocumentGroupId] = field(default_factory=dict)
    attributes: dict[str, AttributeId] = field(default_factory=dict)

    def close(self) -> None:
        self.session.close()

    def settle(self) -> None:
        """Timestamps keep milliseconds only and lists are ordered by (creation time, id): never create two entities
        in the same millisecond, so the order never depends on a random id."""
        time.sleep(0.003)

    def label(self, identifier: str, label: str) -> None:
        if identifier in self.labels:
            raise GoldenError("an id was labelled twice")
        self.labels[identifier] = label

    def walk(self, value: object) -> Any:
        """A JSON-ready copy of ``value``: dataclasses by field, enums by value, ids by label, sets sorted."""
        if is_dataclass(value) and not isinstance(value, type):
            out: dict[str, Any] = {"__type__": type(value).__name__}
            for item in fields(value):
                if isinstance(value, QuotationView) and item.name == "modified_at":
                    # Stage A8.2 added ``modified_at`` to QuotationView for optimistic concurrency in
                    # ``edit_quotation_comment``; timestamps are never part of the pinned A9.1a golden.
                    parse_timestamp(value.modified_at, field="modified_at")
                    continue
                if isinstance(value, QuotationView) and item.name in ("document_number", "quotation_number"):
                    # Issue #11: deterministic display numbers derived from existing order; never stored and not part
                    # of the pinned A9.1a golden (keeps every pinned hash unchanged).
                    continue
                out[item.name] = self.walk(getattr(value, item.name))
            if isinstance(value, DocumentFilter):
                # Conditions are ordered by attribute id (a domain rule), and ids are random: the golden lists them
                # in label order, after checking that the real order is ascending by id.
                real = [condition.attribute_id for condition in value.conditions]
                if real != sorted(real):
                    raise GoldenError("conditions are not ordered by attribute id")
                out["conditions"] = sorted(out["conditions"], key=lambda condition: condition["attribute_id"])
            return out
        if isinstance(value, Enum):
            return self.walk(value.value)
        if value is None or isinstance(value, bool | int):
            return value
        if isinstance(value, str):
            return self.labels.get(value, value)
        if isinstance(value, tuple | list):
            return [self.walk(item) for item in value]
        if isinstance(value, frozenset | set):
            return sorted((self.walk(item) for item in value), key=canonical_json)
        if isinstance(value, Mapping):
            pairs = sorted(((str(self.walk(k)), self.walk(v)) for k, v in value.items()), key=lambda p: p[0])
            return dict(pairs)
        raise GoldenError(f"cannot walk a value of type {type(value).__name__}")

    def error_record(self, exc: AppError) -> dict[str, Any]:
        """A typed application error as data: its class, code, entity ids (labelled) and detail tokens."""
        return {
            "error": {
                "class": type(exc).__name__,
                "code": str(exc.code),
                "entity_ids": sorted(self.labels.get(i, i) for i in exc.entity_ids),
                "detail": {k: exc.detail[k] for k in sorted(exc.detail)},
            }
        }

    def outcome(self, call: Callable[[], object]) -> dict[str, Any]:
        """The result of ``call`` or, for a typed application error, its record."""
        try:
            return {"ok": self.walk(call())}
        except AppError as exc:
            return self.error_record(exc)


def build_world(folder: Path) -> World:
    """Create the synthetic project under ``folder`` (documents, codes, quotations, codings, groups, attributes)."""
    folder.mkdir(parents=True, exist_ok=True)
    sources = folder / "fuentes"
    sources.mkdir()
    path = folder / "oro.aspicio"
    opened = ProjectSession.create(path, project_name="Proyecto sintetico A9.1a", author_name="Autoria sintetica")
    if not isinstance(opened, SessionOpened):
        raise GoldenError("the project could not be created")
    session = opened.session
    world = World(session, path)
    for name, text in DOCUMENTS:
        source = sources / f"{name}.txt"
        source.write_bytes(text.encode("utf-8"))
        world.documents[name] = import_text_document(session, source, name=name).document_id
        world.settle()
    if [d.name for d in list_documents(session)] != [name for name, _ in DOCUMENTS]:
        raise GoldenError("the documents are not listed in import order")
    for summary in list_documents(session):
        world.label(summary.document_id, f"doc:{summary.name}")
        world.label(summary.current_revision_id, f"rev:{summary.name}")
    for author in list_authors(session):
        world.label(author.author_id, f"author:{author.display_name}")
    paths: dict[str, str] = {}
    for key, name, parent, codable in CODES:
        paths[key] = name if parent is None else f"{paths[parent]}/{name}"
        parent_id = None if parent is None else world.codes[parent]
        world.codes[key] = create_code(session, name, parent_id=parent_id, is_codable=codable)
        world.settle()
        world.label(world.codes[key], f"code:{paths[key]}")
    for key, document, start, end in SPANS:
        world.quotations[key] = create_quotation(session, world.documents[document], start, end).quotation_id
        world.label(world.quotations[key], f"q:{key}")
    for quotation, code_keys in CODINGS:
        for code_key in code_keys:
            coding_id = apply_code(session, world.quotations[quotation], world.codes[code_key])
            world.label(coding_id, f"coding:{quotation}+{paths[code_key]}")
    for name, members in GROUPS:
        group_id = create_document_group(session, name)
        world.settle()
        world.groups[name] = group_id
        world.label(group_id, f"group:{name}")
        if members:
            set_group_members(session, group_id, expected_members=(), members=[world.documents[m] for m in members])
    for name, kind, values in ATTRIBUTES:
        attribute_id = create_attribute(session, name, kind)
        world.settle()
        world.attributes[name] = attribute_id
        world.label(attribute_id, f"attribute:{name}")
        for document, value in values.items():
            current = document_attributes(session, world.documents[document]).stored
            set_document_attributes(
                session, world.documents[document], expected_values=current, changes={attribute_id: value}
            )
    _assert_creation_order(world)
    return world


def _assert_creation_order(world: World) -> None:
    """Documents, groups and attributes must have strictly increasing creation times in creation order."""
    raw = sqlite3.connect(f"file:{world.path.as_posix()}?mode=ro", uri=True)
    try:
        for table, ids in (
            ("document", world.documents),
            ("document_group", world.groups),
            ("attribute", world.attributes),
        ):
            created = dict(raw.execute(f"SELECT id, created_at FROM {table}").fetchall())
            times = [created[identifier] for identifier in ids.values()]
            if times != sorted(set(times)):
                raise GoldenError(f"creation times of {table} are not strictly increasing")
    finally:
        raw.close()


def criteria_for(world: World, groups: tuple[str, ...], conditions: Conditions) -> DocumentFilter:
    return DocumentFilter.of(
        [world.groups[g] for g in groups],
        [
            AttributeCondition(world.attributes[a], frozenset(values), missing)
            for a, (values, missing) in conditions.items()
        ],
    )


def _assert_ties_in_id_order(result: Any) -> None:
    previous: Any = None
    for item in result.quotations:
        view = item.view
        same_range = previous is not None and (previous.document_id, previous.start, previous.end) == (
            view.document_id,
            view.start,
            view.end,
        )
        if same_range and not previous.quotation_id < view.quotation_id:
            raise GoldenError("quotations with the same range are not ordered by id")
        previous = view


def _canonical_ties(walked: dict[str, Any]) -> dict[str, Any]:
    """List each run of quotations with the same range in label order (the real order was checked to be by id)."""
    items: list[dict[str, Any]] = walked["quotations"]
    ordered: list[dict[str, Any]] = []
    run: list[dict[str, Any]] = []

    def key(item: dict[str, Any]) -> tuple[Any, Any, Any]:
        view = item["view"]
        return (view["document_id"], view["start"], view["end"])

    def flush() -> None:
        ordered.extend(sorted(run, key=lambda i: i["view"]["quotation_id"]))
        run.clear()

    for item in items:
        if run and key(run[0]) != key(item):
            flush()
        run.append(item)
    flush()
    return {**walked, "quotations": ordered}


def _retrieval(world: World, code_key: str, include: bool) -> dict[str, Any]:
    try:
        result = retrieve_by_code(world.session, world.codes[code_key], include)
    except AppError as exc:
        return world.error_record(exc)
    _assert_ties_in_id_order(result)
    return {"ok": _canonical_ties(world.walk(result))}


def _damage(path: Path, statements: list[tuple[str, tuple[Any, ...]]]) -> None:
    raw = sqlite3.connect(path, isolation_level=None)
    try:
        raw.execute("PRAGMA foreign_keys = OFF")
        for sql, parameters in statements:
            raw.execute(sql, parameters)
    finally:
        raw.close()


def snapshot(world: World) -> dict[str, Any]:
    """The golden body: filters, filter errors, options and retrievals of the (untouched) world, as plain data."""
    session = world.session
    body: dict[str, Any] = {"filters": {}, "filter_errors": {}}
    for name, groups, conditions in (*FILTER_CASES, VANISHED):
        criteria = criteria_for(world, groups, conditions)
        body["filters"][name] = world.outcome(partial(filter_documents, session, criteria))
    unknown_group, unknown_attribute = DocumentGroupId(new_id()), AttributeId(new_id())
    world.labels[unknown_group] = "unknown-group"
    world.labels[unknown_attribute] = "unknown-attribute"
    errors: dict[str, Callable[[], object]] = {
        "unknown_group": lambda: filter_documents(session, DocumentFilter(frozenset({unknown_group}))),
        "unknown_attribute": lambda: filter_documents(
            session, DocumentFilter(conditions=(AttributeCondition(unknown_attribute, frozenset({"x"})),))
        ),
        "number_not_canonical": lambda: filter_documents(
            session, criteria_for(world, (), {"Cifra": (("1.50",), False)})
        ),
        "number_exponent": lambda: filter_documents(session, criteria_for(world, (), {"Cifra": (("1e3",), False)})),
        "date_not_a_real_date": lambda: filter_documents(
            session, criteria_for(world, (), {"Fecha": (("2026-02-30",), False)})
        ),
        "boolean_wrong_case": lambda: filter_documents(
            session, criteria_for(world, (), {"Activo": (("True",), False)})
        ),
        "text_empty_value": lambda: filter_documents(session, criteria_for(world, (), {"Sector": (("",), False)})),
        "criteria_wrong_type": lambda: filter_documents(session, object()),  # type: ignore[arg-type]  # deliberate
        "group_id_not_canonical": lambda: DocumentFilter(frozenset({"NOT-AN-ID"})),  # type: ignore[arg-type]  # deliberate
        "condition_empty": lambda: AttributeCondition(unknown_attribute, frozenset(), False),
        "conditions_duplicate": lambda: DocumentFilter(
            conditions=(
                AttributeCondition(unknown_attribute, frozenset({"a"})),
                AttributeCondition(unknown_attribute, frozenset({"b"})),
            )
        ),
    }
    for name, call in errors.items():
        body["filter_errors"][name] = world.outcome(call)
    options = document_filter_options(session)
    body["options"] = world.walk(options)
    vanished = criteria_for(world, VANISHED[1], VANISHED[2])
    body["options_with_vanished_value"] = world.walk(include_selected(options, vanished))
    body["retrieval"] = {
        key: {
            "direct": _retrieval(world, key, False),
            "subcodes": _retrieval(world, key, True),
            "coded_quotations": world.walk(coded_quotations(session, world.codes[key])),
        }
        for key, *_ in CODES
    }
    body["retrieval_damaged"] = _damaged(world)
    return body


def _damaged(world: World) -> dict[str, Any]:
    """Retrievals on a damaged hierarchy (fail closed with subcodes, unaffected without), each damage then undone."""
    c = world.codes
    update = "UPDATE code SET parent_id = ? WHERE id = ?"
    shapes: dict[str, tuple[list[tuple[str, tuple[Any, ...]]], list[tuple[str, tuple[Any, ...]]]]] = {
        "two_cycle": ([(update, (c["N"], c["A"]))], [(update, (c["Raiz"], c["A"]))]),
        "missing_parent": ([(update, (new_id(), c["B"]))], [(update, (c["Raiz"], c["B"]))]),
    }
    out: dict[str, Any] = {}
    healthy = _retrieval(world, "Raiz", True)
    for shape, (damage, undo) in shapes.items():
        _damage(world.path, damage)
        out[shape] = {
            **{f"{key}_subcodes": _retrieval(world, key, True) for key in ("S", "Raiz", "B")},
            "S_direct": _retrieval(world, "S", False),
            "Raiz_direct": _retrieval(world, "Raiz", False),
        }
        _damage(world.path, undo)
        if _retrieval(world, "Raiz", True) != healthy:
            raise GoldenError("the undo did not restore the hierarchy")
    return out


def capture(scratch: Path, commit: str) -> dict[str, Any]:
    world = build_world(scratch)
    try:
        body = snapshot(world)
    finally:
        world.close()
    inputs = canonical_json(inputs_spec())
    return {
        "schema": SCHEMA,
        "captured_from_commit": commit,
        "inputs_sha256": sha256_hex(inputs),
        "body_sha256": sha256_hex(canonical_json(body)),
        "body": body,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", maxsplit=1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    cap = sub.add_parser("capture", help="build the world and write the golden file")
    cap.add_argument("--scratch", type=Path, required=True, help="an empty folder outside the repository")
    cap.add_argument("--out", type=Path, required=True)
    cap.add_argument("--commit", required=True, help="the commit of the untouched code being captured")
    args = parser.parse_args(argv)
    if args.out.exists():
        print("refusing to overwrite an existing golden file", file=sys.stderr)
        return 2
    golden = capture(args.scratch / "world", args.commit)
    text = json.dumps(golden, indent=1, sort_keys=True, ensure_ascii=True) + "\n"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(text.encode("ascii"))
    print(f"wrote {args.out} body_sha256={golden['body_sha256']} inputs_sha256={golden['inputs_sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
