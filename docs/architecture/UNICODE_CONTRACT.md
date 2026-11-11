# Unicode and quotation-anchor contract

Status: approved (2026-11-01). Rationale: ADR-002 (unit) and ADR-003 (canonical text). The grapheme library and Unicode version are picked with the stack (ADR-001).
Research basis (V-exp unless noted):
- REFI-QDA files use code points with an exclusive end (FIND-042/043; S: Spec 1.5 §10.2).
- The ATLAS.ti MCP view uses grapheme indices with an inclusive end and no GB9c (FIND-062/066). That is an API view, not storage.
- The reference import misplaces later selections after the first position where NFC(text) ≠ text (FIND-069/083, OBS-006b). Its cause is a hypothesis (HYP-019).
- BOM/CRLF/appended-LF behaviour: FIND-049/050/026.

## 1. Canonical representation
1. **Unit:** Unicode code points (scalar values), 0-based. **Ranges:** `[start, end)`, `0 ≤ start < end ≤ cp_length`.
2. **Binding:** every range belongs to one `source_revision` and is valid only for that revision's `text_sha256`.
3. **Typed value:** `Range{unit: cp, start, end, end_convention: exclusive, revision_id}`. Other representations (`u16` for UI toolkits, `gc` grapheme indices, inclusive ends) exist only as explicitly tagged values at a boundary (TR-OFF-005). No bare integer pair crosses a module boundary.

## 2. Canonical text (ADR-003)
| Input | Handling | Recorded |
|---|---|---|
| UTF-8 BOM | Not part of canonical text; never counted | `had_bom` |
| CRLF, lone CR | → LF, once, at import, before any position exists | `eol_style` (LF, CRLF, CR, mixed, none) |
| NFC/NFD, compatibility characters | **Unchanged.** No normalization anywhere in stored text | `nfc_stable` (for export warnings only) |
| U+2028, U+2029, NEL, FF, VT, TAB, NBSP, U+FEFF inside the text | Unchanged | — |
| Invalid UTF-8 | Rejected with the byte offset of the first error. Windows-1252 only by explicit user choice (Tier C) | `encoding` |
| U+0000 | Rejected (SQLite text functions stop at NUL) | — |
| `.md` | Plain source text: no rendering, no stripping of markup | `source_format=md` |
| `.docx` | Body text extracted in document order: paragraphs → LF-separated. Table cells → tab-separated within a row, rows LF-separated. Omitted content reported. Extractor name and version recorded | `source_format=docx`, `extractor_version` |
The original bytes are always kept byte-exact (ADR-007). Exported REFI text is canonical text exactly: UTF-8, no BOM, no appended LF.

### 2a. Unicode database version and `nfc_stable` (amended 2026-11-04, Stage 4.3e)
- New operations use the Unicode database of the approved runtime: **Unicode 17.0.0** (CPython 3.15 `unicodedata`; ADR-001 runtime amendment). Grapheme segmentation is separate and uses the pinned `regex` library (§5).
- `nfc_stable` is **informational**: it only drives export warnings (§7). A new import computes it once, with the runtime's Unicode database.
- **Stored flags are historical and kept as stored.** They are never recomputed when a project is opened, read, verified, exported or migrated. A flag that a different Unicode version would compute differently is **not** corruption and is never reported as an integrity finding.
- The Unicode version can change the flag only for text with characters assigned in a later version. Example: `a` U+1ACF U+0323 is NFC-stable under Unicode 16 (U+1ACF unassigned, combining class 0) but not under Unicode 17 (U+1ACF has combining class 230, so canonical ordering and composition apply).
- Nothing else depends on the Unicode database version: source bytes, canonical text (never normalized), text hashes, code-point offsets, quotations and historical revisions are unchanged.

## 3. UI toolkit boundary
- All three candidate toolkits index text in UTF-16 code units (Qt QString/QTextCursor, .NET string/AvaloniaEdit, JS strings/CodeMirror), so the boundary conversion is needed whatever the language.
- Per revision, a sorted array of the code-point indices of astral characters (> U+FFFF) is built. `u16 → cp = u16 − (number of astral code points before)`, found by binary search; `cp → u16` is the inverse.
- A UTF-16 position inside a surrogate pair is a programming error: rejected, never rounded.
- The widget's text must equal the canonical text after a documented separator mapping (for example a toolkit storing LF as U+2029). M0 S1 verifies this per stack.

## 4. Selection policy
- The stored range is exactly the widget selection converted to code points. The core adds no snapping; the widget's own cursor movement decides where a person can place a boundary.
- A range from import or an API whose boundary falls inside an extended grapheme cluster is **stored exactly** and **flagged** in the UI. It is never moved (FR-QUO-005, TR-OFF-007; the reference GUI can create such selections, FIND-053/054).
- Zero-length selections are rejected with a message. The reference product drops them silently (FIND-052).
- There is no automatic whitespace trimming.

## 5. Grapheme segmentation
Used only for:
1. split-cluster flags;
2. context-window edges in retrieval and search displays;
3. future exports to cluster-based representations.

Never persisted in anchors.
- The library and its Unicode version are recorded in the About dialog and in diagnostics.
- Segmentation is defined by the behaviour of the pinned library (ADR-001), not by a UAX #29 revision. Measured for regex 2026.9.29 (A9.3a, `docs/evidence/a9-3a/A93A_EVIDENCE.md`): it uses Unicode 18.0.0 property data with rule GB9c in its UAX #29 revision 47 (Unicode 17) form, which still requires a preceding Indic consonant. 843 of the 853 cases of GraphemeBreakTest-18.0.0 agree and the 10 that differ are all GB9c; all 766 cases of GraphemeBreakTest-17.0.0 agree. Conformance to Unicode 18 UAX #29 is therefore not claimed. A regression test pins the observed GB9c behaviour. Context-window edges (`text/context.py`) are exact under either form of GB9c.
- Conversions follow TR-OFF-006…008: exact or an explicit `NOT_REPRESENTABLE` result that names the offending boundary and cluster and preserves the original range and text.
- Tests require agreement with the research oracle `tools/offsets.py` (copied into `docs/research-baseline/`; a documented UAX #29 subset that fails closed) wherever the oracle returns a result.

## 6. Search view
A derived, in-memory view per revision:
- `casefold`, plus optional diacritic folding (NFD decomposition then removal of nonspacing marks).
- Each folded unit keeps a map back to canonical code-point positions, so every hit is an exact `[start, end)` over canonical text.
- Normalization exists only inside this view (TR-UNI-002).

## 7. Export warnings
- REFI export warns for documents with `nfc_stable = false`: tools with the observed import defect may misplace later quotations (FIND-069/083). The export uses the stored flag as it is (§2a).
- It also warns for split-cluster quotations, which consumers with grapheme-based models cannot represent (TR-OFF-007, IR-SEL-003).

## 8. Test fixtures (from the research baseline, hash-checked)
| Fixture | Expectation |
|---|---|
| `exp02/input/Interview_D_unicode.txt` | D1 81–115 (contains U+1F6B2), D2 116–156 |
| `exp02/input/Interview_C_crlf.txt` | Canonical text has no CR; C1 81–131, C2 132–189 (derived from the CRLF-counting expectations 82–132 and 134–193 in `exp02/expected-B.json` through the CR-removal map); original bytes match the fixture hash |
| `exp05/input/EXP005_F12_grapheme_split.qdpx` source | Input selections S1 65–69 and S2 93–94 kept exactly and flagged as split; S3 99–118 (control) not flagged. The reference product's post-import positions (69–71, 69–74) are evidence of its defect, not expectations |
| `exp06b/input/EXP006b_mapping.qdpx` sources V1–V11 | Positions after the first non-NFC point stay exact |
| `exp05/input/EXP005_F03a/F03b` | BOM handling reported |
| Generated property strings | ASCII, NFC/NFD, stacked marks, CRLF, emoji, skin tones, ZWJ families, flags, surrogate pairs, U+2028/2029 |
