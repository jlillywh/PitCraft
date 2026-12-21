# PitCraft Changelog

All notable milestones are documented here (semantic pre-1.0 versions aligned with roadmap phases).

## [0.17.0] — 2026-12-20
### Added
- **Phase 17 — Friendly AI Blueprint Mentor:** Deterministic engineering rule engine (`mine/mentor.py`, `review_blueprint`) flagging ore sterilization beneath dumps, undersized TSFs, steep haul roads (`> 10%`), undersized 1-in-100-yr storm ponds, low pit wall FoS, and missing topsoil salvage — with plain-English student *Why it matters* cards and one-tap Blueprint fixes (`#mentor-panel`).
- **Phase 16 — Mining Engineering Depth + Engineer View:** Optimised 3D Starter/Ultimate pit shells & Lane NPV cutoff curve (`mine/optimize.py`), Queue-Aware GPS truck dispatch (`set_dispatch_mode`), Cunningham Kuz-Ram blasting fragmentation (`set_powder_factor`), Scope 1/2 Energy & Carbon Ledger (`mine/energy_blast.py`), and student-friendly Dashboard section with optional `Engineer View` toggle.
- **Phase 15 & 15a — Student Campaign Missions & Seeded Procedural Geology:** Reproducible `easy`/`standard`/`hard` block models with shareable seed codes (`AU-EASY-101`), 4-mission student campaign with 3-star scoring, plain-English results breakdown, unlock progression (`mine/missions.py`), and First-10-Min Onboarding E2E.
- **Phase 14 — 2D Blueprint Mode & Automated Staged Construction:** Two-phase blank-canvas workflow (2D planned footprints at `$0` upfront CAPEX → Stage 1 Early Works → dependency-ordered SimPy builds → unified Blueprint expansions).
- **Phase 13A–13D — Deep Local Hydrology, Pushbacks, Closure/NPV & DEM Haulage:** Seasonal climate regimes + 1-in-100-yr SCS storms + GoldSim-style SVG Water Flow Diagram, true lateral pit pushbacks & pad extensions, progressive dump rehabilitation & NPV/IRR lifecycle economics, grade-limited 3D DEM rimpull haulage, and hardened `POST /api/dem/upload`.
- **WEB_APP_STANDARDS Quality Gates (#1–#7):** Per-request nonce CSP, `innerHTML` escaping audit, human fetch error handling + `unhandledrejection` gate, WCAG `:focus-visible` & `aria-label` coverage, endpoint rate limiting (`/api/say`, `/api/command`, `/api/tool`, `/api/dem/upload`), performance/long-task audit script, and First-10-Min Onboarding E2E.

## [0.11.0] — 2026-12-19
### Added
- **Phases 1–11:** Core 3D Three.js + SimPy open-pit mine simulator (Gold, Copper, Iron), exploration drilling, pre-strip topsoil & free-dig overburden, blasting & swell, haul roads, conveyors, pipelines, processing plants, TSFs, water balance & ARD treatment, operational feedback loops, Select-to-Edit Inspector, and embedded AI tutor.
