/* Clinician review — French, LTR.  Structured blocks only; no free-form AI prose.
 *
 * The brief is the default reading surface.  The question box is secondary: it routes
 * to the same deterministic blocks, and every numeric line still carries its interval
 * and its limits.
 */
import { api } from "../shared/api.js";
import { applyStatic, fmtDate, fmtDateTime, fmtNumber, initI18n, t } from "../shared/i18n.js";
import { loadRegions, mountBodyMap } from "../shared/body-map.js";
import { openMedia } from "../shared/media.js";
import { esc, openDialog, toast } from "../shared/ui.js";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const state = {
  card: null,
  brief: null,
  entries: [],
  documents: [],
  profile: null,
  medications: [],
  diagnoses: [],
  allergies: [],
  thread: [],
  bodyFilter: new Set(),
  bodyMarked: new Set(),
  bodyApi: null,
  regionLabels: new Map(),
  mediaIndex: new Map(),
  texts: new Map(),
  translations: new Map(),
  busy: false,
};
let textSeq = 0;

const SITE_TO_REGION = {
  abdomen_l: "abdomen", abdomen_r: "abdomen",
  upper_arm_l: "arm_l", upper_arm_r: "arm_r",
  thigh_l: "thigh_l", thigh_r: "thigh_r",
};

const SEX_KEY = {
  female: "profile_sex_female", male: "profile_sex_male", intersex: "profile_sex_intersex",
  unknown: "profile_sex_unknown", prefer_not_to_say: "profile_sex_prefer",
};
const TYPE_KEY = {
  type1: "profile_type1", type2: "profile_type2", other: "profile_type_other",
  unknown: "profile_type_unknown",
};
const SOURCE_KEY = {
  patient_reported: "source_patient", doctor_confirmed: "source_doctor",
  document: "source_document", unknown: "source_unknown",
};
const SEVERITY_KEY = {
  mild: "severity_mild", moderate: "severity_moderate", severe: "severity_severe",
  unknown: "severity_unknown",
};

/* ------------------------------------------------------------------ helpers */
function value(v) {
  return v === null || v === undefined || v === "" ? "—" : String(v);
}

function storeText(text) {
  const key = `c${++textSeq}`;
  state.texts.set(key, String(text || ""));
  return key;
}

function detectLang(text) {
  const s = String(text || "");
  if (/[\u0600-\u06FF]/.test(s)) return "ar-TN";
  if (/[àâçéèêëîïôûùüÿœ]/i.test(s)) return "fr";
  return "en";
}

function langTag(source) {
  return source === "ar-TN" ? "ar" : source === "fr" ? "fr" : "en";
}

function regionLabel(id) {
  return state.regionLabels.get(id) || state.regionLabels.get(SITE_TO_REGION[id]) || id;
}

function buildMediaIndex() {
  state.mediaIndex = new Map();
  for (const entry of state.entries) {
    for (const a of entry.attachments || []) {
      if (a && a.id) state.mediaIndex.set(String(a.id), a);
    }
    for (const ev of entry.events || []) {
      for (const id of [...(ev.attachment_ids || []), ev.attachment_id]) {
        if (!id) continue;
        if (!state.mediaIndex.has(String(id))) {
          state.mediaIndex.set(String(id), { id: String(id), kind: "image", mime: "" });
        }
      }
    }
  }
  for (const doc of state.documents) {
    state.mediaIndex.set(String(doc.id), doc);
  }
}

function mediaMeta(id) {
  const meta = state.mediaIndex.get(String(id)) || {};
  const mime = meta.mime || "";
  const kind = meta.kind === "audio" || mime.startsWith("audio/") ? "audio"
    : mime.includes("pdf") || meta.kind === "document" ? "document" : "image";
  return { kind, mime, label: meta.label_fr || meta.original_name || "" };
}

function mediaButtons(ids) {
  const unique = [...new Set((ids || []).filter(Boolean).map(String))];
  return unique.map((id) => {
    const meta = mediaMeta(id);
    const label = meta.kind === "audio" ? t("clin_audio")
      : meta.kind === "document" ? t("clin_pdf") : t("clin_photo");
    const icon = meta.kind === "audio" ? "▶" : meta.kind === "document" ? "PDF" : "◉";
    return `<button type="button" class="media-chip media-token" data-media-id="${esc(id)}"
      aria-label="${esc(`${label} — ${meta.label || id}`)}"><span class="media-icon">${icon}</span>
      <span>${esc(label)}${meta.label ? ` · ${esc(meta.label.slice(0, 26))}` : ""}</span></button>`;
  }).join("");
}

function renderTokens(text) {
  return esc(text || "")
    .replace(/\{\{A:([A-Za-z0-9_]{1,32})\}\}/g, (_, id) =>
      `<button type="button" class="media-chip media-token" data-media-id="${esc(id)}"
        aria-label="${esc(t("clin_audio"))}"><span class="media-icon">▶</span><span>${esc(t("clin_audio"))}</span></button>`)
    .replace(/\{\{I:([A-Za-z0-9_]{1,32})\}\}/g, (_, id) =>
      `<button type="button" class="media-chip media-token" data-media-id="${esc(id)}"
        aria-label="${esc(t("clin_photo"))}"><span class="media-icon">◉</span><span>${esc(t("clin_photo"))}</span></button>`)
    .replace(/\{\{[QD]:[^}]+\}\}/g, "—");
}

function eventMediaIds(ev, entry) {
  const ids = [...(ev.attachment_ids || [])];
  if (ev.attachment_id) ids.push(ev.attachment_id);
  for (const doc of state.documents) {
    if (ev.id && doc.event_id && String(doc.event_id) === String(ev.id)) ids.push(doc.id);
  }
  // A day-level document with no event link is shown once, under the day.
  return [...new Set(ids.filter(Boolean).map(String))];
}

function dayDocumentIds(entry, linked) {
  return state.documents
    .filter((d) => d.event_date === entry.date && !linked.has(String(d.id)))
    .map((d) => String(d.id));
}

function renderTranslation(host, result) {
  const low = Boolean(result.low_confidence);
  const protectedTerms = (result.protected || []).slice(0, 12);
  host.innerHTML = `
    <div class="translation-pair ${low ? "low" : ""}">
      <div class="pair-col">
        <h4>${esc(t("clin_original"))}</h4>
        <p dir="auto">${esc(result.original)}</p>
      </div>
      <div class="pair-col">
        <h4>${esc(t("clin_translation"))}</h4>
        <p dir="ltr">${esc(result.translated)}</p>
      </div>
    </div>
    <div class="translation-meta">
      <span class="badge">${esc(t("clin_machine"))}</span>
      <span class="pill">${esc(result.provider || "local-glossary")}</span>
      ${low ? `<span class="badge amber">${esc(t("clin_low_confidence"))}</span>` : ""}
    </div>
    ${protectedTerms.length ? `<p class="protected-terms">${esc(t("clin_protected"))} : ${esc(protectedTerms.join(" · "))}</p>` : ""}
    ${low ? `<p class="protected-terms">${esc(t("clin_check_original"))}</p>` : ""}`;
}

async function translateBlock(button) {
  const key = button.dataset.textKey;
  const text = state.texts.get(key) || "";
  const slot = button.closest(".quote-block")?.querySelector(".translation-slot");
  if (!slot) return;
  const source = detectLang(text);
  if (source === "fr") {
    slot.innerHTML = `<p class="protected-terms">${esc(t("clin_already_fr"))}</p>`;
    return;
  }
  const cacheKey = `${source}|fr|${text}`;
  if (state.translations.has(cacheKey)) {
    renderTranslation(slot, state.translations.get(cacheKey));
    return;
  }
  const original = button.textContent;
  button.disabled = true;
  button.textContent = t("clin_translating");
  try {
    const result = await api("/api/translate", {
      method: "POST",
      body: JSON.stringify({ text, source, target: "fr" }),
    });
    state.translations.set(cacheKey, result);
    renderTranslation(slot, result);
  } catch (err) {
    slot.innerHTML = `<p class="unavailable">${esc(t("translation_unavailable"))}</p>`;
    toast(err.message || t("clin_error"), "error");
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}

function quoteBlock(entry) {
  const text = entry.raw_text || entry.notes;
  if (!text) return "";
  const key = storeText(text);
  return `<div class="quote-block">
    <div class="quote-label">${esc(t("clin_note"))} · ${esc(fmtDate(entry.date))}</div>
    <p class="quote-original" dir="auto">${esc(text)}</p>
    <div class="quote-tools">
      <button type="button" class="btn ghost small" data-text-key="${esc(key)}">${esc(t("clin_translate"))}</button>
    </div>
    <div class="translation-slot"></div>
  </div>`;
}

/* ------------------------------------------------------------------ data */
async function loadData() {
  const [briefOut, entriesOut, docsOut, profile, meds, dx, alg] = await Promise.all([
    api("/api/doctor/brief"),
    api("/api/entries"),
    api("/api/documents"),
    api("/api/profile"),
    api("/api/medications"),
    api("/api/diagnoses"),
    api("/api/allergies"),
  ]);
  state.brief = briefOut.brief || null;
  state.card = briefOut.card || null;
  state.entries = (entriesOut.entries || []).sort((a, b) => (a.date < b.date ? 1 : -1));
  state.documents = docsOut.documents || [];
  state.profile = profile || {};
  state.medications = meds.medications || [];
  state.diagnoses = dx.diagnoses || [];
  state.allergies = alg.allergies || [];
  buildMediaIndex();
  await loadRegionLabels();
  buildMarkedRegions();
}

async function loadRegionLabels() {
  const regions = await loadRegions();
  state.regionLabels = new Map();
  for (const view of ["front", "back"]) {
    for (const r of regions[view] || []) state.regionLabels.set(r.id, r.labels?.fr || r.id);
  }
}

function buildMarkedRegions() {
  const marked = new Set();
  for (const entry of state.entries) {
    for (const id of entry.body_regions || []) marked.add(SITE_TO_REGION[id] || id);
    for (const ev of entry.events || []) {
      for (const id of ev.regions || []) marked.add(SITE_TO_REGION[id] || id);
      if (ev.site) marked.add(SITE_TO_REGION[ev.site] || ev.site);
    }
    if (entry.insulin_site) marked.add(SITE_TO_REGION[entry.insulin_site] || entry.insulin_site);
  }
  state.bodyMarked = marked;
}

/* ------------------------------------------------------------------ chrome */
async function bootBrand() {
  try {
    const b = await api("/api/brand");
    $("#brandName").textContent = b.name || t("brand");
    if (b.logo) {
      const img = $("#logo");
      img.src = b.logo;
      img.hidden = false;
    }
    document.title = `${b.name || t("brand")} · ${t("clin_review")}`;
  } catch { /* brand is optional */ }
}

function renderSubbar() {
  const card = state.card || {};
  const p = card.period || {};
  $("#patientName").textContent = state.profile?.display_name || card.patient || "—";
  $("#periodLabel").textContent = p.start && p.end ? `${p.start} → ${p.end}` : "—";
  $("#coverageLabel").textContent = p.days_logged
    ? `${p.days_logged} ${t("clin_days")} · ${fmtNumber(p.coverage_pct, 0)} %`
    : "—";
}

/* ------------------------------------------------------------------ profile */
function renderProfile() {
  const host = $("#profileCard");
  const card = state.card || {};
  if (!state.entries.length) {
    host.innerHTML = `<h2>${esc(t("clin_profile"))}</h2>
      <p class="muted small">${esc(t("clin_empty"))}</p>
      <button class="btn small" type="button" id="seedBtn">${esc(t("clin_seed"))}</button>`;
    $("#seedBtn")?.addEventListener("click", seedDemo);
    return;
  }
  const p = state.profile || {};
  const rows = [
    [t("clin_age"), p.age ? `${p.age}` : "—"],
    [t("clin_sex"), p.sex ? t(SEX_KEY[p.sex] || "profile_sex_unknown") : "—"],
    [t("clin_diabetes"), p.diabetes_type ? t(TYPE_KEY[p.diabetes_type] || "profile_type_unknown") : "—"],
    [t("clin_weight"), p.weight_kg ? `${fmtNumber(p.weight_kg, 1)} kg` : "—"],
    [t("clin_height"), p.height_cm ? `${fmtNumber(p.height_cm, 0)} cm` : "—"],
    [t("clin_region"), value(p.region)],
    [t("clin_doctor"), value(p.doctor_name)],
  ];
  const meds = state.medications.length
    ? `<ul class="list-plain">${state.medications.map((m) => `<li><strong>${esc(m.name)}</strong>
        <span class="meta">${esc([m.dose_text, m.frequency_text, m.start_date ? `${t("clin_since")} ${m.start_date}` : ""].filter(Boolean).join(" · ") || "—")}</span></li>`).join("")}</ul>`
    : `<p class="small muted">${esc(t("medication_none"))}</p>`;
  const dx = state.diagnoses.length
    ? `<ul class="list-plain">${state.diagnoses.map((d) => `<li><strong>${esc(d.label)}</strong>
        <span class="meta">${esc([d.diagnosed_on, t(SOURCE_KEY[d.source] || "source_unknown")].filter(Boolean).join(" · "))}</span></li>`).join("")}</ul>`
    : `<p class="small muted">${esc(t("diagnosis_none"))}</p>`;
  const alg = state.allergies.length
    ? `<ul class="list-plain">${state.allergies.map((a) => `<li><strong>${esc(a.substance)}</strong>
        <span class="meta">${esc([a.reaction, t(SEVERITY_KEY[a.severity] || "severity_unknown")].filter(Boolean).join(" · "))}</span></li>`).join("")}</ul>`
    : `<p class="small muted">${esc(p.allergies_status === "none_known" ? t("allergies_none") : t("allergies_not_reported"))}</p>`;

  host.innerHTML = `
    <h2>${esc(t("clin_profile"))}</h2>
    <div class="person-name">${esc(p.display_name || card.patient || "—")}</div>
    <div class="person-sub">${esc(t("clin_declared"))}</div>
    <dl class="kv">${rows.map(([k, v]) => `<div class="kv-row"><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
    <div class="brief-section"><h3>${esc(t("clin_medications"))}</h3>${meds}</div>
    <div class="brief-section"><h3>${esc(t("clin_conditions"))}</h3>${dx}</div>
    <div class="brief-section"><h3>${esc(t("clin_allergies"))}</h3>${alg}</div>`;
}

/* ------------------------------------------------------------------ brief */
function briefEvent(item) {
  const date = item.date ? fmtDate(item.date, { day: "2-digit", month: "short" }) : "";
  return `<li><div class="brief-event">
    <time>${esc(item.time || date)}</time>
    <span class="kind">${esc(item.kind || "—")}</span>
    <span>${esc(item.text || "")}
      ${(item.media || []).length ? `<div class="media-row">${mediaButtons(item.media)}</div>` : ""}
    </span>
  </div></li>`;
}

function briefSectionsHTML(brief) {
  return (brief.sections || []).map((section) => {
    if (section.id === "events") {
      const items = section.items || [];
      return `<section class="brief-section" data-section="${esc(section.id)}">
        <h3>${esc(section.title)}</h3>
        ${items.length ? `<ul>${items.map(briefEvent).join("")}</ul>` : `<p class="brief-empty">${esc(t("clin_no_events"))}</p>`}
      </section>`;
    }
    const items = section.items || [];
    return `<section class="brief-section" data-section="${esc(section.id)}">
      <h3>${esc(section.title)}</h3>
      <ul>${items.map((item) => `<li class="${section.id === "attention" ? "attention" : ""}">${esc(item)}</li>`).join("")}</ul>
    </section>`;
  }).join("");
}

function renderBrief() {
  const host = $("#briefCard");
  if (!state.entries.length || !state.brief) {
    host.innerHTML = `<h2>${esc(t("clin_brief"))}</h2>
      <p class="muted">${esc(t("clin_empty"))}</p>
      <button class="btn small" type="button" id="seedBtn2">${esc(t("clin_seed"))}</button>`;
    $("#seedBtn2")?.addEventListener("click", seedDemo);
    return;
  }
  host.innerHTML = `
    <div class="brief-head">
      <div>
        <h2>${esc(state.brief.title || t("clin_brief"))}</h2>
        <p class="small muted">${esc(t("clin_generated"))} ${esc(fmtDateTime(new Date().toISOString()))}</p>
      </div>
      <span class="badge">${esc(t("clin_deterministic"))}</span>
    </div>
    ${briefSectionsHTML(state.brief)}
    <p class="protected-terms">${esc(state.brief.limits || "")}</p>`;
}

/* ------------------------------------------------------------------ timeline */
function entryMatchesFilter(entry) {
  if (!state.bodyFilter.size) return true;
  const ids = new Set();
  for (const id of entry.body_regions || []) ids.add(SITE_TO_REGION[id] || id);
  for (const ev of entry.events || []) {
    for (const id of ev.regions || []) ids.add(SITE_TO_REGION[id] || id);
    if (ev.site) ids.add(SITE_TO_REGION[ev.site] || ev.site);
  }
  if (entry.insulin_site) ids.add(SITE_TO_REGION[entry.insulin_site] || entry.insulin_site);
  return [...state.bodyFilter].some((id) => ids.has(id));
}

function renderTimeline() {
  const host = $("#timeline");
  const entries = state.entries.filter(entryMatchesFilter).slice(0, 8);
  $("#timelineCount").textContent = entries.length ? `${entries.length}` : "—";
  if (!entries.length) {
    host.innerHTML = `<div class="empty"><p>${esc(state.entries.length ? t("clin_no_match") : t("clin_no_entries"))}</p></div>`;
    return;
  }
  host.innerHTML = entries.map((entry) => {
    const linked = new Set();
    const eventRows = (entry.events || []).map((ev) => {
      const ids = eventMediaIds(ev, entry);
      ids.forEach((id) => linked.add(String(id)));
      const regions = [...new Set([...(ev.regions || []), ...(ev.site ? [ev.site] : [])])];
      return `<div class="ev-row">
        <time>${esc(ev.time || "--:--")}</time>
        <div class="ev-main">
          <div class="ev-line"><span class="ev-kind">${esc(ev.kind || ev.type || "—")}</span>
            ${esc(ev.text || ev.detail || "")}
            ${ev.severity ? `<span class="ev-sev">${esc(ev.severity)}/10</span>` : ""}
          </div>
          ${regions.length ? `<div class="region-chips">${regions.map((r) => `<span class="region-chip">${esc(regionLabel(r))}</span>`).join("")}</div>` : ""}
          ${ids.length ? `<div class="media-row">${mediaButtons(ids)}</div>` : ""}
        </div>
      </div>`;
    }).join("");
    const docIds = dayDocumentIds(entry, linked);
    const docRow = docIds.length
      ? `<div class="ev-row"><time>—</time><div class="ev-main"><div class="ev-line"><span class="ev-kind">${esc(t("clin_documents"))}</span></div>
          <div class="media-row">${mediaButtons(docIds)}</div></div></div>` : "";
    const note = quoteBlock(entry);
    return `<article class="day-block">
      <div class="day-head">
        <h3>${esc(fmtDate(entry.date))}</h3>
        <span class="day-meta">${esc((entry.events || []).length)} ${esc(t("clin_events"))}</span>
      </div>
      <div class="day-body">
        ${eventRows || ""}
        ${docRow}
        ${note}
        ${!eventRows && !note && !docRow ? `<p class="muted small">${esc(t("clin_no_events"))}</p>` : ""}
      </div>
    </article>`;
  }).join("");
}

/* ------------------------------------------------------------------ body map */
async function renderBodyMap() {
  if (!state.regionLabels.size) await loadRegionLabels();
  const host = $("#bodyMapHost");
  state.bodyFilter = new Set();
  state.bodyApi = await mountBodyMap(host, {
    selected: state.bodyFilter,
    marked: state.bodyMarked,
    onChange: (selected) => {
      state.bodyFilter = new Set(selected);
      $("#bodyClear").hidden = !state.bodyFilter.size;
      renderTimeline();
    },
  });
  $("#bodyClear").addEventListener("click", () => {
    state.bodyFilter.clear();
    state.bodyApi?.refresh();
    $("#bodyClear").hidden = true;
    renderTimeline();
  });
}

/* ------------------------------------------------------------------ thread */
function blockHTML(b) {
  switch (b.type) {
    case "summary":
      return `<div class="blk">${b.title ? `<div class="blk-t">${esc(b.title)}</div>` : ""}
        <p>${renderTokens(b.text)}</p></div>`;
    case "chain":
      return `<div class="blk"><div class="blk-t">${esc(t("clin_chain"))} · ${esc(b.date || "")}</div>
        <ul class="chain">${(b.items || []).map((i) => `<li><time>${esc(i.time || "--:--")}</time>
          <span><span class="kind">${esc(i.kind)}</span> · ${esc(i.text || "")}
          ${(i.regions || []).map((r) => `<span class="reg">${esc(r)}</span>`).join("")}
          ${(i.attachment_ids || []).length ? `<div class="media-row">${mediaButtons(i.attachment_ids)}</div>` : ""}
          </span></li>`).join("")}</ul></div>`;
    case "quote":
      return `<div class="blk"><div class="blk-t">${esc(t("clin_quote"))}</div>
        <blockquote class="quote-answer">${renderTokens(b.text)}</blockquote>
        <p class="small muted">${esc(b.date || "")}</p></div>`;
    case "media":
      return `<div class="blk"><div class="blk-t">${esc(t("clin_media"))}</div>
        <div class="media-row">${renderTokens(b.tokens || "")}</div></div>`;
    case "stats":
      return `<div class="blk"><div class="blk-t">${esc(t("clin_stats"))}</div><div class="stats">
        ${(b.items || []).map((i) => `<div class="stat"><span class="slot">${esc(i.slot || "")}</span>
          <span>${esc(i.label)}</span><span class="val">${esc(i.value)}</span></div>`).join("")}</div></div>`;
    case "limits":
      return `<div class="blk"><div class="blk-t">${esc(t("clin_limits"))}</div>
        <p class="limits">${esc(b.text)}<br>${esc(t("clin_sources"))} : ${esc((b.sources || []).join(" · ") || "—")}</p></div>`;
    case "refusal":
      return `<div class="blk refusal"><div class="blk-t">${esc(t("clin_refusal"))}</div>
        <p>${esc(b.text)}</p>
        ${(b.observed || []).length ? `<ul>${b.observed.map((o) => `<li>${esc(o)}</li>`).join("")}</ul>` : ""}</div>`;
    case "brief":
      return `<div class="blk"><div class="blk-t">${esc(b.title || t("clin_brief"))}</div>
        ${briefSectionsHTML(b)}</div>`;
    default:
      return "";
  }
}

function aiCardHTML(msg) {
  const blocks = (msg.blocks || []).map(blockHTML).join("");
  return `<div class="ai-card">
    <div class="ai-head"><span class="dotlive"></span>${esc(t("clin_answer"))} · ${esc(msg.mode || t("clin_deterministic"))}</div>
    ${blocks}
    <div class="ai-foot"><span>${(msg.sources || []).length} ${esc(t("clin_sources").toLowerCase())}</span>
      <button type="button" data-deid>${esc(t("clin_deid"))}</button></div>
  </div>`;
}

function doctorBubble(text) {
  return `<div class="bubble me">${esc(text)}</div>`;
}

function renderThread() {
  const host = $("#thread");
  if (!state.thread.length) {
    host.innerHTML = `<p class="muted small">${esc(t("clin_ask_empty"))}</p>`;
    return;
  }
  host.innerHTML = state.thread.map((m) =>
    m.role === "doctor" ? doctorBubble(m.text) : aiCardHTML(m)).join("");
}

function scrollThread() {
  $("#askSection")?.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

async function ask(question) {
  if (state.busy || !question.trim()) return;
  state.busy = true;
  $("#askInput").disabled = true;
  state.thread.push({ role: "doctor", text: question.trim() });
  renderThread();
  const thinking = document.createElement("div");
  thinking.className = "ai-card";
  thinking.innerHTML = `<div class="ai-head"><span class="dotlive"></span>${esc(t("clin_answer"))}</div>
    <div class="skeleton"></div><div class="skeleton short"></div>`;
  $("#thread").append(thinking);
  scrollThread();
  try {
    const out = await api("/api/doctor/ask", {
      method: "POST",
      body: JSON.stringify({ question: question.trim() }),
    });
    thinking.remove();
    state.thread = out.thread || state.thread;
    renderThread();
    $("#askInput").value = "";
  } catch (err) {
    thinking.remove();
    toast(`${t("clin_error")} : ${err.message}`, "error");
  } finally {
    state.busy = false;
    $("#askInput").disabled = false;
    $("#askInput").focus();
  }
}

/* ------------------------------------------------------------------ deid */
async function openDeid() {
  const body = document.createElement("div");
  body.innerHTML = `<p class="small muted">${esc(t("clin_deid_note"))}</p>
    <div class="deid-grid">
      <div><h3>${esc(t("clin_deid_sent"))}</h3><pre id="deidSent">…</pre></div>
      <div><h3>${esc(t("clin_deid_retained"))}</h3><ul id="deidRetained"></ul></div>
    </div>`;
  openDialog({ title: t("clin_deid_title"), body, className: "deid-dialog" });
  try {
    const p = await api("/api/deid/preview");
    $("#deidSent").textContent = JSON.stringify(p.sent, null, 2);
    $("#deidRetained").innerHTML = (p.retained || []).map((r) => `<li>${esc(r)}</li>`).join("");
  } catch (err) {
    $("#deidSent").textContent = `${t("clin_error")} : ${err.message}`;
  }
}

/* ------------------------------------------------------------------ seed */
async function seedDemo() {
  try {
    await api("/api/seed/demo", { method: "POST" });
    await loadData();
    await refreshAll();
    toast(t("clin_seeded"));
  } catch (err) {
    toast(err.message || t("clin_error"), "error");
  }
}

/* ------------------------------------------------------------------ boot */
async function refreshAll() {
  renderSubbar();
  renderProfile();
  renderBrief();
  renderTimeline();
  await renderBodyMap();
}

function wire() {
  $("#printBtn").addEventListener("click", () => window.print());
  $("#deidBtn").addEventListener("click", openDeid);
  $("#clearThread").addEventListener("click", async () => {
    try {
      await api("/api/doctor/thread", { method: "DELETE" });
      state.thread = [];
      renderThread();
    } catch (err) { toast(err.message, "error"); }
  });
  $("#askForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    ask($("#askInput").value);
  });
  $("#chips").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-q]");
    if (b) ask(b.dataset.q);
  });
  document.addEventListener("click", (ev) => {
    const media = ev.target.closest("[data-media-id]");
    if (media) {
      const id = media.dataset.mediaId;
      openMedia(id, mediaMeta(id));
      return;
    }
    const tr = ev.target.closest("[data-text-key]");
    if (tr) { translateBlock(tr); return; }
    if (ev.target.closest("[data-deid]")) openDeid();
  });
}

async function boot() {
  await initI18n("fr");
  applyStatic();
  wire();
  await bootBrand();
  try {
    await loadData();
    await refreshAll();
    const threadOut = await api("/api/doctor/thread");
    state.thread = threadOut.thread || [];
    renderThread();
  } catch (err) {
    $("#briefCard").innerHTML = `<h2>${esc(t("clin_error"))}</h2><p class="muted">${esc(err.message)}</p>`;
    $("#profileCard").innerHTML = `<h2>${esc(t("clin_profile"))}</h2><p class="muted small">${esc(err.message)}</p>`;
    $("#timeline").innerHTML = `<div class="empty"><p>${esc(err.message)}</p></div>`;
  }
}

boot();
