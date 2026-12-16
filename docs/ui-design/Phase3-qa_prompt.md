# [QA] Phase 3: Confirm Action & File Overwrite E2E Verification

> **Role:** Senior QA Engineer (E2E Testing Specialist)
> **Scope:** Confirm API + File Write + Backup + Success UI
> **Status:** READ-ONLY (Report issues, DO NOT fix production code)

---

## Context

Phase 3 completes the "UI Proposals" feature. Users can now confirm and apply a variant, which writes to disk with backup. Your job is to verify the full E2E flow works safely.

---

## Pre-Check

```bash
# 1. Start dev server
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 2. Verify health
curl http://localhost:8000/api/health

# 3. Create a test file
mkdir -p web/test
echo '<button>Original Content</button>' > web/test/TargetComponent.html

# 4. Git status (will check later)
git status
```

---

## Test Suite

### Test 1: API - Confirm Endpoint Exists

```bash
curl -X POST http://localhost:8000/api/agent/ui/confirm \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $PAR_API_TOKEN" \
  -d '{"variant_id": "test-1", "target_file_path": "web/test/TargetComponent.html"}'
```

**Expected:**
- Status `400` or `404` (no active proposals yet) - NOT 500
- Response has structured error message

---

### Test 2: E2E - Full Confirmation Flow

#### Step 2.1: Setup Proposals

```bash
curl -X POST http://localhost:8000/api/agent/ui/propose \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $PAR_API_TOKEN" \
  -d '{
    "target_file_path": "web/test/TargetComponent.html",
    "variants": [
      {
        "id": "variant-1",
        "title": "Blue Button",
        "description": "Primary blue button style",
        "code_content": "<button class=\"bg-blue-500 hover:bg-blue-600 text-white px-4 py-2 rounded\">Blue Button</button>"
      },
      {
        "id": "variant-2",
        "title": "Green Button",
        "description": "Success green button style",
        "code_content": "<button class=\"bg-green-500 hover:bg-green-600 text-white px-4 py-2 rounded\">Green Button</button>"
      }
    ]
  }'
```

**Expected:** Status `201`

#### Step 2.2: Verify Proposals Stored

```bash
curl http://localhost:8000/api/agent/ui/propose \
  -H "Authorization: Bearer $PAR_API_TOKEN"
```

**Expected:** JSON with `variant-1` and `variant-2`

#### Step 2.3: Confirm Variant 1

```bash
curl -X POST http://localhost:8000/api/agent/ui/confirm \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $PAR_API_TOKEN" \
  -d '{"variant_id": "variant-1", "target_file_path": "web/test/TargetComponent.html"}'
```

**Expected:**
- Status `200`
- Response: `{ "status": "success", "message": "...", "backup_path": "..." }`

#### Step 2.4: Verify File Changed

```bash
cat web/test/TargetComponent.html
```

**Expected:**
- Content is now: `<button class="bg-blue-500...">Blue Button</button>`
- NOT original content

#### Step 2.5: Verify Backup Created

```bash
# Check for .bak file or .backups directory
ls -la web/test/
ls -la .backups/ui-proposals/ 2>/dev/null || echo "No .backups directory"
```

**Expected:**
- Backup file exists (either `TargetComponent.html.bak` OR timestamped backup in `.backups/`)

#### Step 2.6: Proposals Cleared

```bash
curl http://localhost:8000/api/agent/ui/propose \
  -H "Authorization: Bearer $PAR_API_TOKEN"
```

**Expected:** `null` or empty response

---

### Test 3: Invalid Variant ID

```bash
# Setup proposals first
curl -X POST http://localhost:8000/api/agent/ui/propose \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $PAR_API_TOKEN" \
  -d '{"target_file_path": "web/test/TargetComponent.html", "variants": [{"id": "variant-1", "title": "X", "description": "X", "code_content": "X"}, {"id": "variant-2", "title": "Y", "description": "Y", "code_content": "Y"}]}'

# Try to confirm non-existent variant
curl -X POST http://localhost:8000/api/agent/ui/confirm \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $PAR_API_TOKEN" \
  -d '{"variant_id": "variant-999", "target_file_path": "web/test/TargetComponent.html"}'
```

**Expected:** Status `404` with error message

---

### Test 4: Path Traversal Blocked

```bash
curl -X POST http://localhost:8000/api/agent/ui/confirm \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $PAR_API_TOKEN" \
  -d '{"variant_id": "variant-1", "target_file_path": "../../../etc/passwd"}'
```

**Expected:** Status `400` with security error message

---

### Test 5: Authentication Required

```bash
curl -X POST http://localhost:8000/api/agent/ui/confirm \
  -H "Content-Type: application/json" \
  -d '{"variant_id": "variant-1", "target_file_path": "web/test/TargetComponent.html"}'
```

**Expected:** Status `401` or `403`

---

### Test 6: Browser UI Test - Toast Notification

**Steps:**
1. Open `http://localhost:8000/ui/`
2. Open DevTools Console
3. Inject proposals:

```javascript
fetch('/api/agent/ui/propose', {
  method: 'POST',
  headers: {
    'Content-Type': 'application/json',
    'Authorization': 'Bearer ' + localStorage.getItem('api_token')
  },
  body: JSON.stringify({
    target_file_path: 'web/test/TargetComponent.html',
    variants: [
      { id: 'variant-1', title: 'Style A', description: 'First style', code_content: '<button class="bg-red-500 text-white px-4 py-2">Red</button>' },
      { id: 'variant-2', title: 'Style B', description: 'Second style', code_content: '<button class="bg-yellow-500 text-black px-4 py-2">Yellow</button>' }
    ]
  })
});
```

4. Select a variant
5. Click "Confirm & Apply" button
6. Observe toast notification

**Expected:**
- [ ] Toast appears with success message
- [ ] Toast has green background
- [ ] Toast shows backup path
- [ ] Toast auto-dismisses after ~4 seconds
- [ ] Preview panel returns to empty state

---

### Test 7: Browser - Error Toast

**Steps:**
1. Setup proposals
2. Manually delete the target file (simulate error case)
3. Try to confirm

```bash
rm web/test/TargetComponent.html
```

Then in browser, try to confirm.

**Expected:**
- [ ] Error toast appears (red/orange)
- [ ] Proposals NOT cleared (user can retry)
- [ ] Error message is helpful

---

### Test 8: Git Integration (If Implemented)

```bash
# Check if file was staged
git status web/test/TargetComponent.html
```

**Expected:**
- [ ] File shows as modified (if git integration working)
- [ ] OR: File shows as modified but not staged (if no auto-stage)

---

### Test 9: Rollback Capability

**Steps:**
1. Check backup file exists from Test 2
2. Manually restore from backup:

```bash
# If simple .bak:
cp web/test/TargetComponent.html.bak web/test/TargetComponent.html

# OR if timestamped backup:
cp .backups/ui-proposals/TargetComponent.html.*.bak web/test/TargetComponent.html
```

3. Verify original content restored

**Expected:**
- [ ] Backup file contains original content
- [ ] Restoration works correctly

---

### Test 10: Cleanup

```bash
# Clean up test files
rm -rf web/test/
rm -rf .backups/ui-proposals/

# Revert git changes if needed
git checkout -- web/

# Run tests
python -m pytest tests/ -q
```

**Expected:** All tests pass, no regressions

---

## Checklist

| Item | Pass | Fail | Notes |
|------|------|------|-------|
| Confirm endpoint exists | | | |
| Valid confirm succeeds | | | |
| File content updated | | | |
| Backup created | | | |
| Proposals cleared after confirm | | | |
| Invalid variant returns 404 | | | |
| Path traversal blocked | | | |
| Auth required | | | |
| Success toast shown | | | |
| Error toast shown | | | |
| Rollback works | | | |
| No regressions (pytest) | | | |

---

## Output Format

```
## QA Report: Phase 3 Confirm & Overwrite

### Status: PASS / FAIL

### E2E Test Results:
| Test | Result | Notes |
|------|--------|-------|
| Confirm API | PASS | |
| File Overwrite | PASS | |
| Backup Created | PASS | |
| Path Security | PASS | |
| Toast Notifications | PASS | |
| Rollback | PASS | |

### Backup Strategy Verified:
- [ ] Simple .bak files
- [ ] Timestamped .backups directory

### Files Changed:
- web/test/TargetComponent.html: MODIFIED
- Backup location: [path]

### pytest Results:
X passed, Y failed

### Issues Found:
1. [Description]
2. [Description]

### Security Assessment:
- Path validation: SECURE / NEEDS FIX
- Auth enforcement: SECURE / NEEDS FIX
- Backup safety: SECURE / NEEDS FIX

### Recommendation:
[ ] Feature Complete - Ready for Release
[ ] Needs Fixes Before Release
[ ] Critical Issues Found

### Required Fixes:
1. [Specific fix]
2. [Specific fix]
```
