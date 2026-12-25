/* Clinician review — renders structured blocks only. No free-form AI prose. */
(() => {
  "use strict";

  const $ = (s, r = document) => r.querySelector(s);
  const t = (key, ...args) => window.wa3yI18n.t(key, ...args);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  const themeToggle = $("#themeToggle");
  document.documentElement.dataset.theme = localStorage.getItem("wa3y_theme") === "dark" ? "dark" : "light";
  function updateThemeButton() {
    const dark = document.documentElement.dataset.theme === "dark";
    const label = t(dark ? "darkOff" : "darkOn");
    themeToggle.textContent = dark ? "☀" : "☾";
    themeToggle.setAttribute("aria-pressed", String(dark));
    themeToggle.setAttribute("aria-label", label);
    themeToggle.title = label;
  }
  updateThemeButton();
  themeToggle.addEventListener("click", () => {
    document.documentElement.dataset.theme =
      document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    localStorage.setItem("wa3y_theme", document.documentElement.dataset.theme);
    updateThemeButton();
  });
  document.addEventListener("wa3y:languagechange", updateThemeButton);

  const fontSizeGroup = $(".font-size-controls");
  const fontSmaller = $("#fontSmaller");
  const fontLarger = $("#fontLarger");
  const fontScales = [0.9, 1, 1.1, 1.2, 1.3];
  const baseFontSize = parseFloat(getComputedStyle(document.documentElement).fontSize);
  let fontScaleIndex = fontScales.indexOf(Number(localStorage.getItem("wa3y_font_scale")));
  if (fontScaleIndex < 0) fontScaleIndex = 1;
  function updateFontScale(persist = false) {
    const scale = fontScales[fontScaleIndex];
    document.documentElement.style.fontSize = `${baseFontSize * scale}px`;
    fontSizeGroup.setAttribute("aria-label", `${t("fontSize")}: ${Math.round(scale * 100)}%`);
    fontSmaller.disabled = fontScaleIndex === 0;
    fontLarger.disabled = fontScaleIndex === fontScales.length - 1;
    if (persist) localStorage.setItem("wa3y_font_scale", String(scale));
  }
  updateFontScale();
  fontSmaller.addEventListener("click", () => {
    fontScaleIndex = Math.max(0, fontScaleIndex - 1);
    updateFontScale(true);
  });
  fontLarger.addEventListener("click", () => {
    fontScaleIndex = Math.min(fontScales.length - 1, fontScaleIndex + 1);
    updateFontScale(true);
  });
  document.addEventListener("wa3y:languagechange", () => updateFontScale());

  const UID = (() => {
    let u = localStorage.getItem("wa3y_uid");
    if (!u) { u = "demo"; localStorage.setItem("wa3y_uid", u); }
    return u;
  })();
  let currentUser = null;
  let requireAuth = false;
  let selectedPatientId = sessionStorage.getItem("wa3y_selected_patient") || "";

  const EN_QUESTIONS = {
    "Quels sont les motifs rapportés ?": "What patterns are reported?",
    "Quelle est l’évolution sur les 14 derniers jours ?": "What changed over the last 14 days?",
    "Qu’est-ce qui n’est pas rapporté ?": "What was not reported?",
    "Quelles sont les limites et les sources ?": "What are the limitations and sources?",
  };
  const displayedQuestion = (question) =>
    window.wa3yI18n.language === "en" ? EN_QUESTIONS[question] || question : question;

  async function api(path, opts = {}) {
    const headers = { "Content-Type": "application/json", "X-User-Id": UID, ...(opts.headers || {}) };
    if (selectedPatientId) headers["X-Patient-Id"] = selectedPatientId;
    const res = await fetch(path, {
      ...opts,
      headers,
    });
    if (res.status === 401 && requireAuth) {
      location.href = "/login?next=" + encodeURIComponent("/clinician");
      throw new Error("Authentification requise");
    }
    if (!res.ok) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail || detail; } catch { /* ignore */ }
      throw new Error(detail);
    }
    return res.json();
  }

  function mediaUrl(id) {
    const qs = selectedPatientId ? `?patient_id=${encodeURIComponent(selectedPatientId)}` : "";
    return `/api/media/${encodeURIComponent(id)}${qs}`;
  }

  /* ---------------------------------------------------------------- brand */
  api("/api/brand").then((b) => {
    $("#brandName").textContent = b.name || "Wa3y";
    if (b.logo) { const img = $("#logo"); img.src = b.logo; img.hidden = false; }
    document.title = `${t("clinician")} · ${b.name || ""}`.trim();
  }).catch(() => {});

  /* ---------------------------------------------------------------- offline */
  // Offline: the free-text field goes away and only the four deterministic chips remain.
  // Same blocks, same card, no network, no model.
  function syncNetwork() {
    const off = navigator.onLine === false;
    document.body.classList.toggle("offline", off);
    const form = $("#askForm");
    if (form) form.hidden = off;
    const note = $("#offlineNote");
    if (note) note.hidden = !off;
  }
  window.addEventListener("online", syncNetwork);
  window.addEventListener("offline", syncNetwork);
  syncNetwork();

  /* ---------------------------------------------------------------- card */
  function renderCard(card, profile = {}) {
    const el = $("#card");
    if (!card || card.empty) {
      el.innerHTML = `<h2>${t("summary")}</h2>
        <p class="muted">${t("noData")}</p>
        <button class="mbtn" id="seedBtn">${t("loadDemo")}</button>`;
      $("#seedBtn")?.addEventListener("click", async () => {
        await api("/api/seed/demo", { method: "POST" });
        location.reload();
      });
      return;
    }
    const p = card.period;
    const decimal = (n) => esc(String(n).replace(".", ","));
    const initials = String(card.patient || "Patient").trim().split(/\s+/).slice(0, 2)
      .map((part) => part[0] || "").join("").toUpperCase();
    const profileBits = [
      card.profile?.age != null ? `${esc(card.profile.age)} ${t("yearsOld")}` : "",
      card.profile?.diabetes_type ? esc(String(card.profile.diabetes_type).replace("type2", "type 2").replace("type1", "type 1")) : "",
      card.profile?.weight_kg != null ? `${esc(String(card.profile.weight_kg).replace(".", ","))} kg` : "",
    ].filter(Boolean);
    const treatmentCards = card.treatments.map((treatment) => `<li class="treatment-item">
      <span class="treatment-mark" aria-hidden="true">＋</span>
      <div><strong>${esc(treatment.name)}</strong><p>${esc(treatment.dose_text)} <span>·</span> ${esc(treatment.frequency_text)}</p>
        <small>${t("since")} ${esc(treatment.since)} · ${esc(treatment.declared_taken_days)}/${esc(treatment.days_logged)} ${t("daysWithReportedDose")}</small></div>
    </li>`).join("");
    const reported = card.reported.map((r) => `<li class="symptom-chip">
      <span>${esc(r.label)}</span><strong>${esc(r.days)} j</strong>
      <small>${t("symptomAverage")} ${decimal(Math.round(r.mean * 10) / 10)} · ${t("maximum")} ${esc(r.max)}</small>
    </li>`).join("");
    const trend = card.recent_change ? (() => {
      const rc = card.recent_change, ci = rc.ci95_difference;
      return `<aside class="trend-note"><span class="trend-icon" aria-hidden="true">↗</span>
        <div><strong>${t("recentChange")}</strong>
        <p>${esc(String(rc.difference > 0 ? "+" : "") + String(rc.difference).replace(".", ","))} pts
          <span class="tag">T2</span></p>
        <small>${t("confidenceInterval")} : ${decimal(ci[0])} à ${decimal(ci[1])} · ${ci[0] <= 0 && ci[1] >= 0 ? t("uncertainInterval") : t("causalObservation")}</small>
        </div></aside>`;
    })() : "";
    const allergies = (card.allergies ?? localStorage.getItem(`wa3y_allergies_${UID}`) ?? "").trim();
    const allergyPanel = `<section class="allergy-panel"><span class="allergy-icon" aria-hidden="true">!</span>
      <div><strong>${t("declaredAllergies")}</strong><p>${allergies ? esc(allergies) : t("noAllergyForBrowser")}</p>
      <small>${t("localProfile")}</small></div></section>`;
    el.innerHTML = `<div class="summary-hero">
      <div class="patient-avatar" aria-hidden="true">${esc(initials)}</div>
      <div class="summary-identity"><span class="eyebrow">${t("consultationView")}</span>
        <h2>${t("summary")}</h2><strong>${esc(card.patient || t("patient"))}</strong>
        <p>${profileBits.length ? `${profileBits.join(" · ")}<br>` : ""}${profile.region ? `⌖ ${esc(profile.region)}<br>` : ""}${esc(p.start)} <span>→</span> ${esc(p.end)}</p></div>
      <span class="source-pill">${t("sourceJournal")}</span>
    </div>
    <div class="summary-metrics">
      <div class="metric"><span>${t("loggedDays")}</span><strong>${esc(p.days_logged)}</strong><small>${t("period")}</small></div>
      <div class="metric metric-accent"><span>${t("coverage")}</span><strong>${decimal(p.coverage_pct)}<i>%</i></strong><small>${t("daysCoverage")}</small></div>
      <div class="metric"><span>${t("longestGap")}</span><strong>${esc(p.longest_gap_days)}<i> ${t("gapDays")}</i></strong><small>${t("noEntryPeriod")}</small></div>
    </div>
    <div class="summary-section"><div class="section-title"><span>${t("declaredTreatments")}</span><small>${card.treatments.length} ${t("treatmentsInRecord")}</small></div>
      ${treatmentCards ? `<ul class="treatment-list">${treatmentCards}</ul>` : `<p class="muted small">${t("noTreatment")}</p>`}
    </div>
    ${allergyPanel}
    <div class="summary-section"><div class="section-title"><span>${t("reportedElements")}</span><small>${t("notAConclusion")}</small></div>
      ${reported ? `<ul class="symptom-list">${reported}</ul>` : `<p class="muted small">${t("noSymptoms")}</p>`}
    </div>
    <div class="not-reported"><span>${t("notReported")}</span><p>${card.not_reported.length ? card.not_reported.map(esc).join(" · ") : t("noReportedItems")}</p></div>
    ${trend}
    <section class="health-panel" id="healthPanel"><div class="section-title"><span>${t("insulinLabel")}</span><small>${t("timeMarkers")}</small></div>
      <p class="chart-loading">${t("loadingMeasures")}</p></section>`;

    $("#patientName").textContent = card.patient || "—";
    $("#periodLabel").textContent = `${p.days_logged} ${t("patientDays")}`;
  }

  function renderHealthChart(entries, declaredTreatments = []) {
    const panel = $("#healthPanel");
    if (!panel) return;
    const readings = [];
    const insulinDays = new Set();
    const treatmentNames = new Map(declaredTreatments.map((treatment) => [String(treatment.id), treatment.name || ""]));
    entries.forEach((entry) => {
      if (entry.glycemie_g_l != null && Number.isFinite(Number(entry.glycemie_g_l))) {
        readings.push({ date: entry.date, time: "", value: Number(entry.glycemie_g_l) });
      }
      (entry.events || []).forEach((event) => {
        if ((event.type === "glycemie" || event.type === "mesure") && event.value_g_l != null &&
            Number.isFinite(Number(event.value_g_l))) {
          readings.push({ date: entry.date, time: event.time || "", value: Number(event.value_g_l) });
        }
        if (event.type === "insuline") insulinDays.add(entry.date);
      });
      if ((entry.meds || []).some((name) => /insulin|insuline/i.test(name)) ||
          (entry.meds_taken || []).some((med) =>
            /insulin|insuline/i.test(med.name || treatmentNames.get(String(med.treatment_id)) || ""))) {
        insulinDays.add(entry.date);
      }
    });
    const dates = entries.map((entry) => entry.date).filter(Boolean).sort();
    const minDate = dates[0] ? new Date(`${dates[0]}T00:00:00`) : null;
    const maxDate = dates.at(-1) ? new Date(`${dates.at(-1)}T00:00:00`) : null;
    const dateLocale = window.wa3yI18n.language === "en" ? "en-US" : "fr-FR";
    const fmtDate = (date) => new Date(`${date}T00:00:00`).toLocaleDateString(dateLocale, { day: "2-digit", month: "short" });
    if (!readings.length) {
      panel.innerHTML = `<div class="section-title"><span>${t("insulinLabel")}</span><small>${t("timeMarkers")}</small></div>
        <p class="muted small">${t("noGlucosePeriod")}</p>`;
      return;
    }

    const width = 620, height = 220, left = 44, right = 18, top = 18, bottom = 36;
    const values = readings.map((item) => item.value);
    const lo = Math.min(...values), hi = Math.max(...values);
    const span = hi - lo || Math.max(0.2, hi * 0.12);
    const yMin = Math.max(0, lo - span * 0.18), yMax = hi + span * 0.18;
    const x = (item) => {
      if (!minDate || !maxDate) return (width - left - right) / 2 + left;
      const day = new Date(`${item.date}T00:00:00`).getTime();
      const fraction = item.time ? (Number(item.time.slice(0, 2)) * 60 + Number(item.time.slice(3, 5))) / 1440 : 0.5;
      if (minDate.getTime() === maxDate.getTime()) return left + fraction * (width - left - right);
      return left + ((day - minDate.getTime()) / 86400000 + fraction) /
        ((maxDate.getTime() - minDate.getTime()) / 86400000 + 1) * (width - left - right);
    };
    const y = (value) => top + (yMax - value) / (yMax - yMin) * (height - top - bottom);
    const ordered = readings.sort((a, b) => `${a.date} ${a.time}`.localeCompare(`${b.date} ${b.time}`));
    const path = ordered.map((item, index) => `${index ? "L" : "M"}${x(item).toFixed(1)},${y(item.value).toFixed(1)}`).join(" ");
    const grid = [0, 1, 2, 3].map((index) => {
      const value = yMin + (yMax - yMin) * index / 3;
      const py = y(value);
      return `<line x1="${left}" y1="${py}" x2="${width - right}" y2="${py}" class="chart-grid"/>
        <text x="${left - 8}" y="${py + 4}" text-anchor="end" class="chart-axis">${value.toFixed(1).replace(".", ",")}</text>`;
    }).join("");
    const points = ordered.map((item) => `<circle cx="${x(item).toFixed(1)}" cy="${y(item.value).toFixed(1)}" r="4.5" class="glucose-point">
      <title>${esc(item.date)}${item.time ? ` ${esc(item.time)}` : ""} · ${esc(item.value.toFixed(2).replace(".", ","))} g/L</title></circle>`).join("");
    const insulinMarkers = [...insulinDays].sort().map((date) => {
      const xpos = x({ date, time: "" });
      return `<path d="M${xpos - 4},${height - bottom + 12} L${xpos},${height - bottom + 4} L${xpos + 4},${height - bottom + 12} Z" class="insulin-point">
        <title>${esc(date)} · prise d’insuline déclarée</title></path>`;
    }).join("");
    panel.innerHTML = `<div class="section-title"><span>${t("insulinLabel")}</span><small>${readings.length} ${t("glucoseUnits")} · ${insulinDays.size} ${t("insulinDays")}</small></div>
      <div class="chart-wrap"><svg class="health-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="${t("insulinChartTitle")}">
        ${grid}<path d="${path}" class="glucose-line"/>${points}${insulinMarkers}
        <text x="${left}" y="${height - 7}" class="chart-axis">${minDate ? fmtDate(dates[0]) : ""}</text>
        <text x="${width - right}" y="${height - 7}" text-anchor="end" class="chart-axis">${maxDate ? fmtDate(dates.at(-1)) : ""}</text>
      </svg></div>
      <div class="chart-legend"><span><i class="legend-line"></i>${t("glucose")}</span><span><i class="legend-insulin"></i>${t("insulinDeclared")}</span></div>
      <p class="chart-caveat">${t("insulinChartCaveat")}</p>`;
  }

  /* ---------------------------------------------------------------- blocks */
  // Media never travels through the model: the text carries an opaque token and the
  // frontend turns it into a control that fetches the file from the device on tap.
  function renderText(s, durations = {}) {
    const dur = (id) => {
      const d = Number(durations[id]);
      if (!d || !isFinite(d)) return "";
      return ` ${Math.floor(d / 60)}:${String(Math.round(d % 60)).padStart(2, "0")}`;
    };
    return esc(s)
      .replace(/\{\{A:([A-Za-z0-9_]{1,32})\}\}/g, (_, id) =>
        `<button class="mbtn tok" data-audio="${id}" data-label="▶${dur(id)}">▶${dur(id)}</button>`)
      .replace(/\{\{I:([A-Za-z0-9_]{1,32})\}\}/g, (_, id) =>
        `<button class="mbtn tok img" data-image="${id}" aria-label="${t("viewPhoto")}">📷</button>`);
  }

  function blockHTML(b) {
    switch (b.type) {
      case "summary":
        return `<div class="blk">${b.title ? `<div class="blk-t">${esc(b.title)}</div>` : ""}
          <p>${renderText(b.text, b.durations)}</p></div>`;

      case "chain":
        return `<div class="blk"><div class="blk-t"><span class="n">2</span>${t("chain")} · ${esc(b.date)}</div>
          <ul class="chain">${b.items.map((i) => `<li><time>${esc(i.time || "--:--")}</time>
            <span><span class="kind">${esc(i.kind)}</span><span class="sep"> · </span>${esc(i.text)}${
              (i.regions || []).map((r) => `<span class="reg">${esc(r)}</span>`).join("")
            }</span></li>`).join("")}</ul></div>`;

      case "quote":
        return `<div class="blk"><div class="blk-t"><span class="n">3</span>${t("patientWords")}</div>
          <blockquote class="quote"><span class="txt">${renderText(b.text, b.durations)}</span>
          <span class="meta">${esc(b.date)}${b.audio ? ` · ${t("patientQuote")}` : ""}</span></blockquote></div>`;

      case "media": {
        const tokens = b.tokens || [
          ...(b.audio || []).map((id) => `{{A:${id}}}`),
          ...(b.images || []).map((id) => `{{I:${id}}}`),
        ].join(" ");
        return `<div class="blk"><div class="blk-t"><span class="n">4</span>${t("mediaBlock")}</div>
          <div class="media-row">${renderText(tokens, b.durations)}</div></div>`;
      }

      case "stats":
        return `<div class="blk"><div class="blk-t"><span class="n">5</span>${t("statistics")}</div><div class="stats">
          ${b.items.map((i) => `<div class="stat"><span class="slot">${esc(i.slot || "T1")}</span>
            <span class="lbl">${esc(i.label)}</span><span class="val">${esc(i.value)}</span></div>`).join("")}
          </div></div>`;

      case "limits":
        return `<div class="blk"><div class="blk-t"><span class="n">6</span>${t("limitsSources")}</div>
          <p class="limits">${esc(b.text)}<br>${t("sourcesLabel")} : <span class="src">${esc((b.sources || []).join(" · ") || t("noSources"))}</span></p></div>`;

      case "refusal":
        return `<div class="blk refusal"><div class="blk-t"><span class="n">!</span>${t("outsideScope")}</div>
          <p>${esc(b.text)}</p>
          ${b.observed?.length ? `<ul>${b.observed.map((o) => `<li>${esc(o)}</li>`).join("")}</ul>` : ""}</div>`;

      default:
        return ""; // unknown block types are dropped, never rendered raw
    }
  }

  function aiCardHTML(msg) {
    const blocks = (msg.blocks || []).map(blockHTML).join("");
    const mode = msg.mode === "déterministe" ? t("deterministic") : msg.mode || t("deterministic");
    return `<div class="ai" data-id="${esc(msg.id || "")}">
      <div class="ai-head"><span class="dotlive"></span>${t("structuredAnswer")} · ${esc(mode)}</div>
      ${blocks}
      <div class="ai-foot">
        <span>${(msg.sources || []).length} ${t("sentSources")}</span>
        <button data-deid>${t("modelData")}</button>
      </div>
    </div>`;
  }

  function doctorBubble(text) {
    const d = document.createElement("div");
    d.className = "bubble me";
    d.textContent = text;
    return d;
  }

  const uiData = { card: null, profile: {}, entries: [], treatments: [] };
  let threadMessages = [];

  function addAI(msg) {
    const wrap = document.createElement("div");
    wrap.innerHTML = aiCardHTML(msg);
    const node = wrap.firstElementChild;
    $("#thread").appendChild(node);
    scrollDown();
  }

  function scrollDown() {
    const s = $("#scroll");
    requestAnimationFrame(() => { s.scrollTop = s.scrollHeight; });
  }

  /* ---------------------------------------------------------------- media */
  const player = new Audio();
  let playingBtn = null;

  function stopAudio() {
    player.pause();
    if (playingBtn) { playingBtn.classList.remove("playing"); playingBtn.textContent = playingBtn.dataset.label || `▶ ${t("audio")}`; }
    playingBtn = null;
  }

  document.addEventListener("click", async (ev) => {
    const audioBtn = ev.target.closest("[data-audio]");
    if (audioBtn) {
      const id = audioBtn.dataset.audio;
      if (playingBtn === audioBtn) { stopAudio(); return; }
      stopAudio();
      audioBtn.dataset.label = audioBtn.textContent;
      player.src = mediaUrl(id);
      try {
        await player.play();
        playingBtn = audioBtn;
        audioBtn.classList.add("playing");
        audioBtn.textContent = `⏸ ${t("playing")}`;
        player.onended = stopAudio;
      } catch {
        audioBtn.classList.add("unavailable");
        audioBtn.textContent = t("mediaUnavailable");
      }
      return;
    }

    const imgBtn = ev.target.closest("[data-image]");
    if (imgBtn) {
      const id = imgBtn.dataset.image;
      const body = $("#mediaBody");
      body.innerHTML = `<p class="muted small">${t("loading")}</p>`;
      $("#mediaModal").hidden = false;
      const img = new Image();
      img.alt = t("attachment");
      img.onload = () => { body.innerHTML = ""; body.appendChild(img); };
      img.onerror = () => {
        body.innerHTML = `<p class="unavailable">${t("mediaUnavailable")}</p>`;
        imgBtn.classList.add("unavailable");
        imgBtn.textContent = t("mediaUnavailable");
      };
      img.src = mediaUrl(id);
      return;
    }

    if (ev.target.closest("[data-deid]")) { openDeid(); return; }
    if (ev.target.closest("[data-close]") || ev.target.classList.contains("modal")) {
      $("#mediaModal").hidden = true;
      $("#deidModal").hidden = true;
    }
  });

  /* ---------------------------------------------------------------- deid */
  async function openDeid() {
    $("#deidSent").textContent = "…";
    $("#deidRetained").innerHTML = "";
    $("#deidModal").hidden = false;
    try {
      const p = await api("/api/deid/preview");
      $("#deidSent").textContent = JSON.stringify(p.sent, null, 2);
      $("#deidRetained").innerHTML = (p.retained || []).map((r) => `<li>${esc(r)}</li>`).join("");
    } catch (e) {
      $("#deidSent").textContent = `${t("error")}: ${e.message}`;
    }
  }
  $("#deidBtn").addEventListener("click", openDeid);

  /* ---------------------------------------------------------------- ask */
  let busy = false;
  async function ask(question) {
    if (busy || !question.trim()) return;
    busy = true;
    $("#askInput").disabled = true;
    $("#thread").appendChild(doctorBubble(displayedQuestion(question.trim())));
    threadMessages.push({ role: "doctor", text: question.trim() });
    scrollDown();
    const thinking = document.createElement("div");
    thinking.className = "ai";
    thinking.innerHTML = `<div class="ai-head"><span class="dotlive"></span>${t("structuredAnswer")}</div>
      <div class="blk"><div class="skel"></div><div class="skel short"></div></div>`;
    $("#thread").appendChild(thinking);
    scrollDown();
    try {
      const out = await api("/api/doctor/ask", {
        method: "POST",
        body: JSON.stringify({ question: question.trim() }),
      });
      thinking.remove();
      threadMessages.push(out.message);
      addAI(out.message);
      $("#askInput").value = "";
    } catch (e) {
      thinking.remove();
      const err = document.createElement("div");
      err.className = "bubble ai";
      err.textContent = `${t("error")}: ${e.message}. ${t("retry")}`;
      $("#thread").appendChild(err);
      threadMessages.push({ role: "error", message: e.message });
    } finally {
      busy = false;
      $("#askInput").disabled = false;
      $("#askInput").focus();
    }
  }

  $("#askForm").addEventListener("submit", (e) => {
    e.preventDefault();
    ask($("#askInput").value);
  });

  $("#chips").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-q]");
    if (b) ask(b.dataset.q);
  });

  document.addEventListener("wa3y:languagechange", () => {
    updateThemeButton();
    document.title = `${t("clinician")} · ${$("#brandName").textContent || "Wa3y"}`;
    if (uiData.card) renderCard(uiData.card, uiData.profile);
    if (uiData.card) renderHealthChart(uiData.entries, uiData.treatments);
    if (!busy) {
      $("#thread").replaceChildren();
      threadMessages.forEach((message) => {
        if (message.role === "doctor") $("#thread").appendChild(doctorBubble(displayedQuestion(message.text)));
        else if (message.role === "error") {
          const error = document.createElement("div");
          error.className = "bubble ai";
          error.textContent = `${t("error")}: ${message.message}. ${t("retry")}`;
          $("#thread").appendChild(error);
        } else addAI(message);
      });
      scrollDown();
    }
  });

  /* ---------------------------------------------------------------- boot */
  async function loadSelectedPatient() {
    $("#thread").replaceChildren();
    threadMessages = [];
    if (!selectedPatientId && currentUser && currentUser.role === "doctor") {
      $("#card").innerHTML = `<h2>${t("summary")}</h2><p class="muted">${t("noPatientsLinked")}</p>`;
      $("#patientName").textContent = "—";
      $("#periodLabel").textContent = "—";
      return;
    }
    const rLink = $("#reportLink");
    if (rLink) {
      rLink.href = selectedPatientId
        ? `/report?patient_id=${encodeURIComponent(selectedPatientId)}`
        : `/report?user=${encodeURIComponent(UID)}`;
    }
    const [card, thread, entries, treatments, profile] = await Promise.all([
      api("/api/doctor/card"),
      api("/api/doctor/thread"),
      api("/api/entries"),
      api("/api/treatments"),
      api("/api/profile"),
    ]);
    uiData.card = card;
    uiData.profile = profile;
    uiData.entries = entries.entries || [];
    uiData.treatments = treatments.treatments || [];
    threadMessages = thread.thread || [];
    renderCard(uiData.card, uiData.profile);
    renderHealthChart(uiData.entries, uiData.treatments);
    threadMessages.forEach((m) => {
      if (m.role === "doctor") $("#thread").appendChild(doctorBubble(displayedQuestion(m.text)));
      else addAI(m);
    });
    if (!(thread.thread || []).length && !card.empty) {
      // one deterministic opener, so the screen is never blank
      const openerQuestion = "Quels sont les motifs rapportés ?";
      const out = await api("/api/doctor/ask", {
        method: "POST",
        body: JSON.stringify({ question: openerQuestion }),
      });
      $("#thread").appendChild(doctorBubble(displayedQuestion(openerQuestion)));
      threadMessages.push({ role: "doctor", text: openerQuestion });
      threadMessages.push(out.message);
      addAI(out.message);
    }
    scrollDown();
  }

  function renderPatientSelector(patients) {
    const sel = $("#patientSelect");
    if (!patients.length) {
      sel.hidden = true;
      selectedPatientId = "";
      return;
    }
    sel.hidden = false;
    if (!patients.some((p) => p.patient_id === selectedPatientId)) {
      selectedPatientId = patients[0].patient_id;
    }
    sessionStorage.setItem("wa3y_selected_patient", selectedPatientId);
    sel.innerHTML = patients.map((p) => {
      const label = `${p.display_name || p.email} (${p.days_logged} j)`;
      return `<option value="${esc(p.patient_id)}"${p.patient_id === selectedPatientId ? " selected" : ""}>${esc(label)}</option>`;
    }).join("");
  }

  $("#patientSelect")?.addEventListener("change", async (e) => {
    selectedPatientId = e.target.value;
    sessionStorage.setItem("wa3y_selected_patient", selectedPatientId);
    try { await loadSelectedPatient(); }
    catch (err) { $("#card").innerHTML = `<h2>${t("error")}</h2><p class="muted">${esc(err.message)}</p>`; }
  });

  $("#linkForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const code = $("#linkCodeInput").value.trim();
    if (!code) return;
    try {
      const out = await api("/api/doctor/link", { method: "POST", body: JSON.stringify({ code }) });
      $("#linkCodeInput").value = "";
      selectedPatientId = out.patient_id;
      sessionStorage.setItem("wa3y_selected_patient", selectedPatientId);
      renderPatientSelector(out.patients || []);
      await loadSelectedPatient();
    } catch (err) {
      alert(err.message);
    }
  });

  $("#logoutBtn")?.addEventListener("click", async () => {
    await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
    sessionStorage.removeItem("wa3y_selected_patient");
    location.href = "/login";
  });

  (async () => {
    try {
      const h = await fetch("/api/health").then((r) => r.json());
      requireAuth = Boolean(h.require_auth);
      const meRes = await fetch("/api/auth/me");
      if (meRes.ok) {
        const me = await meRes.json();
        currentUser = me.user;
        if (currentUser.role === "patient") {
          location.href = "/patient";
          return;
        }
        $("#logoutBtn").hidden = false;
        $("#doctorBadge").textContent = currentUser.display_name || currentUser.email;
        $("#doctorBadge").removeAttribute("data-i18n");
        $("#linkForm").hidden = false;
        const list = await api("/api/doctor/patients");
        renderPatientSelector(list.patients || []);
      } else if (requireAuth) {
        location.href = "/login?next=/clinician";
        return;
      }
      await loadSelectedPatient();
    } catch (e) {
      $("#card").innerHTML = `<h2>${t("error")}</h2><p class="muted">${esc(e.message)}</p>`;
    }
  })();
})();
