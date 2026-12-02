/* Patient app: Derja/Arabic first, French/English available, mobile-first. */
import { api, compressImage, uploadDocument } from "../shared/api.js";
import {
  applyStatic, currentLang, fmtDate, fmtDateTime, initI18n, languageSwitcher, onLangChange, t,
} from "../shared/i18n.js";
import { mountBodyMap } from "../shared/body-map.js";
import { mediaChip, openMedia, speak, ttsAvailable } from "../shared/media.js";
import {
  closeDialog, confirmDialog, el, esc, field, inputField, openDialog, selectField, setBusy,
  textareaField, toast,
} from "../shared/ui.js";

const state = {
  profile: null,
  entries: [],
  documents: [],
  medications: [],
  diagnoses: [],
  allergies: [],
  view: "today",
  texts: new Map(),
  translations: new Map(),
};
let textSeq = 0;
let pendingFile = null;

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const todayISO = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
const nowHM = () => {
  const d = new Date();
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};

const KIND = () => ({
  insuline: t("quick_insulin"), glycemie: t("quick_glucose"), repas: t("quick_meal"),
  activite: t("nav_today"), mesure: t("quick_photo"), symptome: t("quick_symptom"),
  autre: t("quick_other"),
});

function storeText(text) {
  const key = `t${++textSeq}`;
  state.texts.set(key, String(text || ""));
  return key;
}

function detectLang(text) {
  const s = String(text || "");
  if (/[\u0600-\u06FF]/.test(s)) return "ar-TN";
  if (/[àâçéèêëîïôûùüÿœ]/i.test(s)) return "fr";
  return "en";
}

function textBlock(text, extraClass = "") {
  const key = storeText(text);
  const tools = el("div", { class: "text-tools" }, [
    el("button", {
      type: "button", class: "btn quiet small", dataset: { translate: key },
      text: t("translate"), "aria-label": `${t("translate")}: ${String(text).slice(0, 40)}`,
    }),
    ttsAvailable() ? el("button", {
      type: "button", class: "btn quiet small", dataset: { tts: key }, text: t("listen"),
    }) : null,
  ]);
  return el("div", { class: `text-block ${extraClass}`.trim(), dataset: { textHost: key } }, [
    el("div", { class: "text-body", text: String(text || "") }), tools,
  ]);
}

function translationBox(result) {
  const low = result.low_confidence;
  return el("div", { class: `translation-box ${low ? "low" : ""}`.trim() }, [
    el("div", { class: "trans-head" }, [
      el("span", { text: result.machine ? t("machine_translation") : t("original") }),
      el("span", { text: result.provider || "" }),
    ]),
    el("div", { text: result.translated }),
    low ? el("p", { class: "small", text: t("translation_low") }) : null,
  ]);
}

function mediaRow(ids, attachments = []) {
  const row = el("div", { class: "ev-media" });
  for (const id of ids || []) {
    const meta = (attachments || []).find((a) => String(a.id) === String(id)) || {};
    row.append(mediaChip(id, {
      kind: meta.kind || "image", mime: meta.mime || "", label: meta.label_fr || meta.original_name || "",
    }));
  }
  return row.children.length ? row : null;
}

/* ------------------------------------------------------------------ data */
async function loadAll() {
  const [profile, entries, docs, meds, dx, alg] = await Promise.all([
    api("/api/profile"),
    api("/api/entries"),
    api("/api/documents"),
    api("/api/medications"),
    api("/api/diagnoses"),
    api("/api/allergies"),
  ]);
  state.profile = profile;
  state.entries = entries.entries || [];
  state.documents = docs.documents || [];
  state.medications = meds.medications || [];
  state.diagnoses = dx.diagnoses || [];
  state.allergies = alg.allergies || [];
}

function entriesByDate() {
  return [...state.entries].sort((a, b) => (a.date < b.date ? 1 : -1));
}

function todayEntry() {
  return state.entries.find((e) => e.date === todayISO()) || null;
}

/* ------------------------------------------------------------------ brand + chrome */
async function bootChrome() {
  try {
    const b = await api("/api/brand");
    $("#brandName").textContent = b.name || t("brand");
    if (b.logo) {
      const img = $("#logo");
      img.src = b.logo;
      img.hidden = false;
    }
    document.title = `${b.name || t("brand")} · ${t("nav_today")}`;
  } catch { /* brand is optional */ }
}

function renderDate() {
  $("#dateLine").textContent = fmtDate(todayISO());
}

function showView(name) {
  state.view = name;
  $$(".view").forEach((v) => { v.hidden = v.id !== `view-${name}`; });
  $$(".tab").forEach((b) => {
    const on = b.dataset.view === name;
    b.classList.toggle("on", on);
    if (on) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  if (name === "journal") renderJournal();
  if (name === "documents") renderDocuments();
  if (name === "profile") renderProfile();
  if (name === "today") renderToday();
  $("#main")?.scrollTo?.({ top: 0, behavior: "smooth" });
}

/* ------------------------------------------------------------------ today */
function renderToday() {
  renderDate();
  const entry = todayEntry();
  const list = $("#timeline");
  list.innerHTML = "";
  const events = entry?.events || [];
  const note = entry ? (entry.raw_text || entry.notes || "") : "";
  $("#emptyDay").hidden = Boolean(events.length || note);
  $("#dayCount").textContent = events.length ? `${events.length}` : "—";

  for (const ev of events) {
    const li = el("li");
    const detail = ev.value_g_l
      ? `${Number(ev.value_g_l).toFixed(2).replace(".", ",")} g/L (${(Number(ev.value_g_l) * 5.55).toFixed(1).replace(".", ",")} mmol/L)`
      : ev.detail || "";
    const host = el("span", { class: "grow" }, [
      el("span", { class: "k", text: KIND()[ev.type] || t("quick_other") }),
      el("span", { class: "d", text: ` · ${detail}` }),
      ev.severity ? el("span", { class: "sev", text: `${ev.severity}/10` }) : null,
    ]);
    const media = mediaRow(
      [...(ev.attachment_ids || []), ...(ev.attachment_id ? [ev.attachment_id] : [])],
      entry.attachments || [],
    );
    const content = el("div", {}, [host, detail ? textBlock(detail) : null, media]);
    li.append(el("time", { text: ev.time || "--:--" }), content);
    list.append(li);
  }

  if (note) {
    const li = el("li");
    li.append(el("time", { text: "--:--" }), el("div", {}, [
      el("span", { class: "k", text: t("note") }), textBlock(note),
    ]));
    list.append(li);
  }

  const unlinked = (entry?.attachments || []).filter((a) =>
    !events.some((ev) => [...(ev.attachment_ids || []), ev.attachment_id].includes(a.id)));
  if (unlinked.length) {
    const li = el("li");
    li.append(el("time", { text: "--:--" }), el("div", {}, [
      el("span", { class: "k", text: t("quick_photo") }),
      mediaRow(unlinked.map((a) => a.id), entry.attachments),
    ]));
    list.append(li);
  }
}

/* ------------------------------------------------------------------ journal */
function renderJournal() {
  const host = $("#journalList");
  host.innerHTML = "";
  const entries = entriesByDate();
  if (!entries.length) {
    host.append(el("div", { class: "empty" }, [
      el("p", { text: t("no_entries") }),
      el("button", { class: "btn ghost small", text: t("onboarding_start"), onclick: openOnboarding }),
    ]));
    return;
  }
  for (const entry of entries) {
    const card = el("article", { class: "journal-day" });
    card.append(el("div", { class: "spread" }, [
      el("div", {}, [
        el("h2", { text: fmtDate(entry.date) }),
        el("p", { class: "day-sub", text: `${entry.events?.length || 0} ${t("event")}` }),
      ]),
      el("span", { class: "pill", text: entry.date }),
    ]));
    const note = entry.raw_text || entry.notes;
    if (note) card.append(el("div", { class: "quote" }, [textBlock(note)]));
    if (entry.events?.length) {
      const ul = el("ul", { class: "ev-list" });
      for (const ev of entry.events) {
        const detail = ev.value_g_l
          ? `${Number(ev.value_g_l).toFixed(2).replace(".", ",")} g/L`
          : ev.detail || "";
        ul.append(el("li", {}, [
          el("time", { text: ev.time || "--:--" }),
          el("span", { text: `${KIND()[ev.type] || t("quick_other")} · ${detail}${ev.severity ? ` · ${ev.severity}/10` : ""}` }),
          mediaRow([...(ev.attachment_ids || []), ...(ev.attachment_id ? [ev.attachment_id] : [])], entry.attachments || []),
        ]));
      }
      card.append(ul);
    }
    const unlinked = (entry.attachments || []).filter((a) =>
      !(entry.events || []).some((ev) => [...(ev.attachment_ids || []), ev.attachment_id].includes(a.id)));
    if (unlinked.length) card.append(mediaRow(unlinked.map((a) => a.id), entry.attachments));
    host.append(card);
  }
}

/* ------------------------------------------------------------------ documents */
function renderDocuments() {
  renderUploadCard();
  const host = $("#documentList");
  host.innerHTML = "";
  if (!state.documents.length) {
    host.append(el("div", { class: "empty" }, [
      el("p", { text: t("document_none") }),
      el("button", { class: "btn small", text: t("document_add"), onclick: () => openUploadDialog() }),
    ]));
    return;
  }
  for (const doc of state.documents) {
    const isPdf = String(doc.mime || "").includes("pdf");
    const thumb = isPdf
      ? el("div", { class: "doc-thumb", text: "PDF" })
      : el("img", { class: "doc-thumb", src: `/api/media/${doc.id}`, alt: doc.original_name || t("file_image") });
    const item = el("div", { class: "doc-item" }, [
      thumb,
      el("div", {}, [
        el("h3", { text: doc.label_fr || doc.original_name || t("document_add") }),
        el("p", { text: `${t(`category_${doc.category}`)} · ${doc.event_date || doc.document_date || fmtDateTime(doc.created_at)}` }),
      ]),
      el("div", { class: "doc-actions" }, [
        el("button", {
          class: "icon-btn", type: "button", "aria-label": t("document_view"), text: "↗",
          onclick: () => openMedia(doc.id, { kind: isPdf ? "document" : "image", mime: doc.mime, label: doc.label_fr || doc.original_name }),
        }),
        el("button", {
          class: "icon-btn", type: "button", "aria-label": t("document_delete"), text: "✕",
          onclick: async () => {
            if (!(await confirmDialog(doc.original_name || t("document_delete")))) return;
            try {
              await api(`/api/documents/${doc.id}`, { method: "DELETE" });
              await loadAll();
              renderDocuments();
              renderToday();
              toast(t("saved"));
            } catch (err) { toast(err.message, "error"); }
          },
        }),
      ]),
    ]);
    host.append(item);
  }
}

function renderUploadCard() {
  const host = $("#uploadCard");
  host.innerHTML = "";
  host.append(el("div", { class: "spread" }, [
    el("div", {}, [
      el("h2", { text: t("document_add") }),
      el("p", { class: "small muted", text: t("documents_sub") }),
    ]),
    el("button", { class: "btn small", text: t("document_add"), onclick: () => openUploadDialog() }),
  ]));
}

/* ------------------------------------------------------------------ profile */
function renderProfile() {
  const host = $("#profileContent");
  host.innerHTML = "";
  const p = state.profile || {};

  const identity = el("section", { class: "profile-card" }, [
    el("h2", { text: t("profile_identity") }),
    el("div", { class: "two" }, [
      inputField(t("profile_display_name"), p.display_name, { id: "pf_name", maxlength: 80 }),
      inputField(t("profile_age"), p.age, { id: "pf_age", type: "number", min: 0, max: 120 }),
      selectField(t("profile_sex"), [
        ["female", t("profile_sex_female")], ["male", t("profile_sex_male")],
        ["intersex", t("profile_sex_intersex")], ["unknown", t("profile_sex_unknown")],
        ["prefer_not_to_say", t("profile_sex_prefer")],
      ], p.sex || "unknown", { id: "pf_sex" }),
      selectField(t("profile_type"), [
        ["type1", t("profile_type1")], ["type2", t("profile_type2")],
        ["other", t("profile_type_other")], ["unknown", t("profile_type_unknown")],
      ], p.diabetes_type || "unknown", { id: "pf_type" }),
      inputField(t("profile_weight"), p.weight_kg, { id: "pf_weight", type: "number", step: "0.1", min: 1, max: 400 }),
      inputField(t("profile_height"), p.height_cm, { id: "pf_height", type: "number", step: "1", min: 30, max: 250 }),
      inputField(t("profile_region"), p.region, { id: "pf_region", maxlength: 80 }),
      selectField(t("profile_language"), [
        ["ar-TN", "العربية / الدارجة"], ["fr", "Français"], ["en", "English"],
      ], p.language || "ar-TN", { id: "pf_language" }),
    ]),
  ]);

  const doctor = el("section", { class: "profile-card" }, [
    el("h2", { text: t("profile_doctor") }),
    inputField(t("profile_doctor_name"), p.doctor_name, { id: "pf_doctor_name", maxlength: 80 }),
    inputField(t("profile_doctor_contact"), p.doctor_contact, { id: "pf_doctor_contact", maxlength: 120 }),
    textareaField(t("profile_doctor_notes"), p.doctor_notes, { id: "pf_doctor_notes", maxlength: 300 }),
    selectField(t("profile_allergies_status"), [
      ["not_reported", t("allergies_not_reported")], ["none_known", t("allergies_none")],
      ["reported", t("allergies_reported")],
    ], p.allergies_status || "not_reported", { id: "pf_allergy_status" }),
  ]);

  const save = el("button", {
    class: "btn", type: "button", text: t("save"),
    onclick: async (ev) => {
      const btn = ev.currentTarget;
      setBusy(btn, true, t("saving"));
      try {
        const patch = {
          display_name: $("#pf_name").value,
          age: $("#pf_age").value,
          sex: $("#pf_sex").value,
          diabetes_type: $("#pf_type").value,
          weight_kg: $("#pf_weight").value,
          height_cm: $("#pf_height").value,
          region: $("#pf_region").value,
          language: $("#pf_language").value,
          doctor_name: $("#pf_doctor_name").value,
          doctor_contact: $("#pf_doctor_contact").value,
          doctor_notes: $("#pf_doctor_notes").value,
          allergies_status: $("#pf_allergy_status").value,
          onboarding_completed_at: state.profile.onboarding_completed_at || new Date().toISOString(),
          consent_version: state.profile.consent_version || "demo-2026-12",
        };
        state.profile = await api("/api/profile", { method: "PUT", body: JSON.stringify(patch) });
        toast(t("profile_saved"));
        renderProfile();
      } catch (err) { toast(err.message, "error"); }
      finally { setBusy(btn, false); }
    },
  });

  host.append(identity, doctor, save);

  host.append(sectionList(t("medications_title"), t("medication_add"), state.medications,
    (m) => `${m.name}${m.dose_text ? ` · ${m.dose_text}` : ""}${m.frequency_text ? ` · ${m.frequency_text}` : ""}`,
    (m) => `${m.start_date || ""}${m.active === false ? ` · ${t("no")}` : ""}`,
    (m) => openMedicationDialog(m), (m) => deleteMedication(m)));

  host.append(sectionList(t("diagnoses_title"), t("diagnosis_add"), state.diagnoses,
    (d) => d.label, (d) => `${d.diagnosed_on || ""} · ${t(`source_${d.source === "doctor_confirmed" ? "doctor" : d.source === "patient_reported" ? "patient" : d.source === "document" ? "document" : "unknown"}`)}`,
    (d) => openDiagnosisDialog(d), (d) => deleteDiagnosis(d)));

  host.append(sectionList(t("allergies_title"), t("allergy_add"), state.allergies,
    (a) => a.substance, (a) => `${a.reaction || ""} · ${t(`severity_${a.severity || "unknown"}`)}`,
    (a) => openAllergyDialog(a), (a) => deleteAllergy(a)));

  const privacy = el("section", { class: "profile-card" }, [
    el("h2", { text: t("profile_privacy") }),
    el("p", { class: "small", text: t("demo_notice") }),
    el("ul", { class: "privacy-list" }, [
      el("li", { text: t("onboarding_storage") }),
      el("li", { text: t("onboarding_visibility") }),
      el("li", { text: t("privacy_note") }),
    ]),
    el("div", { class: "row", style: "margin-top:12px" }, [
      el("button", {
        class: "btn ghost small", text: t("onboarding_edit"), onclick: openOnboarding,
      }),
      el("button", {
        class: "btn ghost small", text: t("onboarding_start"),
        onclick: async () => {
          try {
            await api("/api/seed/demo", { method: "POST" });
            await loadAll();
            renderAll();
            toast(t("saved"));
          } catch (err) { toast(err.message, "error"); }
        },
      }),
    ]),
  ]);
  host.append(privacy);
}

function sectionList(title, addLabel, items, titleFn, metaFn, onEdit, onDelete) {
  const card = el("section", { class: "profile-card" }, [
    el("div", { class: "spread" }, [
      el("h2", { text: title }),
      el("button", { class: "btn small ghost", text: addLabel, onclick: onEdit ? () => onEdit(null) : null }),
    ]),
  ]);
  if (!items.length) {
    card.append(el("p", { class: "small muted", text: t("medication_none") }));
    return card;
  }
  for (const item of items) {
    card.append(el("div", { class: "list-row" }, [
      el("div", {}, [
        el("strong", { text: titleFn(item) }),
        el("div", { class: "meta", text: metaFn(item) }),
      ]),
      el("div", { class: "list-actions" }, [
        el("button", { class: "icon-btn", type: "button", "aria-label": t("edit"), text: "✎", onclick: () => onEdit(item) }),
        el("button", { class: "icon-btn", type: "button", "aria-label": t("delete"), text: "✕", onclick: () => onDelete(item) }),
      ]),
    ]));
  }
  return card;
}

/* ------------------------------------------------------------------ onboarding */
function openOnboarding() {
  let step = 0;
  const dialog = openDialog({
    title: t("onboarding_title"),
    body: el("div", {}),
    actions: [],
  });
  const content = dialog.querySelector(".dialog-body");
  const render = () => {
    content.innerHTML = "";
    const stepLabel = el("p", { class: "tiny muted", text: `${t("step")} ${step + 1} ${t("of")} 4` });
    content.append(stepLabel);
    if (step === 0) {
      content.append(
        el("h3", { text: t("onboarding_why_title") }),
        el("p", { text: t("onboarding_why") }),
      );
    } else if (step === 1) {
      content.append(
        el("h3", { text: t("onboarding_storage_title") }),
        el("p", { text: t("onboarding_storage") }),
        el("h3", { text: t("onboarding_visibility_title"), style: "margin-top:16px" }),
        el("p", { text: t("onboarding_visibility") }),
      );
    } else if (step === 2) {
      content.append(
        inputField(t("profile_display_name"), state.profile?.display_name, { id: "ob_name", maxlength: 80 }),
        el("div", { class: "two" }, [
          inputField(t("profile_age"), state.profile?.age, { id: "ob_age", type: "number", min: 0, max: 120 }),
          selectField(t("profile_type"), [
            ["type1", t("profile_type1")], ["type2", t("profile_type2")],
            ["other", t("profile_type_other")], ["unknown", t("profile_type_unknown")],
          ], state.profile?.diabetes_type || "unknown", { id: "ob_type" }),
        ]),
        el("div", { class: "two" }, [
          selectField(t("profile_sex"), [
            ["female", t("profile_sex_female")], ["male", t("profile_sex_male")],
            ["intersex", t("profile_sex_intersex")], ["unknown", t("profile_sex_unknown")],
            ["prefer_not_to_say", t("profile_sex_prefer")],
          ], state.profile?.sex || "unknown", { id: "ob_sex" }),
          inputField(t("profile_region"), state.profile?.region, { id: "ob_region", maxlength: 80 }),
        ]),
        el("div", { class: "two" }, [
          inputField(t("profile_weight"), state.profile?.weight_kg, { id: "ob_weight", type: "number", step: "0.1", min: 1, max: 400 }),
          inputField(t("profile_height"), state.profile?.height_cm, { id: "ob_height", type: "number", step: "1", min: 30, max: 250 }),
        ]),
        el("p", { class: "small muted", text: t("optional") }),
      );
    } else {
      content.append(
        el("h3", { text: t("profile_title") }),
        el("p", { text: `${state.profile?.display_name || "—"} · ${state.profile?.region || "—"}` }),
        el("p", { class: "small muted", text: t("onboarding_storage") }),
        el("p", { class: "small muted", text: t("demo_notice") }),
      );
    }
    const nav = el("div", { class: "row", style: "margin-top:16px;justify-content:flex-end" });
    if (step > 0) nav.append(el("button", { class: "btn ghost", type: "button", text: t("back"), onclick: () => { step -= 1; render(); } }));
    nav.append(el("button", {
      class: "btn ghost", type: "button", text: t("onboarding_skip"),
      onclick: async () => {
        try {
          state.profile = await api("/api/profile", {
            method: "PUT",
            body: JSON.stringify({ onboarding_completed_at: new Date().toISOString(), consent_version: "demo-2026-12" }),
          });
          closeDialog(dialog);
          renderAll();
        } catch (err) { toast(err.message, "error"); }
      },
    }));
    nav.append(el("button", {
      class: "btn", type: "button", text: step === 3 ? t("finish") : t("next"),
      onclick: async () => {
        if (step < 2) { step += 1; render(); return; }
        if (step === 2) {
          const patch = {
            display_name: $("#ob_name").value,
            age: $("#ob_age").value,
            diabetes_type: $("#ob_type").value,
            sex: $("#ob_sex").value,
            region: $("#ob_region").value,
            weight_kg: $("#ob_weight").value,
            height_cm: $("#ob_height").value,
          };
          try {
            state.profile = await api("/api/profile", {
              method: "PUT",
              body: JSON.stringify({ ...patch, onboarding_completed_at: new Date().toISOString(), consent_version: "demo-2026-12" }),
            });
            step = 3; render();
          } catch (err) { toast(err.message, "error"); }
          return;
        }
        closeDialog(dialog);
        renderAll();
      },
    }));
    content.append(nav);
  };
  render();
}

/* ------------------------------------------------------------------ quick add */
function openSymptomDialog() {
  const picked = new Set();
  const body = el("div", {});
  const severity = el("input", { type: "range", min: 1, max: 10, value: 6, id: "sym_sev" });
  const sevOut = el("output", { text: "6/10" });
  severity.addEventListener("input", () => { sevOut.textContent = `${severity.value}/10`; });
  const detail = el("input", { type: "text", id: "sym_detail", maxlength: 120, placeholder: t("quick_symptom") });
  const mapHost = el("div", { class: "body-map" });
  body.append(
    field(t("severity"), severity), el("p", { class: "small muted", text: sevOut.textContent }),
    field(t("quick_symptom"), detail),
    el("details", {}, [el("summary", { text: t("body_map") }), mapHost]),
  );
  severity.addEventListener("input", () => { body.querySelector(".small.muted").textContent = `${severity.value}/10`; });
  openDialog({
    title: t("quick_symptom"),
    body,
    actions: [
      { label: t("cancel"), kind: "ghost" },
      {
        label: t("add"), kind: "primary",
        onClick: async () => {
          try {
            await api("/api/events", {
              method: "POST",
              body: JSON.stringify({
                date: todayISO(), time: nowHM(), type: "symptome",
                detail: detail.value.trim() || t("quick_symptom"),
                severity: Number(severity.value), regions: [...picked],
              }),
            });
            await refreshAfterChange();
            toast(t("event_saved"));
          } catch (err) { toast(err.message, "error"); return false; }
        },
      },
    ],
    onMount: () => mountBodyMap(mapHost, { selected: picked }),
  });
}

function openInsulinDialog() {
  const sites = [
    ["abdomen_l", t("body_front") + " · " + t("quick_insulin")],
    ["abdomen_r", t("body_front") + " · " + t("quick_insulin")],
    ["thigh_l", t("profile_sex_female")], ["thigh_r", t("profile_sex_male")],
    ["upper_arm_l", t("body_front")], ["upper_arm_r", t("body_back")],
  ];
  const body = el("div", { class: "quick-grid" });
  let chosen = null;
  for (const [id, label] of sites) {
    const btn = el("button", { class: "quick-btn", type: "button", text: label });
    btn.addEventListener("click", () => {
      chosen = id;
      body.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b === btn));
    });
    body.append(btn);
  }
  openDialog({
    title: t("quick_insulin"), body,
    actions: [
      { label: t("cancel"), kind: "ghost" },
      {
        label: t("add"), kind: "primary",
        onClick: async () => {
          if (!chosen) { toast(t("field_required"), "error"); return false; }
          try {
            await api("/api/events", {
              method: "POST",
              body: JSON.stringify({ date: todayISO(), time: nowHM(), type: "insuline", detail: chosen, site: chosen }),
            });
            await refreshAfterChange();
            toast(t("event_saved"));
          } catch (err) { toast(err.message, "error"); return false; }
        },
      },
    ],
  });
}

function openMealDialog() {
  const desc = el("input", { type: "text", id: "meal_desc", maxlength: 160, placeholder: t("quick_meal") });
  const type = el("select", { id: "meal_type" });
  for (const [v, label] of [["petit_dejeuner", t("nav_today")], ["dejeuner", t("quick_meal")], ["diner", t("quick_meal")], ["collation", t("quick_meal")]]) {
    type.append(el("option", { value: v, text: label }));
  }
  openDialog({
    title: t("quick_meal"),
    body: el("div", {}, [field(t("quick_meal"), desc), field(t("nav_today"), type)]),
    actions: [
      { label: t("cancel"), kind: "ghost" },
      {
        label: t("add"), kind: "primary",
        onClick: async () => {
          if (!desc.value.trim()) { desc.focus(); return false; }
          try {
            await api("/api/events", {
              method: "POST",
              body: JSON.stringify({ date: todayISO(), time: nowHM(), type: "repas", detail: desc.value.trim() }),
            });
            await refreshAfterChange();
            toast(t("event_saved"));
          } catch (err) { toast(err.message, "error"); return false; }
        },
      },
    ],
  });
}

function openGlucoseDialog() {
  const val = el("input", { type: "number", step: "0.01", min: "0.2", max: "6", id: "glu_val", placeholder: "1,20" });
  openDialog({
    title: t("quick_glucose"),
    body: field(`${t("quick_glucose")} (g/L)`, val),
    actions: [
      { label: t("cancel"), kind: "ghost" },
      {
        label: t("add"), kind: "primary",
        onClick: async () => {
          const v = parseFloat(String(val.value).replace(",", "."));
          if (!v || v <= 0) { val.focus(); return false; }
          try {
            await api("/api/events", {
              method: "POST",
              body: JSON.stringify({ date: todayISO(), time: nowHM(), type: "glycemie", detail: "glycémie", value_g_l: v }),
            });
            await refreshAfterChange();
            toast(t("event_saved"));
          } catch (err) { toast(err.message, "error"); return false; }
        },
      },
    ],
  });
}

function openOtherDialog() {
  const text = el("input", { type: "text", id: "other_text", maxlength: 200, placeholder: t("quick_other") });
  openDialog({
    title: t("quick_other"),
    body: field(t("quick_other"), text),
    actions: [
      { label: t("cancel"), kind: "ghost" },
      {
        label: t("add"), kind: "primary",
        onClick: async () => {
          if (!text.value.trim()) { text.focus(); return false; }
          try {
            await api("/api/events", {
              method: "POST",
              body: JSON.stringify({ date: todayISO(), time: nowHM(), type: "autre", detail: text.value.trim() }),
            });
            await refreshAfterChange();
            toast(t("event_saved"));
          } catch (err) { toast(err.message, "error"); return false; }
        },
      },
    ],
  });
}

/* ------------------------------------------------------------------ uploads */
function openUploadDialog(presetCategory = "event_photo") {
  pendingFile = null;
  const category = el("select", { id: "up_category" });
  for (const [v, key] of [["lab_test", "category_lab_test"], ["prescription", "category_prescription"],
    ["event_photo", "category_event_photo"], ["other_pdf", "category_other_pdf"]]) {
    category.append(el("option", { value: v, text: t(key), selected: v === presetCategory }));
  }
  const docDate = el("input", { type: "date", id: "up_doc_date" });
  const eventDate = el("input", { type: "date", id: "up_event_date", value: todayISO() });
  const eventPick = el("select", { id: "up_event_id" });
  const refreshEventOptions = () => {
    const entry = state.entries.find((e) => e.date === eventDate.value);
    const events = entry?.events || [];
    eventPick.innerHTML = "";
    eventPick.append(el("option", { value: "", text: t("document_event_none") }));
    for (const ev of events) {
      if (!ev.id) continue;
      const detail = ev.value_g_l
        ? `${Number(ev.value_g_l).toFixed(2).replace(".", ",")} g/L`
        : (ev.detail || "");
      const label = `${ev.time || "--:--"} · ${KIND()[ev.type] || t("quick_other")}${detail ? ` · ${detail}` : ""}`;
      eventPick.append(el("option", { value: ev.id, text: label }));
    }
    eventPick.disabled = !events.some((ev) => ev.id);
  };
  eventDate.addEventListener("change", refreshEventOptions);
  refreshEventOptions();
  const notes = el("textarea", { id: "up_notes", maxlength: 500, rows: 2 });
  const fileName = el("p", { class: "file-note", text: "" });
  const progress = el("div", { class: "upload-progress", hidden: true }, [el("span")]);
  const camera = el("input", { type: "file", accept: "image/*", capture: "environment", class: "sr-only" });
  const gallery = el("input", { type: "file", accept: "image/*", class: "sr-only" });
  const pdf = el("input", { type: "file", accept: "application/pdf", class: "sr-only" });

  const choose = (input) => input.click();
  const onFile = () => {
    const file = camera.files[0] || gallery.files[0] || pdf.files[0];
    if (!file) return;
    pendingFile = file;
    fileName.textContent = `${t("document_selected")} : ${file.name}`;
  };
  camera.addEventListener("change", onFile);
  gallery.addEventListener("change", onFile);
  pdf.addEventListener("change", onFile);

  const body = el("div", {}, [
    field(t("document_category"), category),
    el("div", { class: "upload-buttons" }, [
      el("button", { class: "btn ghost small", type: "button", text: t("document_camera"), onclick: () => choose(camera) }),
      el("button", { class: "btn ghost small", type: "button", text: t("document_gallery"), onclick: () => choose(gallery) }),
      el("button", { class: "btn ghost small", type: "button", text: t("document_pdf"), onclick: () => choose(pdf) }),
    ]),
    camera, gallery, pdf, fileName, progress,
    el("div", { class: "two" }, [field(t("document_date"), docDate), field(t("document_event_date"), eventDate)]),
    field(t("document_event_link"), eventPick),
    field(t("document_notes"), notes),
    el("p", { class: "small muted", text: t("documents_sub") }),
  ]);

  openDialog({
    title: t("document_add"), body,
    actions: [
      { label: t("cancel"), kind: "ghost" },
      {
        label: t("document_upload"), kind: "primary",
        onClick: async () => {
          if (!pendingFile) { toast(t("document_selected"), "error"); return false; }
          const isPdf = pendingFile.type === "application/pdf" || pendingFile.name.toLowerCase().endsWith(".pdf");
          const max = isPdf ? 20 * 1024 * 1024 : 10 * 1024 * 1024;
          if (pendingFile.size > max) { toast(t("document_too_large"), "error"); return false; }
          let file = pendingFile;
          if (!isPdf) {
            try { file = await compressImage(pendingFile); } catch { /* send original */ }
          }
          const fd = new FormData();
          fd.append("file", file, file.name);
          fd.append("category", category.value);
          fd.append("document_date", docDate.value || "");
          fd.append("event_date", eventDate.value || "");
          fd.append("event_id", eventPick.value || "");
          fd.append("notes", notes.value || "");
          progress.hidden = false;
          const bar = progress.querySelector("span");
          try {
            await uploadDocument(fd, (pct) => { bar.style.width = `${pct}%`; });
            await refreshAfterChange();
            toast(t("document_uploaded"));
          } catch (err) {
            toast(err.message || t("api_error"), "error");
            return false;
          }
        },
      },
    ],
  });
}

/* ------------------------------------------------------------------ medication / diagnosis / allergy dialogs */
function openMedicationDialog(med) {
  const name = el("input", { type: "text", id: "med_name", maxlength: 120, value: med?.name || "" });
  const dose = el("input", { type: "text", id: "med_dose", maxlength: 80, value: med?.dose_text || "" });
  const freq = el("input", { type: "text", id: "med_freq", maxlength: 120, value: med?.frequency_text || "" });
  const start = el("input", { type: "month", id: "med_start", value: med?.start_date || "" });
  const notes = el("textarea", { id: "med_notes", rows: 2, maxlength: 500 });
  notes.value = med?.notes || "";
  const active = el("input", { type: "checkbox", id: "med_active", checked: med?.active !== false });
  openDialog({
    title: med ? t("edit") : t("medication_add"),
    body: el("div", {}, [
      field(t("medication_name"), name), field(t("medication_dose"), dose),
      field(t("medication_frequency"), freq), field(t("medication_start"), start),
      field(t("medication_notes"), notes),
      el("label", { class: "checkline" }, [active, el("span", { text: t("medication_active") })]),
    ]),
    actions: [
      { label: t("cancel"), kind: "ghost" },
      {
        label: t("save"), kind: "primary",
        onClick: async () => {
          if (!name.value.trim()) { name.focus(); return false; }
          const payload = {
            name: name.value.trim(), dose_text: dose.value.trim(), frequency_text: freq.value.trim(),
            start_date: start.value || "", notes: notes.value.trim(), active: active.checked,
          };
          try {
            if (med) await api(`/api/medications/${med.id}`, { method: "PUT", body: JSON.stringify(payload) });
            else await api("/api/medications", { method: "POST", body: JSON.stringify(payload) });
            await loadAll();
            renderProfile();
            toast(t("profile_saved"));
          } catch (err) { toast(err.message, "error"); return false; }
        },
      },
    ],
  });
}

function openDiagnosisDialog(dx) {
  const label = el("input", { type: "text", id: "dx_label", maxlength: 120, value: dx?.label || "" });
  const date = el("input", { type: "date", id: "dx_date", value: dx?.diagnosed_on || "" });
  const source = el("select", { id: "dx_source" });
  for (const [v, key] of [["patient_reported", "source_patient"], ["doctor_confirmed", "source_doctor"],
    ["document", "source_document"], ["unknown", "source_unknown"]]) {
    source.append(el("option", { value: v, text: t(key), selected: (dx?.source || "patient_reported") === v }));
  }
  const notes = el("textarea", { id: "dx_notes", rows: 2, maxlength: 500 });
  notes.value = dx?.notes || "";
  openDialog({
    title: dx ? t("edit") : t("diagnosis_add"),
    body: el("div", {}, [field(t("diagnosis_label"), label), field(t("diagnosis_date"), date),
      field(t("diagnosis_source"), source), field(t("medication_notes"), notes)]),
    actions: [
      { label: t("cancel"), kind: "ghost" },
      {
        label: t("save"), kind: "primary",
        onClick: async () => {
          if (!label.value.trim()) { label.focus(); return false; }
          const payload = { label: label.value.trim(), diagnosed_on: date.value || "", source: source.value, notes: notes.value };
          try {
            if (dx) await api(`/api/diagnoses/${dx.id}`, { method: "PUT", body: JSON.stringify(payload) });
            else await api("/api/diagnoses", { method: "POST", body: JSON.stringify(payload) });
            await loadAll(); renderProfile(); toast(t("profile_saved"));
          } catch (err) { toast(err.message, "error"); return false; }
        },
      },
    ],
  });
}

function openAllergyDialog(alg) {
  const substance = el("input", { type: "text", id: "alg_sub", maxlength: 120, value: alg?.substance || "" });
  const reaction = el("input", { type: "text", id: "alg_react", maxlength: 200, value: alg?.reaction || "" });
  const severity = el("select", { id: "alg_sev" });
  for (const [v, key] of [["mild", "severity_mild"], ["moderate", "severity_moderate"],
    ["severe", "severity_severe"], ["unknown", "severity_unknown"]]) {
    severity.append(el("option", { value: v, text: t(key), selected: (alg?.severity || "unknown") === v }));
  }
  const notes = el("textarea", { id: "alg_notes", rows: 2, maxlength: 500 });
  notes.value = alg?.notes || "";
  openDialog({
    title: alg ? t("edit") : t("allergy_add"),
    body: el("div", {}, [field(t("allergy_substance"), substance), field(t("allergy_reaction"), reaction),
      field(t("allergy_severity"), severity), field(t("medication_notes"), notes)]),
    actions: [
      { label: t("cancel"), kind: "ghost" },
      {
        label: t("save"), kind: "primary",
        onClick: async () => {
          if (!substance.value.trim()) { substance.focus(); return false; }
          const payload = { substance: substance.value.trim(), reaction: reaction.value.trim(), severity: severity.value, notes: notes.value };
          try {
            if (alg) await api(`/api/allergies/${alg.id}`, { method: "PUT", body: JSON.stringify(payload) });
            else await api("/api/allergies", { method: "POST", body: JSON.stringify(payload) });
            await loadAll(); renderProfile(); toast(t("profile_saved"));
          } catch (err) { toast(err.message, "error"); return false; }
        },
      },
    ],
  });
}

async function deleteMedication(med) {
  if (!(await confirmDialog(med.name))) return;
  try { await api(`/api/medications/${med.id}`, { method: "DELETE" }); await loadAll(); renderProfile(); toast(t("saved")); }
  catch (err) { toast(err.message, "error"); }
}
async function deleteDiagnosis(dx) {
  if (!(await confirmDialog(dx.label))) return;
  try { await api(`/api/diagnoses/${dx.id}`, { method: "DELETE" }); await loadAll(); renderProfile(); toast(t("saved")); }
  catch (err) { toast(err.message, "error"); }
}
async function deleteAllergy(alg) {
  if (!(await confirmDialog(alg.substance))) return;
  try { await api(`/api/allergies/${alg.id}`, { method: "DELETE" }); await loadAll(); renderProfile(); toast(t("saved")); }
  catch (err) { toast(err.message, "error"); }
}

/* ------------------------------------------------------------------ save day */
async function saveDay() {
  const text = $("#note").value.trim();
  if (!text) { $("#status").textContent = t("save_empty"); return; }
  const btn = $("#sendBtn");
  setBusy(btn, true, t("saving"));
  $("#status").textContent = t("saving");
  $("#status").classList.remove("err");
  try {
    const out = await api("/api/entries", {
      method: "POST", body: JSON.stringify({ text, date: todayISO() }),
    });
    $("#note").value = "";
    $("#status").textContent = out.red_flags?.length ? t("emergency_note") : t("saved");
    if (out.red_flags?.length) $("#status").classList.add("err");
    await refreshAfterChange();
  } catch (err) {
    $("#status").textContent = `${t("error_prefix")}: ${err.message}`;
    $("#status").classList.add("err");
  } finally { setBusy(btn, false); }
}

async function refreshAfterChange() {
  await loadAll();
  renderAll();
}

/* ------------------------------------------------------------------ speech */
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let rec = null;
let recording = false;

function wireMic() {
  const btn = $("#micBtn");
  const hint = $("#micHint");
  if (!SR) {
    hint.textContent = t("mic_unavailable");
    btn.disabled = true;
    return;
  }
  btn.addEventListener("click", () => {
    if (recording) { rec?.stop(); return; }
    rec = new SR();
    const chosen = $("#voiceLang").value;
    const lang = chosen === "auto" ? (currentLang() === "fr" ? "fr-FR" : currentLang() === "en" ? "en-US" : "ar-TN") : chosen;
    rec.lang = lang;
    rec.interimResults = true;
    rec.continuous = false;
    const base = $("#note").value;
    rec.onstart = () => {
      recording = true;
      btn.classList.add("rec");
      hint.textContent = t("mic_listening");
    };
    rec.onresult = (ev) => {
      let text = "";
      for (let i = ev.resultIndex; i < ev.results.length; i++) text += ev.results[i][0].transcript;
      $("#note").value = (base ? `${base} ` : "") + text;
    };
    rec.onerror = () => { hint.textContent = t("mic_unavailable"); };
    rec.onend = () => {
      recording = false;
      btn.classList.remove("rec");
      hint.textContent = t("mic_hint");
    };
    try { rec.start(); } catch { hint.textContent = t("mic_hint"); }
  });
}

/* ------------------------------------------------------------------ global actions */
function wireGlobal() {
  document.addEventListener("click", async (ev) => {
    const tr = ev.target.closest("[data-translate]");
    if (tr) {
      const text = state.texts.get(tr.dataset.translate) || "";
      const target = currentLang();
      const source = detectLang(text);
      if (source === target) { toast(t("original")); return; }
      const host = tr.closest("[data-text-host]");
      const existing = host?.querySelector(".translation-box");
      if (existing) { existing.remove(); return; }
      setBusy(tr, true, t("translating"));
      try {
        const result = await api("/api/translate", {
          method: "POST", body: JSON.stringify({ text, source, target }),
        });
        if (host) host.append(translationBox(result));
      } catch {
        toast(t("translation_unavailable"), "error");
      } finally { setBusy(tr, false); }
      return;
    }
    const tts = ev.target.closest("[data-tts]");
    if (tts) {
      const text = state.texts.get(tts.dataset.tts) || "";
      if (!speak(text)) toast(t("translation_unavailable"), "error");
    }
  });
}

/* ------------------------------------------------------------------ init */
function renderAll() {
  applyStatic();
  renderDate();
  if (state.view === "today") renderToday();
  if (state.view === "journal") renderJournal();
  if (state.view === "documents") renderDocuments();
  if (state.view === "profile") renderProfile();
  $("#onboardingCard").hidden = Boolean(state.profile?.onboarding_completed_at);
}

async function boot() {
  await initI18n();
  applyStatic();
  languageSwitcher($("#langSelect"), () => {
    applyStatic();
    renderAll();
  });
  onLangChange(() => renderAll());
  await bootChrome();
  try {
    await loadAll();
  } catch (err) {
    $("#timeline").innerHTML = "";
    $("#emptyDay").hidden = false;
    $("#emptyDay").textContent = `${t("api_error")} ${err.message}`;
  }
  renderAll();
  wireMic();
  wireGlobal();
  $("#sendBtn").addEventListener("click", saveDay);
  $("#onboardingBtn").addEventListener("click", openOnboarding);
  $("#quickGrid").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-type]");
    if (!b) return;
    if (b.dataset.type === "symptome") openSymptomDialog();
    else if (b.dataset.type === "insuline") openInsulinDialog();
    else if (b.dataset.type === "repas") openMealDialog();
    else if (b.dataset.type === "glycemie") openGlucoseDialog();
    else if (b.dataset.type === "mesure") openUploadDialog("event_photo");
    else openOtherDialog();
  });
  $$(".tab").forEach((tab) => tab.addEventListener("click", () => showView(tab.dataset.view)));
}

boot();
