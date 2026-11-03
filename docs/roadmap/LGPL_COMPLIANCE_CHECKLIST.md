# Qt / PySide6 LGPL-3.0 distribution-compliance checklist (M1/M2 planning)

Status: **planning input, not legal advice, not completed compliance.** The user has provisionally accepted the LGPL-3.0 obligations *in principle* (ADR-001 condition 3); this is not a legal clearance. No commercial Qt licence is intended unless a trigger in §6 occurs. Evidence base: `AspicioQDA_spikes/m0b/LGPL_LICENCE_AUDIT.md` (exact modules in the M0 packages, per-file; do not assume every Qt module is LGPL: some shipped in the PySide6-Essentials wheel are GPL-3.0-only).
**This checklist is release-time compliance verification. It is separate from accepting the technology architecture (ADR-001) and does not block starting M1, except that M1 builds the inventory and allowlist checks.**
**Gate: nothing is distributed publicly (outside the developer's own machines and agreed test users) until every item in "Release verification" (§5) is ticked and recorded.**

## 1. Rules for the build (M1)
- [ ] **Per-file inventory**: CI lists every file of the packaged app with origin, version, SPDX licence and hash (`dist-inventory.json`); unknown files fail the build.
- [ ] **Explicit, versioned Qt allowlist** (one file in the repository; each entry has module, version, licence, reason and a security note). Initial content: `Qt6Core`, `Qt6Gui`, `Qt6Widgets`, the Windows platform and style plugins and the chosen image-format plugins. **Fail the build** if any Qt library or plugin outside the allowlist appears. **Adding any module (for example QtSvg, which is available under LGPL-3.0 and is not permanently excluded) requires a recorded licence review and security review and an allowlist version bump.** Never allowed without a fresh licence decision: GPL-only modules (e.g. `Qt6Lottie*`, `Qt6QuickTimeline*`, `Qt6QmlCompiler`, Quick 3D, Virtual Keyboard, Graphs) and modules whose licence has not been established (Charts, Data Visualization, WebEngine).
- [ ] **QtNetwork and the TLS plugins are excluded from the initial offline MVP package where feasible.** Exclusion is a packaging choice and **not proof of no network activity**: offline operation is verified independently (see §5): other code (Python `socket`, `ssl`, `urllib`, OS components) can still open connections.
- [ ] **PyInstaller onedir only**; no one-file mode, no static/standalone compilation of Qt into a single binary (it would undermine replaceability).
- [ ] **Unmodified Qt/PySide6**. If a Qt or PySide6 patch is ever needed, publish the patch under the LGPL and record it here first.
- [ ] Pin exact PySide6/shiboken6/Qt versions and wheel hashes; re-run the inventory and this checklist on **every** version bump.

## 2. Notices and texts shipped with the app (M1 skeleton, M2 complete)
- [ ] `LICENSES/` folder in the install: LGPL-3.0 text, GPL-3.0 text (the LGPL is "GPL-3.0 plus additional permissions"), PSF licence, Apache-2.0, MIT/BSD/zlib/etc. texts for what the inventory shows.
- [ ] `THIRD_PARTY_NOTICES` generated from the inventory: Qt and PySide6 copyright and licence statements; third-party components inside the shipped Qt binaries (e.g. FreeType: use the FreeType License and include its credit line; libjpeg-turbo/IJG acknowledgement; libpng, libtiff, libwebp, HarfBuzz, zlib, PCRE2, double-conversion, Unicode data) taken from Qt's SBOM/third-party list **for the exact Qt version shipped**; CPython and `regex` notices; MSVC runtime redistribution terms checked.
- [ ] **About → Licences** screen: product versions (Qt, PySide6, Python, `regex`), licence names, and the places to find source and the replacement instructions.
- [ ] The app's terms/EULA add **no restriction on LGPL rights**: nothing forbidding modification of the Qt libraries or reverse engineering for debugging such modifications. No use of the Qt name/logo implying endorsement.

## 3. Replaceability (M2)
- [ ] Qt/PySide6 are separate, unmodified shared libraries in the install folder (onedir `_internal\PySide6\...`), not merged into the executable.
- [ ] **Written instructions** (`REPLACING_QT.md` in the install and on the website): where the libraries are, which exact versions/ABI are expected, how to substitute a user-built compatible Qt/PySide6, how to run the app afterwards.
- [ ] **Replacement test in CI/release**: swap in another build of the same PySide6/Qt version (and, as a smoke test, a patch release) and start the app and the GUI smoke checks. The installer, updater and code signing must **not** refuse to run with a replaced Qt library (sign our own binaries only; no integrity check that blocks user-replaced Qt).
- [ ] Uninstall/upgrade does not overwrite a user's replaced Qt silently without telling them (decision recorded).

## 4. Corresponding source (M2)
- [ ] For every release, the source of the **exact** Qt and PySide6/shiboken6 versions shipped is available: either shipped with the installer, or offered by a **written offer valid at least three years** for the corresponding source, or from a stable download location operated by the project. Keep a **project-operated mirror** of the source archives with SHA-256 (upstream locations may disappear).
- [ ] The offer names the exact versions and sits in the installer, the About screen and the documentation.
- [ ] Application source is **not** required by the LGPL when Qt is dynamically linked and replaceable (legal confirmation required); this follows from the project's own licence choice, which is separate.

## 5. Release verification (before any public distribution)
- [ ] Inventory (§1) generated from the **release candidate artifacts**, reviewed, archived with the release.
- [ ] Allowlist check passed; no GPL-only/unknown component; every module added since the previous release has its recorded licence and security review.
- [ ] **Offline operation verified independently of the package contents**: run the release candidate with the network blocked (firewall deny rule for the executable, no adapter) and with a socket/endpoint capture of the process tree; start, open, edit, save, export and close complete; no outbound connection attempts are observed or recorded as unexplained; Python `socket`/`ssl` use is inventoried. (The no-network commitment is a product requirement; the module allowlist alone does not prove it.)
- [ ] `LICENSES/`, `THIRD_PARTY_NOTICES`, About screen, `REPLACING_QT.md` present in the installer; contents match the inventory.
- [ ] Replacement test passed on the release candidate.
- [ ] Source offer/mirror live and the mirrored hashes match upstream.
- [ ] Installer and website text reviewed for no extra restrictions.
- [ ] **Legal review closed by a qualified person** (this checklist, the inventory and the audit are inputs, not a substitute); the existing "legal review" item for institutional rollout in the roadmap is the same gate.
- [ ] Sign-off recorded in `docs/release/LICENCE_CHECK_<version>.md` (who, when, artifact hashes).

## 6. Triggers that would reopen the commercial-licence question
- A required feature needs a GPL-only Qt module (Lottie, Quick Timeline, Quick 3D, Virtual Keyboard, Graphs, ...), or WebEngine/Charts with licence terms the project cannot meet.
- The project needs static linking, a single-file binary, or a locked-down environment that prevents replacing Qt.
- Legal review concludes that the LGPL obligations cannot be satisfied for the intended distribution.
Until then: no commercial licence is purchased.
