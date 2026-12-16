# [IMPLEMENTATION] Phase 2: Frontend Preview Panel & Isolated Iframe

> **Role:** Expert AI Frontend Engineer  
> **Scope:** UI Preview Panel + Iframe Sandbox + Variant Selector
> **Depends On:** Phase 1 (Backend API must be complete)

---

## Context & Tech Stack

- **Frontend:** Vanilla HTML/CSS/JS (NO build step, NO framework)
- **UI Location:** `web/` directory
- **Key Files:** `web/index.html`, `web/js/app.js`, `web/css/app.css`
- **Convention:** No page scroll (`100dvh`), only `#chat` scrolls
- **Theme:** Dark/light mode support existing

---

## Objective

Create the right-hand "Preview" panel where users can see and compare UI variants in an isolated iframe sandbox.

---

## Tasks

### Task 1: Create Preview Panel HTML Structure

**Location:** `web/index.html`

Add a new tab in the right sidebar (beside "Files" tab):

```html
<!-- In right panel tabs -->
<button class="tab-btn" data-tab="preview">Preview</button>

<!-- Tab content -->
<div id="preview-tab" class="tab-content hidden">
  <!-- Will be populated by JS -->
</div>
```

---

### Task 2: Create Preview Module

**Location:** `web/js/preview.js` (new file)

```javascript
/**
 * Preview Module - Manages UI proposal preview panel
 * Dependencies: None (vanilla JS)
 */

const PreviewModule = (function() {
  // State
  let activeProposals = null;
  let selectedVariantId = null;
  let refreshInterval = null;

  // DOM Elements (initialized in init())
  let container, variantSelector, iframePreview, feedbackBox;

  // Public methods
  return {
    init,
    loadProposals,
    selectVariant,
    sendFeedback,
    clearProposals
  };
})();
```

---

### Task 3: Implement Variant Selector UI

**Location:** `web/js/preview.js`

- Render clickable cards for each variant (Option 1, Option 2, Option 3)
- Display `title` and `description` from API
- Highlight selected variant
- Electro/Tactical dark theme styling

```javascript
function renderVariantSelector(variants) {
  // Create card buttons
  // On click: selectVariant(variant.id)
  // Show visual feedback for selected state
}
```

---

### Task 4: Implement Isolated Iframe Sandbox

**Location:** `web/js/preview.js`

**CRITICAL: This is the only place CDN is allowed** (for preview isolation)

```javascript
function renderInIframe(codeContent, theme) {
  const iframe = document.getElementById('preview-iframe');
  const doc = iframe.contentDocument || iframe.contentWindow.document;
  
  doc.open();
  doc.write(`
    <!DOCTYPE html>
    <html>
    <head>
      <meta charset="UTF-8">
      <script src="https://cdn.tailwindcss.com"><\/script>
      <style>
        body { 
          background: ${theme === 'dark' ? '#0f172a' : '#ffffff'};
          color: ${theme === 'dark' ? '#e2e8f0' : '#1e293b'};
          padding: 16px;
        }
      </style>
    </head>
    <body>
      ${codeContent}
    </body>
    </html>
  `);
  doc.close();
}
```

**Sandboxing Requirements:**
- Iframe must NOT affect main app styles
- Iframe must inherit current theme (dark/light)
- Iframe content is READ-ONLY (no scripts execution from user code)

---

### Task 5: Add Feedback Input Box

**Location:** `web/js/preview.js` + `web/index.html`

```html
<div class="feedback-section">
  <textarea id="feedback-input" placeholder="Type feedback to refine design..."></textarea>
  <button id="send-feedback-btn">Send Feedback</button>
</div>
```

- On send: Emit feedback to chat stream (send as user message to agent)
- Clear input after sending

---

### Task 6: Polling / State Sync

**Location:** `web/js/preview.js`

```javascript
// Poll backend for proposals every 2 seconds
function startPolling() {
  refreshInterval = setInterval(async () => {
    const response = await fetch('/api/agent/ui/propose', {
      headers: { 'Authorization': `Bearer ${API_TOKEN}` }
    });
    const data = await response.json();
    if (data && data.variants) {
      loadProposals(data);
    }
  }, 2000);
}
```

- Auto-switch to Preview tab when proposals arrive
- Stop polling when proposals are cleared

---

### Task 7: Styling

**Location:** `web/css/app.css`

```css
/* Preview Panel Styles */
#preview-tab { /* ... */ }
.variant-card { /* ... */ }
.variant-card.selected { /* ... */ }
#iframe-container { /* ... */ }
.feedback-section { /* ... */ }
```

- Match existing dark theme
- Smooth transitions for state changes
- Responsive layout

---

### Task 8: Integration

**Location:** `web/index.html`

```html
<!-- Load preview.js BEFORE app.js -->
<script src="js/preview.js"></script>
<script src="js/app.js"></script>
```

---

## Validation Checklist (Self-Verify Before Reporting Done)

- [ ] Preview tab appears in right sidebar
- [ ] Tab auto-activates when proposals arrive
- [ ] Variant cards render with title/description
- [ ] Clicking variant updates iframe content
- [ ] Iframe correctly shows Tailwind-styled preview
- [ ] Iframe is isolated (no style leaks)
- [ ] Theme (dark/light) applies to iframe
- [ ] Feedback box sends message to chat
- [ ] No console errors in browser DevTools
- [ ] No regressions in existing UI behavior

---

## Files to Create/Modify

| File | Action |
|------|--------|
| `web/js/preview.js` | Create |
| `web/index.html` | Modify (add tab + container) |
| `web/css/app.css` | Modify (add styles) |

---

## Constraints

1. **NO build step** - Pure vanilla JS
2. **NO external dependencies** (except Tailwind CDN inside iframe only)
3. **Preserve existing UI behavior** - especially `autoFollow` scroll
4. Page must NOT scroll - only `#chat` container scrolls
5. Follow existing naming conventions in `web/js/`

---

## Success Report Format

When done, report:

```
## Phase 2 Complete

### Files Created:
- web/js/preview.js ([X] lines)

### Files Modified:
- web/index.html (added preview tab)
- web/css/app.css (added [X] lines)

### Manual Verification:
- [screenshot or description of working preview panel]

### Browser Console:
- Errors: 0 / Warnings: 0

### Ready for Phase 3: YES/NO
```
