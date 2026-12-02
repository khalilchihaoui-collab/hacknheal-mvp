/* Accessible primitives shared by both audiences. */
import { t } from "./i18n.js";

export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

export function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "html") node.innerHTML = value;
    else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
    else if (key === "dataset") Object.assign(node.dataset, value);
    else node.setAttribute(key, value);
  }
  for (const child of [].concat(children)) {
    if (child === null || child === undefined) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

let toastTimer = null;
export function toast(message, kind = "ok") {
  let host = document.getElementById("toastHost");
  if (!host) {
    host = el("div", { id: "toastHost", class: "toast-host", role: "status", "aria-live": "polite" });
    document.body.append(host);
  }
  host.innerHTML = "";
  host.append(el("div", { class: `toast toast-${kind}`, text: message }));
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { host.innerHTML = ""; }, 4200);
}

export function openDialog({ title, body, actions = [], className = "", onMount, onClose }) {
  const dialog = el("dialog", { class: `dialog ${className}`.trim() });
  const header = el("div", { class: "dialog-head" }, [
    el("h2", { text: title || "" }),
    el("button", {
      class: "icon-btn", type: "button", "aria-label": t("close"), text: "✕",
      onclick: () => closeDialog(dialog),
    }),
  ]);
  const content = el("div", { class: "dialog-body" });
  if (typeof body === "string") content.innerHTML = body;
  else if (body) content.append(body);
  const footer = el("div", { class: "dialog-actions" });
  for (const action of actions) {
    footer.append(el("button", {
      type: "button",
      class: `btn ${action.kind || "ghost"}`,
      text: action.label,
      onclick: async () => {
        const keep = action.onClick ? await action.onClick(dialog) : undefined;
        if (keep !== false && action.close !== false) closeDialog(dialog);
      },
    }));
  }
  if (!actions.length) footer.remove();
  dialog.append(header, content, footer);
  dialog.addEventListener("click", (ev) => {
    if (ev.target === dialog) closeDialog(dialog);
  });
  dialog.addEventListener("close", () => { onClose?.(); dialog.remove(); });
  document.body.append(dialog);
  dialog.showModal();
  onMount?.(dialog, content);
  const first = dialog.querySelector("input, textarea, select, button");
  first?.focus();
  return dialog;
}

export function closeDialog(dialog) {
  if (!dialog || !dialog.open) return;
  dialog.close();
}

export async function confirmDialog(message) {
  return new Promise((resolve) => {
    openDialog({
      title: t("confirm_delete"),
      body: el("p", { text: message || "" }),
      actions: [
        { label: t("cancel"), kind: "ghost", onClick: () => resolve(false) },
        { label: t("delete"), kind: "danger", onClick: () => resolve(true) },
      ],
      onClose: () => resolve(false),
    });
  });
}

export function field(label, input, hint = "") {
  const id = input.id || `f_${Math.random().toString(36).slice(2, 8)}`;
  input.id = id;
  return el("div", { class: "field" }, [
    el("label", { for: id, text: label }),
    input,
    hint ? el("p", { class: "field-hint", text: hint }) : null,
  ]);
}

export function selectField(label, options, value, attrs = {}) {
  const select = el("select", { ...attrs });
  for (const [val, text] of options) {
    select.append(el("option", { value: val, text, selected: String(val) === String(value) }));
  }
  return field(label, select);
}

export function inputField(label, value, attrs = {}) {
  return field(label, el("input", { value: value ?? "", ...attrs }));
}

export function textareaField(label, value, attrs = {}) {
  const area = el("textarea", { rows: 3, ...attrs });
  area.value = value ?? "";
  return field(label, area);
}

export function setBusy(button, busy, label) {
  if (!button) return;
  if (busy) {
    button.dataset.label = button.textContent;
    button.disabled = true;
    button.textContent = label || t("loading");
  } else {
    button.disabled = false;
    if (button.dataset.label) button.textContent = button.dataset.label;
  }
}
