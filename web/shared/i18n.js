/* Tiny i18n layer: JSON dictionaries, remembered language, RTL/LTR flipping. */
const LANG_KEY = "wa3y_lang";
const SUPPORTED = ["ar-TN", "fr", "en"];
const LOCALES = { "ar-TN": "ar-TN", fr: "fr-FR", en: "en-GB" };
const DIRS = { "ar-TN": "rtl", fr: "ltr", en: "ltr" };

let dict = {};
let lang = "ar-TN";
let listeners = new Set();

export function currentLang() { return lang; }
export function currentDir() { return DIRS[lang] || "ltr"; }
export function locale() { return LOCALES[lang] || "fr-FR"; }

export function t(key, vars = {}) {
  const value = dict[key] ?? key;
  return String(value).replace(/\{(\w+)\}/g, (_, k) => (vars[k] ?? `{${k}}`));
}

export async function initI18n(preferred) {
  const saved = preferred || localStorage.getItem(LANG_KEY);
  lang = SUPPORTED.includes(saved) ? saved : "ar-TN";
  await load(lang);
  applyDocument();
  return lang;
}

async function load(code) {
  try {
    const res = await fetch(`/static/i18n/${code === "ar-TN" ? "ar" : code}.json`, { cache: "no-cache" });
    if (!res.ok) throw new Error("i18n load failed");
    dict = await res.json();
  } catch {
    dict = {};
  }
}

export async function setLang(code) {
  if (!SUPPORTED.includes(code) || code === lang) return;
  lang = code;
  localStorage.setItem(LANG_KEY, code);
  await load(code);
  applyDocument();
  applyStatic();
  listeners.forEach((fn) => fn(lang, currentDir()));
}

export function onLangChange(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function applyDocument() {
  document.documentElement.lang = lang === "ar-TN" ? "ar" : lang;
  document.documentElement.dir = currentDir();
  document.body?.setAttribute("dir", currentDir());
}

export function applyStatic(root = document) {
  root.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = t(el.dataset.i18n);
  });
  root.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    el.setAttribute("placeholder", t(el.dataset.i18nPlaceholder));
  });
  root.querySelectorAll("[data-i18n-aria]").forEach((el) => {
    el.setAttribute("aria-label", t(el.dataset.i18nAria));
  });
}

export function languageSwitcher(select, onChange) {
  if (!select) return;
  select.innerHTML = [
    ["ar-TN", "العربية / الدارجة"],
    ["fr", "Français"],
    ["en", "English"],
  ].map(([value, label]) => `<option value="${value}">${label}</option>`).join("");
  select.value = lang;
  select.addEventListener("change", async () => {
    await setLang(select.value);
    onChange?.(lang);
  });
}

export function fmtDate(iso, opts = { weekday: "long", day: "numeric", month: "long" }) {
  if (!iso) return "—";
  const d = new Date(`${iso}T12:00:00`);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat(locale(), opts).format(d);
}

export function fmtDateTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat(locale(), {
    day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
  }).format(d);
}

export function fmtNumber(value, digits = 1) {
  if (value === null || value === undefined || value === "") return "—";
  return new Intl.NumberFormat(locale(), { maximumFractionDigits: digits }).format(value);
}

export function isRTL() { return currentDir() === "rtl"; }
