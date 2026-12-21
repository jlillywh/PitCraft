# PitCraft Deployment Log

Staging and production deploys require explicit CEO approval (Phase 12 Heroku hosting is currently parked while local gameplay & educational depth are prioritized).

| Date (PT) | Target | Git SHA | Status | Notes |
|---|---|---|---|---|
| 2026-12-20 | `origin/main` (GitHub) | `2d6ab74` | Verified & Pushed | CEO Q2 approved push: Phases 13A–14, 15a, dev_inbox #7–#8, Quality Gaps #1–#4 (282 pytest passed, `modeler_audit.mjs` 6/6, `test_phase14_blueprint_e2e.mjs` 6/6). |
| 2026-12-20 | Local `:8001` dev server | `96b328a`+ | Live (local only) | Phases 15, 16, 17 & Quality Gaps #5–#6 verified locally; awaiting CEO approval before next `origin/main` push. |
| TBD | Staging (Heroku) | — | Parked (Phase 12) | Requires per-session isolated worlds, `gunicorn` + `WhiteNoise`, `DEBUG=0`, `pip-audit` clean, and CEO go-ahead. |
