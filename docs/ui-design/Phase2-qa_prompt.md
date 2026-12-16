# [QA] Phase 2: Frontend Preview Panel & Iframe Verification

> **Role:** Senior QA Engineer (Browser Testing Specialist)
> **Scope:** UI Preview Panel + Iframe Sandbox + Variant Selector
> **Status:** READ-ONLY (Report issues, suggest fixes)

---

## Context

Phase 2 has been implemented. The frontend now has a Preview panel with an isolated iframe for viewing UI variants. Your job is to verify the UI works correctly.

---

## Pre-Check

```bash
# 1. Start dev server if not running
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 2. Check server health
curl http://localhost:8000/api/health
```

---

## Browser Testing (Manual + DevTools)

### Open the UI
Navigate to: `http://localhost:8000/ui/`

### Test 1: Preview Tab Exists

**Steps:**
1. Open browser DevTools (F12)
2. Look at the right sidebar tabs
3. Verify "Preview" tab exists beside "Files" tab

**Expected:**
- [ ] Preview tab visible in right sidebar
- [ ] Tab has proper styling (consistent with other tabs)
- [ ] No console errors on page load

---

### Test 2: Preview Tab Shows Empty State

**Steps:**
1. Click on "Preview" tab
2. Observe the content

**Expected:**
- [ ] Shows empty state message (e.g., "No active proposals")
- [ ] Clean, styled layout
- [ ] No console errors

---

### Test 3: Proposals Appear via API Trigger

**Steps:**
1. Open browser DevTools Console
2. Run this to inject mock proposals:

```javascript
// Via fetch
fetch('/api/agent/ui/propose', {
  method: 'POST',
  headers: {
    'Content-Type': 'application/json',
    'Authorization': 'Bearer ' + localStorage.getItem('api_token')
  },
  body: JSON.stringify({
    target_file_path: 'web/test/TestComponent.html',
    variants: [
      {
        id: 'variant-1',
        title: 'Clean Minimal Slate',
        description: 'Uses slate colors and rounded buttons',
        'code_content': '<button class="bg-slate-500 hover:bg-slate-600 text-white px-4 py-2 rounded">Option 1</button>'
      },
      {
        id: 'variant-2',
        title: 'Cyberpunk Neon',
        description: 'Dark background with neon pink border',
        'code_content': '<button class="bg-neutral-900 border border-pink-500 text-pink-500 px-4 py-2 rounded-none">Option 2</button>'
      }
    ]
  })
});
```

3. Wait up to 2 seconds (polling interval)
4. Observe if Preview tab auto-activates

**Expected:**
- [ ] Preview tab auto-activates when proposals arrive
- [ ] Variant cards/buttons appear with correct titles
- [ ] Descriptions are displayed
- [ ] No console errors

---

### Test 4: Variant Selection Updates Iframe

**Steps:**
1. Click on "Option 1" variant card
2. Observe the iframe content
3. Click on "Option 2" variant card
4. Observe the iframe content

**Expected:**
- [ ] Clicking variant updates selection state (visual highlight)
- [ ] Iframe content changes to show selected variant
- [ ] Tailwind classes render correctly (styled buttons)
- [ ] No console errors

---

### Test 5: Iframe Isolation

**Steps:**
1. Inspect the iframe element in DevTools Elements panel
2. Check the iframe's internal document
3. Verify the `src` attribute (should be `about:blank` or empty)
4. Check if Tailwind CDN is injected in iframe's `<head>`

**Expected:**
- [ ] Iframe has no `src` attribute (content written via JS)
- [ ] Tailwind CDN script exists in iframe's `<head>`: `https://cdn.tailwindcss.com`
- [ ] Iframe styles do NOT leak to main app
- [ ] Main app styles do NOT affect iframe content

**Specific Check:**
```javascript
// In DevTools Console, verify iframe isolation
const iframe = document.getElementById('preview-iframe');
const iframeDoc = iframe.contentDocument || iframe.contentWindow.document;
console.log('Tailwind in iframe:', iframeDoc.querySelector('script[src*="tailwind"]'));
```

---

### Test 6: Theme Support

**Steps:**
1. Toggle the app theme (dark/light mode)
2. Check if iframe background updates to match theme

**Expected:**
- [ ] Dark theme: iframe has dark background
- [ ] Light theme: iframe has light/white background
- [ ] Transition is smooth

---

### Test 7: Feedback Box

**Steps:**
1. Locate the feedback textarea
2. Type: "Make the buttons larger"
3. Click "Send" button
4. Observe what happens

**Expected:**
- [ ] Feedback input exists at bottom of Preview panel
- [ ] Message is sent to chat/agent
- [ ] Input clears after sending
- [ ] No console errors

---

### Test 8: No Page Scroll

**Steps:**
1. Try to scroll the main page

**Expected:**
- [ ] Page does NOT scroll
- [ ] Only `#chat` container scrolls (if it has content)
- [ ] Preview panel content scrolls within its bounds

---

### Test 9: Responsive Layout

**Steps:**
1. Resize browser window to various widths
2. Check Preview panel at different sizes

**Expected:**
- [ ] Panel adapts to available space
- [ ] No horizontal overflow
- [ ] Variant cards stack or resize gracefully

---

### Test 10: No Regressions

**Steps:**
1. Test existing features:
   - Send chat message
   - Check Files tab
   - Verify agent responses

**Expected:**
- [ ] Chat still works
- [ ] Files tab unchanged
- [ ] All existing features work as before

---

## Console Verification

Open DevTools Console and run:

```javascript
// Check for errors
console.log('Console errors:', window.console.error.count || 'none');

// Check preview module exists
console.log('PreviewModule exists:', typeof PreviewModule !== 'undefined');

// Check polling
console.log('Polling active:', !!window.previewPollingInterval);
```

**Expected:** No error count > 0, PreviewModule exists, polling is active.

---

## Network Verification

Open DevTools Network tab and verify:

- [ ] GET requests to `/api/agent/ui/propose` happening every ~2 seconds
- [ ] No failed requests (all 200 OK)
- [ ] No CORS errors

---

## Checklist

| Item | Pass | Fail | Notes |
|------|------|------|-------|
| Preview tab visible | | | |
| Empty state shown | | | |
| Proposals appear | | | |
| Auto-activate tab | | | |
| Variant cards render | | | |
| Selection updates iframe | | | |
| Tailwind renders in iframe | | | |
| Iframe isolated | | | |
| Theme support | | | |
| Feedback box works | | | |
| No page scroll | | | |
| Responsive layout | | | |
| No regressions | | | |
| No console errors | | | |

---

## Output Format

```
## QA Report: Phase 2 Frontend Preview

### Status: PASS / FAIL

### UI Screenshot:
[Attach or describe screenshot]

### Console Errors: X

### Test Results:
| Test | Result | Notes |
|------|--------|-------|
| Preview Tab | PASS | |
| Auto-activate | PASS | |
| Variant Selection | PASS | |
| Iframe Content | PASS | |
| Iframe Isolation | PASS | |
| Theme Support | PASS | |
| Feedback Box | PASS | |
| No Regressions | PASS | |

### Issues Found:
1. [Description]
2. [Description]

### Network:
- Polling: Active / Inactive
- Failed requests: X

### Recommendation:
[ ] Ready for Phase 3
[ ] Needs fixes before Phase 3

### Fix Suggestions:
1. [Specific fix]
2. [Specific fix]
```
