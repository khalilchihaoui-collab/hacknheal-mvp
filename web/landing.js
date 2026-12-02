/* Landing: role choice, value proposition, no hype. */
import { api } from "./shared/api.js";
import { applyStatic, initI18n, languageSwitcher, t } from "./shared/i18n.js";

const $ = (sel) => document.querySelector(sel);

function setTitle() {
  document.title = `${t("brand")} · ${t("landing_title")}`;
}

async function boot() {
  await initI18n();
  applyStatic();
  setTitle();
  languageSwitcher($("#langSelect"), () => {
    applyStatic();
    setTitle();
  });
  try {
    const b = await api("/api/brand");
    if (b.name) $("#brandName").textContent = b.name;
    if (b.logo) {
      const img = $("#logo");
      img.src = b.logo;
      img.hidden = false;
    }
  } catch { /* brand is optional */ }
}

boot();
