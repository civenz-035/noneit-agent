/* Web UI login modal, session status, and logout controls. */
import { $, actions, closeMenus, t } from "./core.js";

let pendingLoginResolve = null;
let pendingPromise = null;
let lastStatus = null;

function setAuthError(message = "") {
  const node = $("#auth-error");
  if (!node) return;
  node.textContent = message;
  node.hidden = !message;
}

export function renderAuthStatus(status) {
  lastStatus = status;
  const badge = $("#auth-role-badge");
  const logoutBtn = $("#auth-logout-btn");
  if (!badge || !logoutBtn) return;

  if (!status || !status.auth_required) {
    badge.textContent = t("Local Dev (Open)");
    logoutBtn.hidden = true;
    return;
  }
  if (status.authenticated) {
    badge.textContent = status.role === "admin" ? t("Admin") : t("Reader");
    logoutBtn.hidden = false;
  } else {
    badge.textContent = t("ยังไม่ได้เข้าสู่ระบบ");
    logoutBtn.hidden = true;
  }
}

export async function checkAuthStatus() {
  try {
    const res = await fetch("/api/auth/status", { credentials: "same-origin" });
    if (!res.ok) return { auth_required: false, authenticated: true, role: "admin" };
    const data = await res.json();
    renderAuthStatus(data);
    return data;
  } catch {
    return { auth_required: false, authenticated: true, role: "admin" };
  }
}

export function openLoginModal(message = "") {
  const modal = $("#auth-modal");
  if (!modal) return Promise.resolve(false);

  setAuthError(message);
  modal.hidden = false;
  const input = $("#auth-token");
  if (input) {
    input.value = "";
    requestAnimationFrame(() => input.focus());
  }

  if (pendingPromise) return pendingPromise;
  pendingPromise = new Promise((resolve) => {
    pendingLoginResolve = resolve;
  });
  return pendingPromise;
}

export function closeLoginModal() {
  const modal = $("#auth-modal");
  if (modal) modal.hidden = true;
  setAuthError("");
}

async function handleLoginSubmit(event) {
  event.preventDefault();
  const input = $("#auth-token");
  const submitBtn = $("#auth-submit");
  const token = (input?.value || "").trim();
  if (!token) {
    setAuthError(t("กรุณากรอก Token / Passcode"));
    input?.focus();
    return;
  }

  setAuthError("");
  if (submitBtn) submitBtn.disabled = true;
  try {
    const res = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ token }),
    });
    if (!res.ok) {
      let detail = t("Token ไม่ถูกต้อง");
      try {
        const body = await res.json();
        if (body?.detail) detail = body.detail;
      } catch {
        /* keep default */
      }
      setAuthError(detail);
      input?.focus();
      return;
    }

    localStorage.removeItem("par_api_token");
    const data = await res.json();
    renderAuthStatus({
      auth_required: true,
      authenticated: true,
      role: data.role,
      subject: data.subject,
    });
    closeLoginModal();

    if (pendingLoginResolve) {
      const resolve = pendingLoginResolve;
      pendingLoginResolve = null;
      pendingPromise = null;
      resolve(true);
    }
  } catch {
    setAuthError(t("เชื่อมต่อเซิร์ฟเวอร์ไม่ได้"));
  } finally {
    if (submitBtn) submitBtn.disabled = false;
  }
}

export async function logout() {
  closeMenus();
  try {
    await fetch("/api/auth/logout", {
      method: "POST",
      credentials: "same-origin",
    });
  } catch {
    /* ignore network error on logout */
  }
  localStorage.removeItem("par_api_token");
  const status = await checkAuthStatus();
  if (status.auth_required) {
    await openLoginModal("");
  }
}

export function initAuth() {
  actions.requireAuth = () =>
    openLoginModal(t("เซสชันหมดอายุหรือยังไม่ได้เข้าสู่ระบบ"));

  const form = $("#auth-form");
  if (form) form.addEventListener("submit", handleLoginSubmit);

  const toggleBtn = $("#auth-toggle-vis");
  const input = $("#auth-token");
  if (toggleBtn && input) {
    toggleBtn.addEventListener("click", () => {
      const nextType = input.type === "password" ? "text" : "password";
      input.type = nextType;
      toggleBtn.textContent = t(nextType === "password" ? "แสดง" : "ซ่อน");
    });
  }

  const logoutBtn = $("#auth-logout-btn");
  if (logoutBtn) logoutBtn.addEventListener("click", logout);
}

// Retranslate the role badge and the show/hide label after a language switch.
document.addEventListener("par:langchange", () => {
  if (lastStatus) renderAuthStatus(lastStatus);
  const toggleBtn = $("#auth-toggle-vis");
  const input = $("#auth-token");
  if (toggleBtn && input) {
    toggleBtn.textContent = t(input.type === "password" ? "แสดง" : "ซ่อน");
  }
});
