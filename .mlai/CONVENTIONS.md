# Version SSOT

- Repo-root `VERSION` (SemVer) is the single source of truth for the release version.
- `scripts/version_sync.js` propagates it: `npm run version:sync`, `npm run version:check`, `npm run version -- <patch|minor|major|x.y.z>`. It writes all 4 package.json files, `mobile/app.json` expo.version, `pyproject.toml` [project] version, and `par/__init__.py __version__`.
- Python side: `app/version_info.py app_version()` reads VERSION (cached); used by `/api/health` and the FastAPI app version.
- Web UI sidebar badge `#app-version-label` refreshes live from `/api/health` (`refreshVersionBadge` in `web/js/app.js`); desktop start page reads Electron `app.getVersion()`.
- Never hardcode a version literal in code or tests; assert against the VERSION file. Guarded by `tests/test_version_sync.py`.
- Current version: 0.5.0 (commit 54f4697).
