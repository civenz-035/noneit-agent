# [IMPLEMENTATION] Phase 1: Backend API & Tool Schema for "UI Proposals"

> **Role:** Expert AI Backend Engineer
> **Scope:** Backend API + Tool Schema + Memory State ONLY
> **Depends On:** None (Foundation Phase)

---

## Context & Tech Stack

This is the `personal-agent` repository - a modular agent runtime with:

- **Backend:** Python 3.10+, FastAPI, SQLite
- **Frontend:** Vanilla HTML/CSS/JS (NO build step, NO CDN in production)
- **UI Location:** `web/` directory, served at `/ui/`
- **API Routes:** `app/api/routes/`
- **Tools:** `app/tools/` with registry + builtin tools
- **Key Constraint:** UI has **no build step** and **no CDN** for production

---

## Objective

Implement the backend foundation so that the agent can propose UI changes with multiple variants for user preview and selection.

---

## Tasks

### Task 1: Create the Agent Tool (`propose_ui_variants`)

**Location:** `app/tools/builtin/ui_proposals.py`

```python
# Tool Schema:
Name: propose_ui_variants
Description: "Proposes 2-3 UI design variants (HTML/Tailwind) for a target file so the user can preview and compare them before applying."

Arguments:
  - target_file_path: (string, required) Path of the file to be modified.
  - variants: (array, required) List of 2-3 proposed options, each containing:
    - id: (string, required) Unique identifier (e.g., "variant-1")
    - title: (string, required) Short descriptive title
    - description: (string, required) Explanation of the design
    - code_content: (string, required) The full HTML/Tailwind code
```

**Implementation Requirements:**
- Register tool in `app/tools/registry.py`
- Follow existing tool patterns (see `app/tools/builtin/` for examples)
- Support Bearer auth with ADMIN role

---

### Task 2: Implement Memory State for Active Proposals

**Location:** `app/memory/ui_proposals.py` (new file)

Create a lightweight in-memory storage (or SQLite table) to hold "active proposals":

```python
class UIProposalStore:
    """Stores active UI proposals for preview."""
    
    def save_proposal(self, target_file_path: str, variants: list) -> None: ...
    def get_proposal(self) -> Optional[dict]: ...
    def clear_proposal(self) -> None: ...
```

---

### Task 3: Create FastAPI Endpoints

**Location:** `app/api/routes/ui_proposals.py` (new file)

#### `POST /api/agent/ui/propose`

- **Request Body:** Matches tool schema above
- **Validation:**
  - `target_file_path` must be within the safe workspace directory
  - Reject directory traversal (e.g., `../../etc/passwd`) with `400 Bad Request`
  - Validate `variants` array has 2-3 items with required fields
- **Response:** `201 Created` with `{ "status": "success", "proposal_id": "..." }`

#### `GET /api/agent/ui/propose`

- **Response:** Current active proposals or `null` if none

#### `DELETE /api/agent/ui/propose`

- **Response:** `200 OK` - Clears current proposals

---

### Task 4: Register Routes

**Location:** `app/main.py`

```python
from app.api.routes.ui_proposals import router as ui_proposals_router
app.include_router(ui_proposals_router, prefix="/api/agent/ui", tags=["ui-proposals"])
```

---

## Validation Checklist (Self-Verify Before Reporting Done)

- [ ] Tool `propose_ui_variants` registered and callable
- [ ] `POST /api/agent/ui/propose` accepts valid payloads (201)
- [ ] `POST /api/agent/ui/propose` rejects invalid paths (400)
- [ ] `GET /api/agent/ui/propose` returns stored proposals
- [ ] `DELETE /api/agent/ui/propose` clears proposals
- [ ] No regressions in `python -m pytest`
- [ ] API follows existing auth patterns (Bearer token)

---

## Files to Create/Modify

| File | Action |
|------|--------|
| `app/tools/builtin/ui_proposals.py` | Create |
| `app/memory/ui_proposals.py` | Create |
| `app/api/routes/ui_proposals.py` | Create |
| `app/tools/registry.py` | Modify (register tool) |
| `app/main.py` | Modify (add router) |

---

## Constraints

1. **NO frontend changes** in this phase
2. **NO CDN references** - Tailwind CDN injection is for iframe preview only (Phase 2)
3. Follow existing patterns in `app/tools/builtin/` and `app/api/routes/`
4. All routes require Bearer token (ADMIN role)

---

## Success Report Format

When done, report:

```
## Phase 1 Complete

### Files Created:
- [list with line counts]

### Files Modified:
- [list with brief changes]

### Test Results:
- [pytest output summary]

### Manual Verification:
- [curl commands to test endpoints]

### Ready for Phase 2: YES/NO
```
