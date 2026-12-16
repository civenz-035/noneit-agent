# [IMPLEMENTATION] Phase 3: Confirm Action & Safe File Overwrite with Backup

> **Role:** Expert AI Full-Stack Engineer  
> **Scope:** Confirm API + File Write + Backup + Success UI
> **Depends On:** Phase 1 & 2 (Both must be complete)

---

## Context & Tech Stack

- **Backend:** Python 3.10+, FastAPI, SQLite
- **Frontend:** Vanilla HTML/CSS/JS
- **Workspace:** `WORKSPACE_ROOT` from `app/config.py`
- **Key File:** Target file must be within workspace sandbox

---

## Objective

Implement the "Confirm & Apply" action that safely overwrites the target file with the selected variant, creates a backup, and shows success feedback.

---

## Tasks

### Task 1: Backend - Confirm & Overwrite API

**Location:** `app/api/routes/ui_proposals.py`

#### `POST /api/agent/ui/confirm`

**Request Body:**
```json
{
  "variant_id": "variant-1",
  "target_file_path": "web/src/components/MyButton.tsx"
}
```

**Implementation:**

```python
@router.post("/confirm")
async def confirm_proposal(
    request: ConfirmRequest,
    current_user: str = Depends(require_admin)
):
    """
    Confirm and apply a UI proposal variant.
    
    Safety Steps:
    1. Validate target path is within workspace
    2. Verify proposal exists in memory
    3. Find variant by ID
    4. Create backup of original file
    5. Write new content
    6. Clear active proposals
    7. Return success with backup path
    """
```

**Safety Features:**
- Path validation: Must start with `WORKSPACE_ROOT` (no traversal)
- Backup: Copy original to `{filename}.bak` or `.backup/{filename}.{timestamp}.bak`
- Atomic write: Write to temp file first, then rename

**Response:**
```json
{
  "status": "success",
  "message": "UI applied successfully",
  "backup_path": "web/src/components/MyButton.tsx.bak",
  "target_file": "web/src/components/MyButton.tsx"
}
```

**Error Cases:**
- `404` - No active proposals or variant not found
- `400` - Invalid path (outside workspace)
- `403` - File write protected
- `500` - Write failure (with rollback attempt)

---

### Task 2: Backup Strategy

**Option A: Simple .bak file**

```python
def create_backup(file_path: str) -> str:
    """Create backup file in same directory."""
    backup_path = f"{file_path}.bak"
    shutil.copy2(file_path, backup_path)
    return backup_path
```

**Option B: Timestamped backup directory (Recommended)**

```python
def create_backup(file_path: str) -> str:
    """Create timestamped backup in .backups directory."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = Path(file_path).name
    backup_dir = Path(WORKSPACE_ROOT) / ".backups" / "ui-proposals"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f"{filename}.{timestamp}.bak"
    shutil.copy2(file_path, backup_path)
    return str(backup_path)
```

---

### Task 3: Git Integration (Optional Enhancement)

If the file is in a git repo, auto-stage the change:

```python
def git_stage_if_repo(file_path: str) -> bool:
    """Stage file in git if we're in a repo."""
    try:
        subprocess.run(["git", "add", file_path], check=True, capture_output=True)
        return True
    except (subprocess.SubprocessError, FileNotFoundError):
        return False
```

---

### Task 4: Frontend - Confirm Button Handler

**Location:** `web/js/preview.js`

```javascript
async function confirmAndApply() {
  if (!activeProposals || !selectedVariantId) {
    showToast('Please select a variant first', 'warning');
    return;
  }

  const btn = document.getElementById('confirm-btn');
  btn.disabled = true;
  btn.textContent = 'Applying...';

  try {
    const response = await fetch('/api/agent/ui/confirm', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${API_TOKEN}`
      },
      body: JSON.stringify({
        variant_id: selectedVariantId,
        target_file_path: activeProposals.target_file_path
      })
    });

    const result = await response.json();

    if (response.ok) {
      showToast(`UI applied! Backup saved to ${result.backup_path}`, 'success');
      clearProposals();
      // Optionally: refresh files panel to show updated content
    } else {
      showToast(`Error: ${result.detail}`, 'error');
    }
  } catch (err) {
    showToast(`Network error: ${err.message}`, 'error');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Confirm & Apply';
  }
}
```

---

### Task 5: Frontend - Toast Notification System

**Location:** `web/js/preview.js` or `web/js/app.js`

```javascript
function showToast(message, type = 'info') {
  const toast = document.createElement('div');
  toast.className = `toast toast-${type}`;
  toast.textContent = message;
  
  document.getElementById('toast-container').appendChild(toast);
  
  // Auto-remove after 4 seconds
  setTimeout(() => {
    toast.classList.add('fade-out');
    setTimeout(() => toast.remove(), 300);
  }, 4000);
}
```

**Location:** `web/index.html` (add container)

```html
<div id="toast-container" class="toast-container"></div>
```

**Location:** `web/css/app.css`

```css
.toast-container {
  position: fixed;
  bottom: 20px;
  right: 20px;
  z-index: 1000;
}

.toast {
  padding: 12px 20px;
  border-radius: 8px;
  margin-top: 8px;
  animation: slideIn 0.3s ease;
}

.toast-success { background: #10b981; color: white; }
.toast-error { background: #ef4444; color: white; }
.toast-warning { background: #f59e0b; color: white; }

.toast.fade-out { animation: fadeOut 0.3s ease forwards; }
```

---

### Task 6: Clear Proposals State

**Location:** `web/js/preview.js`

```javascript
function clearProposals() {
  activeProposals = null;
  selectedVariantId = null;
  
  // Clear UI
  document.getElementById('preview-tab').innerHTML = `
    <div class="empty-state">
      <p>No active proposals</p>
    </div>
  `;
  
  // Optionally switch back to Files tab
  switchToTab('files');
}
```

---

### Task 7: Error Handling

**Backend:**

- Catch `PermissionError` for write-protected files
- Catch `FileNotFoundError` for missing target
- Always attempt rollback on failure

**Frontend:**

- Disable button during operation
- Show specific error messages
- Don't clear proposals on error (user may want to retry)

---

## Validation Checklist (Self-Verify Before Reporting Done)

- [ ] `POST /api/agent/ui/confirm` returns 200 on success
- [ ] Target file is correctly overwritten
- [ ] Backup file is created
- [ ] Invalid path returns 400 with error message
- [ ] Missing variant returns 404
- [ ] Toast notification appears on success
- [ ] Toast notification appears on error
- [ ] Proposals cleared after successful confirm
- [ ] Proposals NOT cleared on error
- [ ] No regressions in `python -m pytest`
- [ ] Manual E2E test passes

---

## Files to Create/Modify

| File | Action |
|------|--------|
| `app/api/routes/ui_proposals.py` | Modify (add confirm endpoint) |
| `web/js/preview.js` | Modify (add confirm handler) |
| `web/index.html` | Modify (add toast container) |
| `web/css/app.css` | Modify (add toast styles) |

---

## E2E Test Scenario

```
1. Start dev server: python -m uvicorn app.main:app --port 8000
2. Open browser: http://localhost:8000/ui/
3. Via API, create proposals for a test file
4. Select variant in Preview panel
5. Click "Confirm & Apply"
6. Verify:
   - Toast shows success message
   - Target file has new content
   - Backup file exists
   - Preview panel returns to empty state
```

---

## Success Report Format

When done, report:

```
## Phase 3 Complete

### Files Modified:
- app/api/routes/ui_proposals.py (added confirm endpoint)
- web/js/preview.js (added confirm handler)
- web/index.html (added toast container)
- web/css/app.css (added toast styles)

### Test Results:
- pytest: [X] passed, [Y] failed
- Manual E2E: PASS/FAIL

### Backup Strategy Used:
- [ ] Simple .bak file
- [x] Timestamped .backups directory

### Feature Complete: YES/NO
### Ready for QA: YES/NO
```
