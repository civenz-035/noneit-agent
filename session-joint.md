# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-29 04:50 · commit `2fbf944` (master)
> **Dirty files:** 1 · **Last commit:** Merge branch 'feat/mlai-ux-phase2' (SSH server list manager) into master
> **Tests:** 639 passed, 1 skipped
<!-- HANDOFF:FACTS:END -->

## Current Status

`master` at `2fbf944` (after merging Unified Preview + SSH Inspect `59faee1`, Calm Browser-Voice Pill `fa9e893`, and SSH Server List Manager `2fbf944`) is ready to deploy as `v0.6.0`:
- **Unified Preview & Same-Origin SSH Preview** (`107b004`, `aff797a`): unified file/app preview scaling, same-origin SSH file preview route (`app/api/routes/preview_file.py`), widened TUI cancel test window (`tests/test_par_tui.py`); stray `reports/room1-unified-preview.html` removed on merge.
- **Calm Browser-Voice Fallback Pill** (`91ba91d`): polished browser-voice fallback pill and added regression tests (`tests/test_voice_fallback_pill.py`).
- **SSH Server List Manager** (`801508e`, `8031ad3`): search, TCP connectivity test, copy SSH command, JSON import/export, bulk delete (`web/js/settings_nodes_manage.js`, `tests/test_ssh_server_list_ui.py`).
- **Deterministic `/verify-ship` Gatekeeper** (`6ef8f06`): `scripts/git_ship_gate.py` (190 lines) + mirrored `.opencode/commands/verify-ship.md` and `.agents/workflows/verify-ship.md` (89 lines each) + `tests/test_git_ship_gate.py` (77 lines); enforces Windows `nul` cleanup, forbidden-file/secret radar, `< 600` lines ceiling, version parity, `ruff`, and full cross-stack suites.
- **Interactive Skills Studio** (`9875639`): Create/Edit/Delete/Import-Export `SKILL.md`, On/Off toggle in `skills_state.json`, `/<skill-id>` slash invocation, Ask-Agent helper, Standard Settings EN i18n fix, and inline Voice Settings `< Back` pane (`web/css/voice_settings.css` split out in `2b8b4f0`).
- **Encrypted Vault Secret Manager** (`eedeb66`): Fernet-encrypted `/api/vault` CRUD, key rotation, metadata notes, `${VAULT:KEY}` placeholder insertion/copy, zero plaintext leak (`tests/test_vault_crud_ux.py`).
- **UX Phase 1** (`768d942`): Fit/Phone/Tablet/Desktop preview viewport with Scale% badge (`web/js/preview_viewport.js`, `web/css/ux_pack1.css`), <=560px single-row mobile topbar, rich bilingual `+` menus, `files_ops.js` split into `files_ops_dialogs.js`.
- **UX Phase 2** (`dc93a76`): `GET/POST /api/settings/agent` for default work mode/worker + worker-router model, Settings auto-save (600 ms debounced), `providers_standard.js` split from `providers_ui.js`.
- **TUI Workspace Switching** (`5b09af8`): live local & SSH session workspace binding via `/workspace` (`par/workspace_api.py`, `par/tui/actions.py`).
- **Mobile Connectivity** (`ff3bf9f`): Android `usesCleartextTraffic` via `expo-build-properties` + remote URL query/hash stripping.
- **Repo-wide `< 600`-line modularization**: **0 violations** across all 421 tracked `.py`/`.js`/`.ts`/`.tsx`/`.css` files (excluding `web/js/locales/en.js`).

Previous status: `feat/par-cli-ux` (`554574b`) is merged into `master` (`v0.6.0`), along with the mobile remote-URL connection fix.

- **par CLI Phase 1–3 TUI** (`par/render.py`, `par/spinner.py`, `par/slash_commands.py`, `par/cli.py`, `par/tui/*`, `par/stream_clean.py`) — UTF-8 streams, Thai combining clusters, TTY markdown, `/cost`, pickers, piped stdin, full-screen Textual TUI (session tabs, approvals, output cards, markdown, autocomplete, local shell, DSML stripping); `--no-tui` / `--legacy-repl` keep the old REPL; `pyproject.toml` adds `textual>=0.80.0`.
- **Mobile remote URL fix** (`mobile/src/lib/config.ts`, `mobile/app.json`, `mobile/tests/config.test.ts`) — `normalizeBaseUrl` now strips pasted `/ui`, `/mobile/*`, and `/connect` shell paths (while keeping reverse-proxy prefixes like `/agent`); iOS `NSAppTransportSecurity` allows local/Tailscale HTTP.
- **Release v0.6.0** — Settings tabs polish, version parity (`0.6.0` across `VERSION`, root, desktop, mobile, `pyproject.toml`), `/ui/` `no-cache`, session title persistence.

## Verification

- `node scripts/run_py.js scripts/git_ship_gate.py --full` — PASS (569 tracked files clean, 428 code/CSS files `< 600` lines, `version:check` `0.6.0`, `ruff` clean, `pytest` 639 passed / 1 skipped, desktop 75/75, mobile tsc clean + 5 suites / 57 passed).

## Do First

1. Run `./deploy/deploy_lightsail.sh` on `dice-lab` and verify `noneit-agent.service` stays `active (running)`, `GET /api/health` reports `status: "ok"`, `version: "0.6.0"`, and the new `git_sha`, and `/ui/` returns `200 OK`.
2. Smoke-test Skills Studio (`/api/skills`) and Vault Manager (`/api/vault`) against the live server.
3. Rebuild standalone mobile apps (EAS) so the `expo-build-properties` cleartext config lands in the APK; confirm remote URL connect on a real phone.

## Issues / Limits

- `textual` is declared in `pyproject.toml`, not `requirements.txt`.
- Android standalone APKs built before `ff3bf9f` still block plain `http://`; rebuild to pick up `usesCleartextTraffic` via `expo-build-properties`.
- Repo-wide `< 600`-line compliance: 0 violations across all 421 tracked code/CSS files (only `web/js/locales/en.js` is exempt as the flat i18n dictionary).
- Local untracked `handoff-report.md` and ignored `scripts/deploy.{ps1,sh}` remain on the workstation only.

## Backlog

- Android build pipeline (`versionCode` 600 set in `mobile/app.json`).
- WhatsApp gateway integration test on live server.
- TUI: wire workspace picking to a real endpoint once one exists.

## Changelog

- 2026-12-29 merge: `feat/mlai-ux-phase2` (`8031ad3`) into `master` (`2fbf944`) — SSH Server List Manager (search, TCP test, copy SSH, import/export, bulk delete); resolved adjacent-line conflict in `web/js/locales/en.js` keeping both sets of keys.
- 2026-12-29 merge: `fix/voice-banner-and-branch-hygiene` (`91ba91d`) into `master` (`fa9e893`) — Calm Browser-Voice Pill polish and regression tests.
- 2026-12-29 merge: `feat/room1-unified-preview` (`107b004`, `aff797a`) into `master` (`59faee1`) — Unified Preview + same-origin SSH Inspect and widened TUI cancel test window; removed stray `reports/room1-unified-preview.html`.
- 2026-12-29 merge: `feat/skills-manager-ux` (`c3b51d1`) into `master` (`9881c76`) — moved WhatsApp channel panel inside Settings with back button; resolved 1-line selector conflict into `web/css/voice_settings.css`.
- 2026-12-29 feat(ci): add deterministic `scripts/git_ship_gate.py` + mirrored `/verify-ship` workflows (`6ef8f06`) with unit tests (`tests/test_git_ship_gate.py`); dogfooded `--full` (621 passed, 1 skipped).
- 2026-12-29 feat(skills+vault): merged `feat/skills-manager-ux` (`9875639`) + `feat/vault-manager-ux` (`eedeb66`) into `master` (`f5d3d4c`):
  - Interactive Skills Studio (`9875639`): Create/Edit/Delete/Import-Export `SKILL.md`, On/Off toggle in `skills_state.json`, `/<skill-id>` slash invocation, Ask-Agent helper, Standard Settings EN i18n fix, and inline Voice Settings `< Back` pane.
  - Encrypted Vault Secret Manager (`eedeb66`): Fernet-encrypted `/api/vault` CRUD, key rotation, metadata notes, `${VAULT:KEY}` placeholder insertion/copy, zero plaintext leak.
  - Split `web/css/voice_settings.css` (`2b8b4f0`) to keep `settings_extra.css` < 600 lines; removed 2 unused imports in `app/skills/store.py` (`87e4dbc`); guarded POSIX `0o600` stat assertion on Windows NTFS (`f5d3d4c`).
- 2026-12-28 final ship: merged `f9a005c` + `768d942` into `master`:
  - UX Phase 1 (`768d942`): Fit/Phone/Tablet/Desktop preview + Scale% badge, <=560px single-row mobile topbar, rich bilingual `+` menus, `files_ops.js` split.
  - UX Phase 2 (`dc93a76`): `/api/settings/agent` Default Mode/Worker + Settings auto-save + `providers_standard.js` split.
  - TUI Workspace Switching (`5b09af8`): live local & SSH session workspace binding via `/workspace`.
  - Mobile Connectivity (`ff3bf9f`): Android `usesCleartextTraffic` via `expo-build-properties` + URL query/hash stripping.
  - Repo-wide `< 600`-line modularization (`f9a005c`): `shared_turn.py` & test suite splits -> 0 violations across all 400+ files.
- 2026-12-28 fix(mobile): strip `/ui`, `/mobile/*`, `/connect` from remote URL; allow iOS ATS HTTP
- 2026-12-28 merge: `feat/par-cli-ux` (`554574b`) into `master` (TUI approvals, output cards, markdown, autocomplete, local shell, DSML stripping)
- 2026-12-27 feat(par): textual TUI full-screen mode with DSML sanitization (`d2e6ff0`)
- 2026-12-27 refactor(par): `/cost` renders all API errors generally (`84f6015`, `7f0cfe0`)
- 2026-12-27 feat(par): phase 2 CLI UX — `/cost`, pickers, piped stdin, model list (`f326b3d`)
- 2026-12-27 feat(par): terminal UX phase 1 (`bd6a728`, `99467cc`, `9cba0c5`)
- 2026-12-28 fix(release): Settings initial pane/auto-fetch, version badge parity, `no-cache` on `/ui/`, session title (`26d118c`)
