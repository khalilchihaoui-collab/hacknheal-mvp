/* Complete front/back body map, shared by patient and clinician.
 * Anatomical left/right are never mirrored for RTL: the drawing keeps its own direction.
 */
import { t } from "./i18n.js";
import { el } from "./ui.js";

let regionsPromise = null;
export function loadRegions() {
  if (!regionsPromise) {
    regionsPromise = fetch("/static/data/body-regions.json", { cache: "force-cache" })
      .then((r) => r.json())
      .catch(() => ({ front: [], back: [] }));
  }
  return regionsPromise;
}

function shapeAttrs(shape) {
  return Object.entries(shape).filter(([k]) => k !== "tag")
    .map(([k, v]) => `${k}="${v}"`).join(" ");
}

export async function mountBodyMap(container, { selected = new Set(), marked = new Set(), onChange } = {}) {
  const data = await loadRegions();
  let view = "front";
  container.innerHTML = "";
  container.classList.add("body-map");

  const toggle = el("div", { class: "body-toggle", role: "group", "aria-label": t("body_map") });
  const frontBtn = el("button", { type: "button", class: "on", text: t("body_front") });
  const backBtn = el("button", { type: "button", text: t("body_back") });
  toggle.append(frontBtn, backBtn);

  const canvas = el("div", { class: "body-canvas" });
  const picked = el("p", { class: "body-picked", "aria-live": "polite" });
  container.append(toggle, canvas, el("p", { class: "body-hint", text: t("body_hint") }), picked);

  function paint() {
    const regionData = data[view] || [];
    const shapes = regionData.map((r) => {
      const label = r.labels?.[currentKey()] || r.labels?.fr || r.id;
      const on = selected.has(r.id);
      const mk = marked.has(r.id);
      return `<${r.shape.tag} ${shapeAttrs(r.shape)} data-region="${r.id}" role="button" tabindex="0"
        aria-label="${escapeAttr(label)}" aria-pressed="${on}" class="${on ? "on" : ""} ${mk ? "marked" : ""}">
        <title>${escapeAttr(label)}</title></${r.shape.tag}>`;
    }).join("");
    canvas.innerHTML = `<svg class="body-svg" viewBox="0 0 200 380" role="group"
      aria-label="${escapeAttr(t("body_map"))}" direction="ltr">${shapes}</svg>`;
    wire();
    paintPicked();
  }

  function currentKey() {
    const lang = document.documentElement.lang || "ar";
    return lang.startsWith("ar") ? "ar" : lang.startsWith("en") ? "en" : "fr";
  }

  function paintPicked() {
    const all = [...(data.front || []), ...(data.back || [])];
    const labels = [...selected].map((id) => all.find((r) => r.id === id)?.labels?.[currentKey()]).filter(Boolean);
    picked.textContent = labels.length ? `${t("body_selected")} : ${labels.join(" · ")}` : "";
  }

  function toggleRegion(node) {
    const id = node.dataset.region;
    if (selected.has(id)) selected.delete(id);
    else selected.add(id);
    const on = selected.has(id);
    node.classList.toggle("on", on);
    node.setAttribute("aria-pressed", String(on));
    paintPicked();
    onChange?.([...selected]);
  }

  function wire() {
    canvas.querySelectorAll("[data-region]").forEach((node) => {
      node.addEventListener("click", () => toggleRegion(node));
      node.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          toggleRegion(node);
        }
      });
    });
  }

  frontBtn.addEventListener("click", () => {
    view = "front";
    frontBtn.classList.add("on"); backBtn.classList.remove("on");
    paint();
  });
  backBtn.addEventListener("click", () => {
    view = "back";
    backBtn.classList.add("on"); frontBtn.classList.remove("on");
    paint();
  });

  paint();
  return { refresh: paint, selected, marked };
}

function escapeAttr(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
