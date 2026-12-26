"use strict";

function openConnectionDialog({ doc, el, root, desktop, showToast }) {
  if (!desktop.connection || root.querySelector(".pw-conn-backdrop")) return;
  const back = el(doc, "div", "pw-conn-backdrop");
  const dlg = el(doc, "div", "pw-conn-dialog");
  dlg.setAttribute("role", "dialog");
  dlg.setAttribute("aria-modal", "true");
  dlg.setAttribute("aria-label", "ตั้งค่าการเชื่อมต่อเซิร์ฟเวอร์");
  const title = el(doc, "h2", "", "ตั้งค่าการเชื่อมต่อเซิร์ฟเวอร์");

  const modes = el(doc, "div", "pw-conn-modes");
  const localLabel = el(doc, "label");
  const localRadio = el(doc, "input");
  localRadio.type = "radio";
  localRadio.name = "pw-conn-mode";
  localRadio.value = "local";
  localRadio.checked = true;
  localLabel.append(localRadio, el(doc, "span", "", "เซิร์ฟเวอร์ในเครื่อง (local)"));
  const remoteLabel = el(doc, "label");
  const remoteRadio = el(doc, "input");
  remoteRadio.type = "radio";
  remoteRadio.name = "pw-conn-mode";
  remoteRadio.value = "remote";
  remoteLabel.append(remoteRadio, el(doc, "span", "", "เซิร์ฟเวอร์ระยะไกล (remote)"));
  modes.append(localLabel, remoteLabel);

  const urlField = el(doc, "label", "pw-conn-field");
  urlField.append(el(doc, "span", "", "URL ของเซิร์ฟเวอร์ระยะไกล"));
  const urlInput = el(doc, "input");
  urlInput.type = "url";
  urlInput.placeholder = "https://example.com";
  urlInput.autocomplete = "off";
  urlInput.spellcheck = false;
  urlField.append(urlInput);

  const tokenField = el(doc, "label", "pw-conn-field");
  tokenField.append(el(doc, "span", "", "โทเค็นการเข้าถึง (ไม่บังคับ)"));
  const tokenRow = el(doc, "div", "pw-conn-token-row");
  const tokenInput = el(doc, "input");
  tokenInput.type = "password";
  tokenInput.placeholder = "เว้นว่างเพื่อใช้โทเค็นเดิม";
  tokenInput.autocomplete = "off";
  const tokenToggle = el(doc, "button", "pw-conn-token-toggle", "แสดง");
  tokenToggle.type = "button";
  tokenToggle.setAttribute("aria-pressed", "false");
  tokenToggle.addEventListener("click", () => {
    const reveal = tokenInput.type === "password";
    tokenInput.type = reveal ? "text" : "password";
    tokenToggle.textContent = reveal ? "ซ่อน" : "แสดง";
    tokenToggle.setAttribute("aria-pressed", String(reveal));
  });
  tokenRow.append(tokenInput, tokenToggle);
  tokenField.append(tokenRow);

  const hint = el(doc, "p", "pw-conn-hint", "");
  const clearLabel = el(doc, "label", "pw-conn-check");
  const clearInput = el(doc, "input");
  clearInput.type = "checkbox";
  clearLabel.append(clearInput, el(doc, "span", "", "ลบโทเค็นที่บันทึกไว้"));
  const result = el(doc, "p", "pw-conn-error", "");
  result.hidden = true;

  const actions = el(doc, "div", "pw-conn-actions");
  const cancelBtn = el(doc, "button", "", "ปิด");
  cancelBtn.type = "button";
  const testBtn = el(doc, "button", "", "ทดสอบการเชื่อมต่อ");
  testBtn.type = "button";
  const saveBtn = el(doc, "button", "pw-primary", "บันทึกแล้วเชื่อมต่อ");
  saveBtn.type = "button";
  actions.append(cancelBtn, testBtn, saveBtn);

  dlg.append(title, modes, urlField, tokenField, hint, clearLabel, result, actions);
  back.appendChild(dlg);
  root.appendChild(back);
  urlInput.focus();

  const setResult = (message, ok) => {
    if (!message) {
      result.hidden = true;
      result.textContent = "";
      return;
    }
    result.hidden = false;
    result.dataset.ok = ok ? "true" : "false";
    result.textContent = message;
  };
  const close = () => back.remove();
  const payload = () => ({
    mode: remoteRadio.checked ? "remote" : "local",
    remoteUrl: urlInput.value.trim(),
    token: tokenInput.value,
    clearToken: clearInput.checked,
  });

  back.addEventListener("mousedown", (event) => {
    if (event.target === back) close();
  });
  dlg.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close();
    }
  });
  cancelBtn.addEventListener("click", close);
  testBtn.addEventListener("click", async () => {
    const data = payload();
    testBtn.disabled = true;
    setResult("กำลังทดสอบการเชื่อมต่อ…", true);
    try {
      const res = await desktop.connection.test({ remoteUrl: data.remoteUrl, token: data.token });
      if (res.ok) setResult("เชื่อมต่อเซิร์ฟเวอร์ระยะไกลสำเร็จ", true);
      else setResult((res.error && res.error.message) || "ทดสอบการเชื่อมต่อไม่สำเร็จ", false);
    } finally {
      testBtn.disabled = false;
    }
  });
  saveBtn.addEventListener("click", async () => {
    const data = payload();
    if (data.mode === "remote" && !data.remoteUrl) {
      setResult("กรุณากรอก URL ของเซิร์ฟเวอร์ระยะไกล", false);
      return;
    }
    saveBtn.disabled = true;
    try {
      const res = await desktop.connection.saveConfig(data);
      if (!res.ok) {
        setResult(res.error || "บันทึกไม่สำเร็จ", false);
        return;
      }
      close();
      showToast("บันทึกการเชื่อมต่อแล้ว กำลังสลับเซิร์ฟเวอร์…");
    } catch {
      setResult("บันทึกไม่สำเร็จ", false);
    } finally {
      saveBtn.disabled = false;
    }
  });

  desktop.connection
    .getConfig()
    .then((config) => {
      remoteRadio.checked = config.mode === "remote";
      localRadio.checked = config.mode !== "remote";
      urlInput.value = config.remoteUrl || "";
      hint.textContent = config.hasToken
        ? "มีโทเค็นบันทึกไว้แล้ว เว้นว่างเพื่อใช้โทเค็นเดิม"
        : "ยังไม่มีโทเค็นบันทึกไว้";
    })
    .catch(() => {});
}

module.exports = { openConnectionDialog };
