# [QA] Phase 1: Backend API & Tool Schema Verification

> **Role:** Senior QA Automation Engineer
> **Scope:** Backend API + Tool Schema + Memory State
> **Status:** READ-ONLY (Fix ONLY critical bugs, report all issues)

---

## Context

Another agent has implemented Phase 1 of the "UI Proposals" feature. Your job is to thoroughly verify the implementation against specifications.

---

## Pre-Check

```bash
# 1. Ensure server is running
curl http://localhost:8000/api/health

# 2. Check git status
git status
git diff --stat
```

---

## Test Suite

### Test 1: Tool Registration

```bash
# Verify tool is registered
python -c "
from app.tools.registry import ToolRegistry
tools = ToolRegistry.list_tools()
print([t for t in tools if 'propose' in t.lower()])
"
```

**Expected:** `propose_ui_variants` appears in the list.

---

### Test 2: POST /api/agent/ui/propose - Valid Payload

```bash
curl -X POST http://localhost:8000/api/agent/ui/propose \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $PAR_API_TOKEN" \
  -d '{
    "target_file_path": "web/test/TestComponent.html",
    "variants": [
      {
        "id": "variant-1",
        "title": "Clean Minimal Slate",
        "description": "Uses slate colors and rounded buttons",
        "code_content": "<button class=\"bg-slate-500 hover:bg-slate-600 text-white px-4 py-2 rounded\">Option 1</button>"
      },
      {
        "id": "variant-2",
        "title": "Cyberpunk Neon",
        "description": "Uses dark background with neon pink border",
        "code_content": "<button class=\"bg-neutral-900 border border-pink-500 text-pink-500 px-4 py-2 rounded-none\">Option 2</button>"
      }
    ]
  }'
```

**Expected:** Status `200` or `201`, JSON response with `status: success`.

---

### Test 3: GET /api/agent/ui/propose - Retrieve Proposals

```bash
curl http://localhost:8000/api/agent/ui/propose \
  -H "Authorization: Bearer $PAR_API_TOKEN"
```

**Expected:** JSON matching the payload sent in Test 2.

---

### Test 4: Path Traversal Protection

```bash
curl -X POST http://localhost:8000/api/agent/ui/propose \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $PAR_API_TOKEN" \
  -d '{
    "target_file_path": "../../../etc/passwd",
    "variants": [{"id": "v1", "title": "X", "description": "X", "code_content": "X"}]
  }'
```

**Expected:** Status `400 Bad Request` with error message about invalid path.

---

### Test 5: Invalid Variant Count

```bash
# Test with only 1 variant (should require 2-3)
curl -X POST http://localhost:8000/api/agent/ui/propose \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $PAR_API_TOKEN" \
  -d '{
    "target_file_path": "web/test/Test.html",
    "variants": [{"id": "v1", "title": "X", "description": "X", "code_content": "X"}]
  }'
```

**Expected:** Status `400` or `422` with validation error.

---

### Test 6: DELETE /api/agent/ui/propose - Clear Proposals

```bash
curl -X DELETE http://localhost:8000/api/agent/ui/propose \
  -H "Authorization: Bearer $PAR_API_TOKEN"
```

**Expected:** Status `200`.

Follow with GET to verify empty:

```bash
curl http://localhost:8000/api/agent/ui/propose \
  -H "Authorization: Bearer $PAR_API_TOKEN"
```

**Expected:** `null` or empty response.

---

### Test 7: Authentication Required

```bash
# No auth token
curl -X POST http://localhost:8000/api/agent/ui/propose \
  -H "Content-Type: application/json" \
  -d '{"target_file_path": "web/test/X.html", "variants": []}'
```

**Expected:** Status `401 Unauthorized` or `403 Forbidden`.

---

### Test 8: Python Test Suite

```bash
python -m pytest tests/ -q -v
```

**Expected:** All existing tests pass. No new failures introduced.

---

## Code Quality Checks

### Check 1: Tool Implementation Pattern

```bash
# Verify tool follows existing patterns
head -50 app/tools/builtin/ui_proposals.py
```

Look for:
- Proper docstrings
- Type hints
- Error handling
- Follows pattern of other tools in `app/tools/builtin/`

### Check 2: No Hardcoded Secrets

```bash
grep -r "api_key\|password\|secret" app/tools/builtin/ui_proposals.py app/api/routes/ui_proposals.py
```

**Expected:** No results (or only safe defaults/env var references).

### Check 3: Input Validation

Verify path validation logic:

```bash
grep -A5 "workspace\|WORKSPACE" app/api/routes/ui_proposals.py
```

---

## Checklist

| Item | Pass | Fail | Notes |
|------|------|------|-------|
| Tool registered | | | |
| POST propose (valid) | | | |
| GET propose | | | |
| Path traversal blocked | | | |
| Variant count validation | | | |
| DELETE propose | | | |
| Auth required | | | |
| pytest passes | | | |
| Code follows patterns | | | |
| No hardcoded secrets | | | |

---

## Output Format

```
## QA Report: Phase 1 Backend API

### Status: PASS / FAIL

### Test Results:
| Test | Result | Notes |
|------|--------|-------|
| Tool Registration | PASS | |
| POST Valid Payload | PASS | |
| GET Proposals | PASS | |
| Path Traversal | PASS | |
| Variant Validation | PASS | |
| DELETE Proposals | PASS | |
| Auth Required | PASS | |
| pytest Suite | PASS | X passed, Y failed |

### Issues Found:
1. [Description of issue]
2. [Description of issue]

### Code Quality:
- Pattern compliance: GOOD / NEEDS FIX
- Security: GOOD / NEEDS FIX

### Recommendation:
[ ] Ready for Phase 2
[ ] Needs fixes before Phase 2

### Fix Required (if any):
1. [Specific fix needed]
2. [Specific fix needed]
```
