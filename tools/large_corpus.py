"""Stage 6a: deterministic synthetic corpora for large-document viewer validation (standard library only).

Everything here is synthetic Spanish interview-like text built from a small word list written for this module. No real
research document, no external workspace and no network is involved. The output depends only on ``SEED``, on the word
lists below and on the three Unicode facts the generator relies on (canonical decomposition of a few Latin letters,
which is stable across Unicode versions), so the pinned SHA-256 values below detect any unintended change.

Two corpora:

* ``main_corpus()``: about 1.9 million code points of LF-separated turns ("Entrevistadora: ..."), with precomposed and
  decomposed accents, stacked combining marks, astral emoji, ZWJ sequences, flags, skin-tone sequences, tabs,
  non-breaking spaces and a few U+2028 / U+2029. The hash-verified baseline fixtures ``Interview_D_unicode`` and
  ``F12_Interview_Q_graphemes`` (docs/research-baseline) are embedded near the start, the middle and the end, and their
  documented quotation ranges are shifted by the insertion offset (those are independent expectations).
* ``paragraph_corpus()``: about one million code points in a single paragraph (no LF, U+2028 or U+2029).

Each corpus carries a **quotation plan** (5,000 and 400 ranges) whose positions come from the generator's own emission
log, never from the application's position map: overlapping, nested, identical, shared-start, shared-end, adjacent,
astral-edge and cluster-splitting ranges. ``split_start`` / ``split_end`` say whether a boundary falls inside a
multi-code-point cluster the generator emitted. ``utf16_positions`` is an encoder-based UTF-16 oracle.

This module is not part of the application. Run ``python -I tools/large_corpus.py --summary`` to print the corpus
properties and ``--verify`` to check them against the pinned values.
"""

import hashlib
import json
import sys
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Final

SEED: Final = 20261106  # not the M0 harness seed: this corpus does not reproduce GEN_large_transcript
MAIN_TARGET_CP: Final = 1_900_000
PARAGRAPH_TARGET_CP: Final = 1_000_000
MAIN_QUOTATIONS: Final = 5_000
PARAGRAPH_QUOTATIONS: Final = 400

REPO: Final = Path(__file__).resolve().parents[1]
HARNESS: Final = REPO / "docs" / "research-baseline" / "harness"
EMBEDDED: Final = ("Interview_D_unicode", "F12_Interview_Q_graphemes")
#: The product import limits (aspicioqda.text.limits.PRODUCT_TEXT_LIMITS), restated so this tool stays standalone.
LIMIT_CODE_POINTS: Final = 4_000_000
LIMIT_BYTES: Final = 8 * 1024 * 1024

#: Pinned results for SEED on the validated runtime (Python 3.15.2). A change here must be deliberate.
PINNED: Final = {
    "main": {
        "sha256": "622710d009f6fc21a0b202f17c140ab8145b52167b7b0232fb61edfbfb38b4c5",
        "cp_length": 1900309,
        "utf16_length": 1905898,
        "plan_sha256": "e1b337307ca04c3ca13561ffc20d9c76d57e82e021216cf456f9372ef5740fb8",
    },
    "paragraph": {
        "sha256": "e90c1c6760c9d4364c2716e4dfaad97c11cbd651fdf9cfeebcf6fe8ee985d1e7",
        "cp_length": 1000052,
        "utf16_length": 1003471,
        "plan_sha256": "03e9043cdc2d8b7d1cda80c14394a61bb848ed30da013cf289a38b7e0ca21f89",
    },
}

# --- vocabulary (non-ASCII written as escapes) ---------------------------------------------------------------------

PLAIN_WORDS: Final = [
    "trabajo",
    "casa",
    "familia",
    "calle",
    "dinero",
    "tiempo",
    "vecinos",
    "escuela",
    "comida",
    "jefe",
    "turno",
    "barrio",
    "ruido",
    "salario",
    "horas",
    "contrato",
    "semana",
    "madre",
    "padre",
    "hijos",
    "gente",
    "empresa",
    "camino",
    "mercado",
    "bus",
    "puerta",
    "patio",
    "fiesta",
    "lluvia",
    "cerca",
    "lejos",
    "siempre",
    "nunca",
    "algo",
    "todo",
    "poco",
    "mucho",
    "antes",
    "luego",
    "porque",
    "cuando",
    "donde",
    "entonces",
    "pues",
    "bueno",
    "claro",
    "dijo",
    "pienso",
    "creo",
    "siento",
    "vivo",
    "salgo",
    "llego",
    "espero",
    "pago",
    "gano",
    "busco",
    "hablo",
    "conozco",
    "hermana",
    "abuela",
    "cuarto",
    "cocina",
    "carro",
    "tienda",
    "vecina",
    "obra",
    "fabrica",
]
ACCENTED_WORDS: Final = [
    "tambi\u00e9n",
    "aqu\u00ed",
    "all\u00e1",
    "d\u00eda",
    "m\u00e1s",
    "est\u00e1",
    "pa\u00eds",
    "caf\u00e9",
    "a\u00f1o",
    "ni\u00f1os",
    "se\u00f1ora",
    "comunicaci\u00f3n",
    "situaci\u00f3n",
    "educaci\u00f3n",
    "organizaci\u00f3n",
    "pol\u00edtica",
    "econom\u00eda",
    "cami\u00f3n",
    "reuni\u00f3n",
    "tel\u00e9fono",
    "m\u00e9dico",
    "poblaci\u00f3n",
    "l\u00edder",
    "dif\u00edcil",
    "f\u00e1cil",
    "\u00fanico",
    "ma\u00f1ana",
    "despu\u00e9s",
    "adem\u00e1s",
    "seg\u00fan",
    "pap\u00e1",
    "mam\u00e1",
    "jard\u00edn",
    "ling\u00fc\u00edstica",
    "estr\u00e9s",
    "sal\u00f3n",
]

#: Special tokens: (event kind, text, is a multi-code-point cluster, weight).
SPECIALS: Final = (
    ("astral", "\U0001f600", False, 14),
    ("astral", "\U0001f6b2", False, 8),
    ("astral", "\U0001f30e", False, 8),
    ("astral", "\U0001f4ac", False, 8),
    ("zwj", "\U0001f469\u200d\U0001f469\u200d\U0001f467", True, 6),
    ("zwj", "\U0001f468\u200d\U0001f4bb", True, 6),
    ("flag", "\U0001f1e8\U0001f1f7", True, 5),
    ("flag", "\U0001f1f2\U0001f1fd", True, 5),
    ("skin", "\U0001f44d\U0001f3fd", True, 8),
    ("stacked", "a\u0323\u0301", True, 5),
    ("stacked", "o\u0302\u0323", True, 5),
    ("tab", "\t", False, 6),
    ("nbsp", "\u00a0", False, 8),
    ("ls", "\u2028", False, 2),
    ("ps", "\u2029", False, 1),
)
SPECIAL_RATE: Final = (1, 45)  # per word
NFD_RATE: Final = (1, 30)  # per accented word

#: A three-level codebook: roots, middle categories, leaves. Names are unique across the tree.
CODE_TREE: Final = (
    (
        "Trabajo",
        (
            ("Condiciones", ("Salario", "Jornada", "Contrato")),
            ("Relaciones", ("Jefatura", "Pares", "Clientes")),
            ("Salud", ("Estr\u00e9s", "Descanso", "Seguridad")),
        ),
    ),
    (
        "Comunidad",
        (
            ("Vivienda", ("Alquiler", "Barrio", "Servicios")),
            ("Participaci\u00f3n", ("Asambleas", "Voluntariado", "Redes")),
            ("Territorio", ("Transporte", "Ambiente", "Memoria")),
        ),
    ),
)

SMALL_DOCUMENT: Final = (
    "Otra entrevista, muy corta.\n"
    "Entrevistadora: \u00bfC\u00f3mo es su d\u00eda? \U0001f600\n"
    "Participante 9: Salgo temprano, caf\u00e9 y bus; llego a la obra a las siete.\n"
    "Participante 9: Despu\u00e9s del turno\u00a0vuelvo a pie \U0001f6b2 por el barrio.\n"
)
SMALL_QUOTATIONS: Final = (
    ("Salgo temprano", ("Jornada",)),
    ("llego a la obra a las siete", ("Jornada", "Transporte")),
    ("\U0001f6b2 por el barrio", ("Barrio",)),
    ("Despu\u00e9s del turno\u00a0vuelvo", ()),
)


def code_leaves() -> tuple[str, ...]:
    return tuple(leaf for _root, mids in CODE_TREE for _mid, leaves in mids for leaf in leaves)


def code_middles() -> tuple[str, ...]:
    return tuple(mid for _root, mids in CODE_TREE for mid, _leaves in mids)


def code_roots() -> tuple[str, ...]:
    return tuple(root for root, _mids in CODE_TREE)


# --- deterministic random numbers ------------------------------------------------------------------------------------


class Rng:
    """Counter-based generator over SHA-256: the sequence depends only on (seed, stream), never on ``random``."""

    def __init__(self, seed: int, stream: str) -> None:
        self._prefix = f"{seed}:{stream}:".encode("ascii")
        self._counter = 0
        self._buffer = b""
        self._offset = 0

    def _next64(self) -> int:
        if self._offset + 8 > len(self._buffer):
            self._buffer = hashlib.sha256(self._prefix + str(self._counter).encode("ascii")).digest()
            self._counter += 1
            self._offset = 0
        value = int.from_bytes(self._buffer[self._offset : self._offset + 8], "big")
        self._offset += 8
        return value

    def below(self, bound: int) -> int:
        """Uniform integer in ``[0, bound)`` (rejection sampling, no modulo bias)."""
        limit = (1 << 64) - ((1 << 64) % bound)
        while True:
            value = self._next64()
            if value < limit:
                return value % bound

    def chance(self, rate: tuple[int, int]) -> bool:
        return self.below(rate[1]) < rate[0]

    def weighted(self, weights: tuple[int, ...]) -> int:
        pick = self.below(sum(weights))
        for index, weight in enumerate(weights):
            if pick < weight:
                return index
            pick -= weight
        raise AssertionError("unreachable")


# --- result types ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Placement:
    """Where a baseline fixture was embedded: its first code point in the corpus and its length."""

    fixture: str
    offset: int
    cp_length: int


@dataclass(frozen=True, slots=True)
class PlannedQuotation:
    """One planned quotation: ``[start, end)`` in code points, how it was generated, and the codes to apply."""

    index: int
    start: int
    end: int
    kind: str
    split_start: bool
    split_end: bool
    codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Corpus:
    name: str
    text: str
    sha256: str
    cp_length: int
    utf16_length: int
    utf8_length: int
    newline_count: int
    placements: tuple[Placement, ...]
    quotations: tuple[PlannedQuotation, ...]
    plan_sha256: str
    #: Code-point index of every astral character (the generator's own log).
    astral_positions: tuple[int, ...]
    #: Every multi-code-point cluster the generator emitted, as ``(start, end)``.
    clusters: tuple[tuple[int, int], ...]
    #: Number of emitted special tokens by kind.
    event_counts: tuple[tuple[str, int], ...]


# --- building --------------------------------------------------------------------------------------------------------


def _load_baseline() -> tuple[dict[str, str], dict[str, tuple[str, int, int, bool]]]:
    """The embedded fixtures' canonical texts (hash-verified against their documented SHA-256) and their documented
    quotation records ``{id: (fixture, start, end, split_cluster)}``."""
    data = json.loads((HARNESS / "quotations.json").read_text(encoding="utf-8"))
    texts: dict[str, str] = {}
    for name in EMBEDDED:
        meta = data["fixtures"][name]
        raw = (HARNESS / meta["canonical_file"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != meta["canonical_sha256"]:
            raise SystemExit(f"baseline fixture {name} does not match its documented SHA-256")
        text = raw.decode("utf-8")
        if len(text) != meta["cp_length"]:
            raise SystemExit(f"baseline fixture {name} does not have its documented length")
        texts[name] = text
    records = {
        q["id"]: (q["fixture"], q["start_cp"], q["end_cp"], bool(q["split_cluster"]))
        for q in data["quotations"]
        if q["fixture"] in EMBEDDED
    }
    return texts, records


class _Builder:
    def __init__(self) -> None:
        self.parts: list[str] = []
        self.length = 0
        self.astral: list[int] = []
        self.clusters: list[tuple[int, int]] = []
        self.events: Counter[str] = Counter()
        self.event_log: list[tuple[str, int, int]] = []

    def add(self, text: str, kind: str | None = None, *, cluster: bool = False) -> None:
        start = self.length
        self.parts.append(text)
        if not text.isascii():
            self.astral.extend(start + i for i, ch in enumerate(text) if ord(ch) > 0xFFFF)
        self.length += len(text)
        if kind is not None:
            self.events[kind] += 1
            self.event_log.append((kind, start, self.length))
        if cluster:
            self.clusters.append((start, self.length))

    def add_word(self, word: str, rng: Rng, *, accented: bool) -> None:
        if accented and rng.chance(NFD_RATE):
            decomposed = unicodedata.normalize("NFD", word)
            start = self.length
            self.add(decomposed)
            run_start: int | None = None
            for i, ch in enumerate(decomposed):  # each base letter with its combining marks is one cluster
                if unicodedata.combining(ch):
                    if run_start is None:
                        run_start = start + i - 1
                elif run_start is not None:
                    self.clusters.append((run_start, start + i))
                    run_start = None
            if run_start is not None:
                self.clusters.append((run_start, start + len(decomposed)))
            self.events["nfd"] += 1
            self.event_log.append(("nfd", start, start + len(decomposed)))
        else:
            self.add(word)

    def special(self, rng: Rng, *, paragraphs: bool, weights: tuple[int, ...], usable: tuple[int, ...]) -> None:
        index = usable[rng.weighted(weights)]
        kind, token, is_cluster, _weight = SPECIALS[index]
        if kind in {"tab", "nbsp", "ls", "ps"}:
            self.add(token, kind)
        else:
            self.add(" ")
            self.add(token, kind, cluster=is_cluster)
            self.add(" ")

    def sentence(self, rng: Rng, *, paragraphs: bool, weights: tuple[int, ...], usable: tuple[int, ...]) -> None:
        for number in range(5 + rng.below(12)):
            accented = rng.chance((35, 100))
            pool = ACCENTED_WORDS if accented else PLAIN_WORDS
            word = pool[rng.below(len(pool))]
            if number == 0:
                word = word.capitalize()
            self.add_word(word, rng, accented=accented)
            if rng.chance(SPECIAL_RATE):
                self.special(rng, paragraphs=paragraphs, weights=weights, usable=usable)
            else:
                self.add(" ")
        self.add((".", "?", "...")[rng.below(3)] + " ")


def _specials(paragraphs: bool) -> tuple[tuple[int, ...], tuple[int, ...]]:
    allowed = [i for i, s in enumerate(SPECIALS) if paragraphs or s[0] not in {"ls", "ps"}]
    return tuple(SPECIALS[i][3] for i in allowed), tuple(allowed)


def utf16_positions(text: str, positions: Iterable[int]) -> dict[int, int]:
    """UTF-16 offset of each code-point position, from the encoder itself (independent of the application's map)."""
    result: dict[int, int] = {}
    units = 0
    previous = 0
    for position in sorted(set(positions)):
        units += len(text[previous:position].encode("utf-16-le")) // 2
        result[position] = units
        previous = position
    return result


# --- quotation plan --------------------------------------------------------------------------------------------------


def _assign_codes(rng: Rng) -> tuple[str, ...]:
    leaves, mids, roots = code_leaves(), code_middles(), code_roots()
    pick = rng.below(100)
    if pick < 55:
        return (leaves[rng.below(len(leaves))],)
    if pick < 65:
        return (mids[rng.below(len(mids))],)
    if pick < 70:
        return (roots[rng.below(len(roots))],)
    if pick < 80:
        return ()
    first = rng.below(len(leaves))
    second = (first + 1 + rng.below(len(leaves) - 1)) % len(leaves)
    return tuple(sorted((leaves[first], leaves[second])))


def _plan(
    name: str,
    length: int,
    count: int,
    clusters: tuple[tuple[int, int], ...],
    events: list[tuple[int, int, str]],
    forbidden: tuple[tuple[int, int], ...],
    fixed: list[tuple[int, int, str, bool]],
) -> tuple[PlannedQuotation, ...]:
    """The quotation plan. ``events`` is the generator's emission log ordered by start; ``forbidden`` are the embedded
    fixture spans (whose cluster structure the generator did not log) that no generated range may touch."""
    rng = Rng(SEED, f"plan:{name}")
    code_rng = Rng(SEED, f"codes:{name}")
    spans = sorted(clusters)
    span_starts = [s for s, _e in spans]

    def splits(position: int) -> bool:
        index = bisect_right(span_starts, position - 1) - 1  # last cluster starting before ``position``
        return index >= 0 and spans[index][0] < position < spans[index][1]

    def clear(start: int, end: int) -> bool:
        return 0 <= start < end <= length and all(end <= fs or start >= fe for fs, fe in forbidden)

    astral_events = [e for e in events if e[2] == "astral"]
    astral_starts = [e[0] for e in astral_events]
    structured = [(s, e, "cluster") for s, e in spans]  # every multi-code-point cluster the generator emitted
    structured_starts = span_starts
    items: list[tuple[int, int, str]] = [(s, e, kind) for s, e, kind, _split in fixed]
    documented = {i: split for i, (_s, _e, _kind, split) in enumerate(fixed)}  # baseline split flags as documented

    def add(start: int, end: int, kind: str) -> None:
        if len(items) < count and clear(start, end):
            items.append((start, end, kind))

    fixed_bases = (200, length // 2 - 100, length - 400)  # a guaranteed early, middle and late nested group
    kinds = ("plain", "overlap", "nested", "shared", "adjacent", "astral", "split")
    weights = (30, 20, 14, 10, 8, 10, 8)
    group = 0
    while len(items) < count:
        if group < len(fixed_bases):
            p, kind = fixed_bases[group], "nested"
        else:
            p, kind = 100 + rng.below(max(1, length - 600)), kinds[rng.weighted(weights)]
        group += 1
        if kind == "plain":
            add(p, p + 8 + rng.below(63), "plain")
        elif kind == "overlap":
            add(p, p + 40, "overlap_a")
            add(p + 25, p + 70, "overlap_b")
            add(p + 60, p + 100, "overlap_c")
        elif kind == "nested":
            add(p, p + 80, "nested_outer")
            add(p + 10, p + 50, "nested_middle")
            add(p + 20, p + 30, "nested_inner")
            add(p + 20, p + 30, "identical")
        elif kind == "shared":
            add(p, p + 20, "shared_start_short")
            add(p, p + 45, "shared_start_long")
            add(p + 5, p + 60, "shared_end_long")
            add(p + 30, p + 60, "shared_end_short")
        elif kind == "adjacent":
            add(p, p + 20, "adjacent_first")
            add(p + 20, p + 40, "adjacent_second")
        elif kind == "astral":
            s, e, _k = astral_events[bisect_left(astral_starts, p) % len(astral_events)]
            offset = 1 + rng.below(12)
            add(s - offset, e, "astral_end")  # ends right after an astral character
            add(s, e + offset, "astral_start")  # starts at an astral character
        elif kind == "split":
            s, e, _k = structured[bisect_left(structured_starts, p) % len(structured)]
            inner = s + 1 + rng.below(e - s - 1)  # strictly inside the cluster
            add(s - 1 - rng.below(10), inner, "split_end")
            add(inner, e + 1 + rng.below(10), "split_start")
    return tuple(
        PlannedQuotation(
            i,
            s,
            e,
            kind,
            False if i in documented else splits(s),
            documented[i] if i in documented else splits(e),
            _assign_codes(code_rng),
        )
        for i, (s, e, kind) in enumerate(items[:count])
    )


def plan_digest(plan: tuple[PlannedQuotation, ...]) -> str:
    lines = (
        f"{q.index},{q.start},{q.end},{q.kind},{int(q.split_start)},{int(q.split_end)},{'|'.join(q.codes)}"
        for q in plan
    )
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _finish(
    name: str,
    builder: _Builder,
    placements: tuple[Placement, ...],
    quotations_count: int,
    fixed: list[tuple[int, int, str, bool]],
) -> Corpus:
    text = "".join(builder.parts)
    clusters = tuple(sorted(builder.clusters))
    events = sorted((s, e, kind) for kind, s, e in builder.event_log)
    forbidden = tuple((p.offset, p.offset + p.cp_length) for p in placements)
    plan = _plan(name, len(text), quotations_count, clusters, events, forbidden, fixed)
    encoded = text.encode("utf-8")
    return Corpus(
        name,
        text,
        hashlib.sha256(encoded).hexdigest(),
        len(text),
        len(text) + len(builder.astral),
        len(encoded),
        text.count("\n"),
        placements,
        plan,
        plan_digest(plan),
        tuple(builder.astral),
        clusters,
        tuple(sorted(builder.events.items())),
    )


def _build_main() -> Corpus:
    texts, records = _load_baseline()
    rng = Rng(SEED, "text:main")
    weights, usable = _specials(True)
    builder = _Builder()
    placements: list[Placement] = []

    def embed() -> None:
        for name in EMBEDDED:
            placements.append(Placement(name, builder.length, len(texts[name])))
            builder.add(texts[name])
            builder.add("\n")

    turns = 0
    middle_done = False
    while builder.length < MAIN_TARGET_CP:
        if turns == 3:
            embed()
        if not middle_done and builder.length >= MAIN_TARGET_CP // 2:
            embed()
            middle_done = True
        speaker = "Entrevistadora" if rng.chance((1, 2)) else f"Participante {1 + rng.below(6)}"
        builder.add(f"{speaker}: ")
        for _ in range(1 + rng.below(3)):
            builder.sentence(rng, paragraphs=True, weights=weights, usable=usable)
        builder.add("\n")
        if rng.chance((1, 12)):
            builder.add("\n")  # a blank line
        turns += 1
    embed()
    fixed = [
        (p.offset + start, p.offset + end, f"baseline:{record_id}", split)
        for p in placements
        for record_id, (fixture, start, end, split) in sorted(records.items())
        if fixture == p.fixture
    ]
    return _finish("main", builder, tuple(placements), MAIN_QUOTATIONS, fixed)


def baseline_expectations(corpus: Corpus) -> list[tuple[str, int, int, bool]]:
    """``(record id, start, end, documented split flag)`` of every embedded baseline range, shifted to the corpus."""
    _texts, records = _load_baseline()
    return [
        (record_id, p.offset + start, p.offset + end, split)
        for p in corpus.placements
        for record_id, (fixture, start, end, split) in sorted(records.items())
        if fixture == p.fixture
    ]


def _build_paragraph() -> Corpus:
    rng = Rng(SEED, "text:paragraph")
    weights, usable = _specials(False)
    builder = _Builder()
    while builder.length < PARAGRAPH_TARGET_CP:
        builder.sentence(rng, paragraphs=False, weights=weights, usable=usable)
    return _finish("paragraph", builder, (), PARAGRAPH_QUOTATIONS, [])


def small_quotations() -> tuple[tuple[int, int, tuple[str, ...]], ...]:
    """``(start, end, codes)`` of the short second document's quotations, found by their (unique) text."""
    result = []
    for needle, codes in SMALL_QUOTATIONS:
        start = SMALL_DOCUMENT.index(needle)
        assert SMALL_DOCUMENT.count(needle) == 1
        result.append((start, start + len(needle), codes))
    return tuple(result)


# --- verified access ----------------------------------------------------------------


def _check_pinned(corpus: Corpus) -> None:
    pinned = PINNED[corpus.name]
    actual = {
        "sha256": corpus.sha256,
        "cp_length": corpus.cp_length,
        "utf16_length": corpus.utf16_length,
        "plan_sha256": corpus.plan_sha256,
    }
    if actual != pinned:
        raise AssertionError(f"corpus {corpus.name!r} differs from its pinned values: {actual} != {pinned}")
    if corpus.cp_length > LIMIT_CODE_POINTS or corpus.utf8_length > LIMIT_BYTES:
        raise AssertionError(f"corpus {corpus.name!r} exceeds the product import limits")
    if "\x00" in corpus.text or "\r" in corpus.text or corpus.text.startswith("\ufeff"):
        raise AssertionError(f"corpus {corpus.name!r} is not canonical text")


@cache
def main_corpus() -> Corpus:
    corpus = _build_main()
    _check_pinned(corpus)
    return corpus


@cache
def paragraph_corpus() -> Corpus:
    corpus = _build_paragraph()
    _check_pinned(corpus)
    return corpus


def summary(corpus: Corpus) -> dict[str, object]:
    kinds = Counter(q.kind.split(":")[0] for q in corpus.quotations)
    return {
        "name": corpus.name,
        "sha256": corpus.sha256,
        "cp_length": corpus.cp_length,
        "utf16_length": corpus.utf16_length,
        "utf8_bytes": corpus.utf8_length,
        "astral_characters": len(corpus.astral_positions),
        "newlines": corpus.newline_count,
        "events": dict(corpus.event_counts),
        "placements": [(p.fixture, p.offset, p.cp_length) for p in corpus.placements],
        "quotations": len(corpus.quotations),
        "quotation_kinds": dict(sorted(kinds.items())),
        "split_start": sum(q.split_start for q in corpus.quotations),
        "split_end": sum(q.split_end for q in corpus.quotations),
        "coded_quotations": sum(bool(q.codes) for q in corpus.quotations),
        "plan_sha256": corpus.plan_sha256,
    }


def main(argv: list[str]) -> int:
    if "--verify" in argv:
        main_corpus()
        paragraph_corpus()
        print("pinned values match")
        return 0
    corpora = (_build_main(), _build_paragraph())
    print(json.dumps([summary(c) for c in corpora], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
