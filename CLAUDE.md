# AspicioQDA: engineering rules

AspicioQDA (provisional name) is an independent, local-first desktop application for qualitative data analysis of text corpora, with a Spanish-first interface. This file holds permanent rules only. Everything else lives in exactly one document under `docs/`. Link to it; don't restate it.

## Identity and independence
- AspicioQDA is not LucemQDA, not QualCoder-derived and not an ATLAS.ti fork. Never access, copy or reference LucemQDA/QualCoder code, assets or designs.
- Never copy ATLAS.ti code, binaries, strings, icons, screenshots or internal schemas. Vendor behaviour is research evidence, not a requirement. The ATLAS.ti research lives in `<external-research-workspace>/ATLASti_Recon`, which is read-only from here.
- No ATLAS.ti MCP, REA, Ghidra or Windows-MCP in development. New research questions go back to the research workspace with the user's approval.
- No affiliation with or endorsement by ATLAS.ti, Lumivero, UCR/CIEP or QualCoder is implied.

## Sources of truth (one per topic)
| Topic | File |
|---|---|
| MVP scope, journeys, acceptance criteria | `docs/product/MVP_SCOPE.md` |
| UX and terminology | `docs/product/UX_WORKFLOWS.md` |
| Modules, dependencies, transactions, errors | `docs/architecture/ARCHITECTURE.md` |
| Domain model, schema, integrity, persistence policy | `docs/architecture/DATA_MODEL.md` |
| Unicode and quotation anchors | `docs/architecture/UNICODE_CONTRACT.md` |
| Privacy and local security | `docs/architecture/PRIVACY_SECURITY.md` |
| Milestones | `docs/roadmap/ROADMAP.md` |
| Stack feasibility spikes | `docs/roadmap/M0_SPIKES.md` |
| Consequential decisions and their reasoning | `docs/decisions/ADR-*.md` |

An accepted ADR wins over any other text. A *Proposed* ADR is not a decision.

## Non-negotiables
- Never change source text silently. No Unicode normalization of stored text. The only canonicalization is in ADR-003.
- Every quotation range is code points, start inclusive, end exclusive, bound to a revision id + text hash (ADR-002). No bare integer pair crosses a module boundary. Non-representable conversions return an explicit result; they never round or snap.
- Every mutation goes through an application command: one transaction, through the single writer connection.
- No side-effect deletion of quotations, source bytes or memos (DATA_MODEL §cascade audit).
- Every import and export reports what it transformed, merged, skipped or lost.
- No network access, telemetry or automatic transmission. Logs never contain research content (PRIVACY_SECURITY).
- Research fixtures enter only via `docs/research-baseline/` with SHA-256 hashes; synthetic, user-authored data only.

## Code Health & Complexity
- Keep new and refactored functions under cyclomatic complexity 9 by extracting small, single-purpose helpers.
- Avoid nested conditionals deeper than 1 level (prevent Bumpy Road warnings).
- Split compound `if` conditions with more than 2 boolean clauses into sequential early-return guard helpers.

## Workflow
1. Read the relevant docs/ADRs; find the real build/test commands instead of guessing.
2. Propose a small, cohesive change with acceptance criteria and failure cases.
3. For bugs, write the failing test first where practical. Include Unicode fixtures for anything that touches text or offsets.
4. Run formatter, linter, type checks and tests. Report exactly what ran, what failed and what was not run.
5. Report changed files, behaviour, migrations and open questions.

## Ask the user before
- Changing an ADR or the MVP scope.
- Adding a dependency (state its licence and whether it does any network I/O).
- Destructive or irreversible schema migrations.
- Any feature that uses the network.
- Initializing or restructuring the repository, or publishing anything.
