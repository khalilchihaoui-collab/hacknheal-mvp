/* Patient — Derja. Logs a day, quick-adds an event, plays nothing back. */
(() => {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const t = (key, ...args) => window.wa3yI18n.t(key, ...args);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  const UID = (() => {
    let u = localStorage.getItem("wa3y_uid");
    if (!u) { u = "demo"; localStorage.setItem("wa3y_uid", u); }
    return u;
  })();
  let currentUser = null;
  let requireAuth = false;

  async function api(path, opts = {}) {
    const isForm = opts.body instanceof FormData;
    const headers = { "X-User-Id": UID, ...(opts.headers || {}) };
    if (!isForm && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
    const res = await fetch(path, {
      ...opts,
      headers,
    });
    if (res.status === 401 && requireAuth) {
      location.href = "/login?next=" + encodeURIComponent("/patient");
      throw new Error("Authentification requise");
    }
    if (!res.ok) {
      let d = res.statusText;
      try { d = (await res.json()).detail || d; } catch { /* ignore */ }
      throw new Error(d);
    }
    return res.json();
  }

  const todayISO = () => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  };
  const nowHM = () => {
    const d = new Date();
    return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  };

  const KIND = { insuline: "insulin", glycemie: "bloodSugar", repas: "meal", activite: "activity",
                 mesure: "measurement", symptome: "symptom", autre: "other" };
  const SYMPTOM = { fatigue: "تعب", headache: "وجيعة راس", dizziness: "دوخة", nausea: "غثيان",
                    pain: "وجيعة", brain_fog: "تشويش", thirst: "عطش", blurred_vision: "شوفة مغبشة",
                    tingling_feet: "تنميل في ساقين" };

  // The data stays clinical (French) so the clinician reads one language; the patient screen
  // speaks derja. Free text the patient typed is never translated.
  const DETAIL_AR = {
    "poids": "وزن", "glycémie": "سكّر الدم", "petit-déjeuner": "فطور", "déjeuner": "غدا",
    "dîner": "عشا", "collation": "سناك", "marche 25 min": "مشية 25 دقيقة",
    "course 25 min": "جري 25 دقيقة", "brain fog": "تشويش", "fatigue": "تعب",
    "vertiges": "دوخة", "sueurs, tremblements": "عرق و رجفة", "maux de tête": "وجيعة راس",
    "soif": "عطش", "picotements aux pieds": "تنميل في ساقين", "nausée": "غثيان",
    "douleur": "وجيعة", "vision floue": "شوفة مغبشة",
  };
  const SITE_AR = { abdomen_l: "كرش يسار", abdomen_r: "كرش يمين", thigh_l: "فخذ يسار",
                    thigh_r: "فخذ يمين", upper_arm_l: "ذراع يسار", upper_arm_r: "ذراع يمين" };
  const REGION_KEYS = {
    head: "regionHead", neck: "regionNeck", chest_l: "regionChestLeft", chest_r: "regionChestRight",
    abdomen: "regionAbdomen", pelvis: "regionPelvis", arm_l: "regionArmLeft", arm_r: "regionArmRight",
    forearm_l: "regionForearmLeft", forearm_r: "regionForearmRight", hand_l: "regionHandLeft",
    hand_r: "regionHandRight", thigh_l: "regionThighLeft", thigh_r: "regionThighRight",
    shin_l: "regionShinLeft", shin_r: "regionShinRight", foot_l: "regionFootLeft", foot_r: "regionFootRight",
    back_head: "regionBackHead", back_neck: "regionBackNeck",
    back_upper_l: "regionBackUpperLeft", back_upper_r: "regionBackUpperRight",
    back_lower_l: "regionBackLowerLeft", back_lower_r: "regionBackLowerRight",
    back_hip_l: "regionBackHipLeft", back_hip_r: "regionBackHipRight",
    back_arm_l: "regionBackArmLeft", back_arm_r: "regionBackArmRight",
    back_forearm_l: "regionBackForearmLeft", back_forearm_r: "regionBackForearmRight",
    back_hand_l: "regionBackHandLeft", back_hand_r: "regionBackHandRight",
    back_thigh_l: "regionBackThighLeft", back_thigh_r: "regionBackThighRight",
    back_shin_l: "regionBackShinLeft", back_shin_r: "regionBackShinRight",
    back_foot_l: "regionBackFootLeft", back_foot_r: "regionBackFootRight",
  };
  const REGION_TEXT = (id) => t(REGION_KEYS[id] || "other");
  const SITE_KEYS = {
    upper_arm_l: "siteArmLeft", upper_arm_r: "siteArmRight", abdomen_l: "siteAbdomenLeft",
    abdomen_r: "siteAbdomenRight", thigh_l: "siteThighLeft", thigh_r: "siteThighRight",
  };

  function detailAr(raw) {
    const s = String(raw || "");
    if (!s) return "";
    if (DETAIL_AR[s]) return DETAIL_AR[s];
    const head = s.split(" : ")[0];
    if (DETAIL_AR[head] && s.includes(" : ")) return s.replace(head, DETAIL_AR[head]);
    const site = Object.keys(SITE_AR).find((k) => s.startsWith(k));
    if (site) return s.replace(site, SITE_AR[site]).replace("insuline glargine", "إنسولين");
    return s;
  }

  /* ---------------------------------------------------------------- brand + date */
  api("/api/brand").then((b) => {
    $("#brandName").textContent = b.name || "وعي";
    if (b.logo) { const i = $("#logo"); i.src = b.logo; i.hidden = false; }
    document.title = `${b.name || "وعي"} · ${t("today")}`;
  }).catch(() => {});
  document.addEventListener("wa3y:languagechange", () => {
    document.title = `${$("#brandName").textContent || "وعي"} · ${t("today")}`;
  });

  function updateDateLine() {
    const locale = ({ ar: "ar-TN", fr: "fr-FR", en: "en-US" })[window.wa3yI18n.language];
    $("#dateLine").textContent = new Date().toLocaleDateString(locale, {
      weekday: "long", day: "numeric", month: "long",
    });
  }
  updateDateLine();

  /* ---------------------------------------------------------------- timeline */
  let timelinePhotoUrls = [];
  function renderTimeline(entry, reportTimes = [], journalPhotos = []) {
    timelinePhotoUrls.forEach((url) => URL.revokeObjectURL(url));
    timelinePhotoUrls = [];
    const ul = $("#timeline");
    const empty = $("#emptyDay");
    ul.innerHTML = "";
    const events = (entry && entry.events) || [];
    const note = entry && (entry.raw_text || entry.notes) ? (entry.raw_text || entry.notes) : "";
    const serverAttachments = (entry && entry.attachments) || [];
    const serverPhotos = serverAttachments.filter((a) => a.kind === "photo");
    if (!events.length && !note && !journalPhotos.length && !serverPhotos.length) { empty.hidden = false; return; }
    empty.hidden = true;
    const locale = ({ ar: "ar-TN", fr: "fr-FR", en: "en-US" })[window.wa3yI18n.language];
    const timeQueues = new Map();
    reportTimes.forEach((item) => {
      const key = `${item.type}|${item.time}|${item.detail}`;
      if (!timeQueues.has(key)) timeQueues.set(key, []);
      timeQueues.get(key).push(item.recordedAt);
    });
    const attById = new Map(serverAttachments.map((a) => [a.id, a]));
    events.forEach((ev) => {
      const li = document.createElement("li");
      const sev = ev.severity ? `<span class="sev">${esc(ev.severity)}/10</span>` : "";
      const key = `${ev.type}|${ev.time || ""}|${ev.detail || ""}`;
      const recordedAt = timeQueues.get(key)?.shift();
      const recordedLabel = recordedAt
        ? `<small class="recorded-time">${esc(t("happened"))} ${esc(ev.time || "--:--")} · ${esc(t("recorded"))} ${esc(new Date(recordedAt).toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" }))}</small>`
        : "";
      const detail = ev.value_g_l
        ? `${Number(ev.value_g_l).toFixed(2).replace(".", ",")} g/L`
        : esc(detailAr(ev.detail));
      const att = ev.attachment_id ? attById.get(ev.attachment_id) : null;
      const attHtml = att && att.kind === "photo"
        ? `<a href="/api/media/${encodeURIComponent(att.id)}" target="_blank" rel="noopener"><img src="/api/media/${encodeURIComponent(att.id)}" alt="${esc(t("photo"))}" style="max-height:140px;border-radius:10px;margin-top:6px;display:block"></a>`
        : "";
      li.innerHTML = `<time>${esc(ev.time || "--:--")}</time>
        <span><span class="k">${esc(t(KIND[ev.type] || "other"))}</span>
        <span class="d"> · ${window.wa3yI18n.language === "ar" ? detail : (ev.value_g_l ? detail : esc(ev.detail || ""))}</span>${sev}${recordedLabel}${attHtml}</span>`;
      ul.appendChild(li);
    });
    journalPhotos.forEach((photo) => {
      const li = document.createElement("li");
      const imageUrl = URL.createObjectURL(photo.image);
      timelinePhotoUrls.push(imageUrl);
      li.className = "timeline-photo";
      li.innerHTML = `<time>${esc(photo.time || "--:--")}</time>
        <span><span class="k">${esc(t("photo"))}</span>${photo.note ? `<span class="d"> · ${esc(photo.note)}</span>` : ""}
        <small class="recorded-time">${esc(t("recorded"))} ${esc(new Date(photo.recordedAt).toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" }))}</small>
        <a href="${imageUrl}" target="_blank" rel="noopener"><img src="${imageUrl}" alt="${esc(t("photo"))}"></a></span>`;
      ul.appendChild(li);
    });
    if (!events.length && note) {
      const li = document.createElement("li");
      li.innerHTML = `<time>--:--</time><span><span class="k">${esc(t("note"))}</span>
        <span class="d"> · ${esc(note)}</span></span>`;
      ul.appendChild(li);
    }
  }

  async function getJournalPhotos(date) {
    const records = await medicalRequest("journalPhotos", "readonly", (store) => store.getAll());
    return records.filter((record) => record.uid === UID && record.date === date)
      .sort((a, b) => String(a.time).localeCompare(String(b.time)));
  }

  async function refresh() {
    try {
      const out = await api("/api/entries");
      const entries = out.entries || [];
      const today = todayISO();
      const todayEntry = entries.find((e) => e.date === today) || null;
      const journalPhotos = await getJournalPhotos(today);
      const entry = todayEntry;
      const reportTimes = entry ? await getEventReportTimes(entry.date) : [];
      renderTimeline(entry, reportTimes, journalPhotos);
      if (!entry && !journalPhotos.length) {
        $("#status").textContent = t("noDataToday");
      }
    } catch (e) {
      $("#status").textContent = `${t("error")}: ${e.message}`;
      $("#status").classList.add("err");
    }
  }
  document.addEventListener("wa3y:languagechange", () => {
    updateDateLine();
    refresh();
    const nextMedicalLanguage = window.wa3yI18n.language === "ar" ? "ar" : window.wa3yI18n.language;
    if (medicalLanguage !== nextMedicalLanguage) {
      medicalLanguage = nextMedicalLanguage;
      localStorage.setItem("wa3y_med_lang", medicalLanguage);
      applyMedicalLanguage();
    }
  });

  /* ---------------------------------------------------------------- mic */
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null, recording = false;

  if (!SR) {
    $("#micHint").textContent = t("micUnsupported");
  }

  $("#micBtn").addEventListener("click", () => {
    if (!SR) { $("#note").focus(); return; }
    if (recording) { rec && rec.stop(); return; }
    rec = new SR();
    rec.lang = "ar-TN";
    rec.interimResults = true;
    rec.continuous = false;
    const base = $("#note").value;
    rec.onstart = () => { recording = true; $("#micBtn").classList.add("rec"); $("#micHint").textContent = t("micListening"); };
    rec.onresult = (ev) => {
      let text = "";
      for (let i = ev.resultIndex; i < ev.results.length; i++) text += ev.results[i][0].transcript;
      $("#note").value = (base ? base + " " : "") + text;
    };
    rec.onerror = () => { $("#micHint").textContent = t("micNotHeard"); };
    rec.onend = () => {
      recording = false;
      $("#micBtn").classList.remove("rec");
      $("#micHint").textContent = t("typeInstead");
    };
    try { rec.start(); } catch { $("#micHint").textContent = t("micRetry"); }
  });

  /* ---------------------------------------------------------------- save day */
  async function saveDay() {
    const text = $("#note").value.trim();
    if (!text) { $("#status").textContent = t("writeBeforeSave"); return; }
    const btn = $("#sendBtn");
    btn.disabled = true;
    $("#status").textContent = t("saving");
    $("#status").classList.remove("err");
    try {
      const out = await api("/api/entries", {
        method: "POST",
        body: JSON.stringify({ text, date: todayISO() }),
      });
      $("#note").value = "";
      if (out.red_flags && out.red_flags.length) {
        $("#status").textContent = t("urgent");
        $("#status").classList.add("err");
      } else {
        $("#status").textContent = t("saved");
      }
      await refresh();
    } catch (e) {
      $("#status").textContent = `${t("failed")}: ${e.message}`;
      $("#status").classList.add("err");
    } finally {
      btn.disabled = false;
    }
  }
  $("#sendBtn").addEventListener("click", saveDay);

  /* ---------------------------------------------------------------- quick add sheet */
  const sheet = $("#sheet");
  const body = $("#sheetBody");
  let sheetPhotoPreviewUrl = "";

  function openSheet(title, html, wire) {
    $("#sheetTitle").textContent = title;
    body.innerHTML = html;
    sheet.hidden = false;
    wire && wire();
  }
  function closeSheet() {
    sheet.hidden = true;
    body.innerHTML = "";
    if (sheetPhotoPreviewUrl) URL.revokeObjectURL(sheetPhotoPreviewUrl);
    sheetPhotoPreviewUrl = "";
  }

  document.addEventListener("click", (e) => {
    if (e.target.closest("[data-close]") || e.target === sheet) closeSheet();
  });

  async function postEvent(payload) {
    const recordedAt = new Date().toISOString();
    const date = payload.date || todayISO();
    $("#status").classList.remove("err");
    let reportTimeSaved = true;
    try {
      await api("/api/events", { method: "POST", body: JSON.stringify({ date, ...payload }) });
      try {
        await medicalRequest("eventTimes", "readwrite", (store) => store.add({
          uid: UID, date, type: payload.type, time: payload.time || "",
          detail: payload.detail || "", recordedAt,
        }));
      } catch {
        reportTimeSaved = false;
      }
      closeSheet();
      $("#status").textContent = reportTimeSaved ? t("added") : t("localTimeUnavailable");
      await refresh();
    } catch (error) {
      $("#status").textContent = `${t("failed")}: ${error.message}`;
      $("#status").classList.add("err");
    }
  }

  const PAIN_LEVELS = [
    { severity: 2, icon: "🙂", label: "painMild" },
    { severity: 6, icon: "😣", label: "painModerate" },
    { severity: 10, icon: "😫", label: "painSevere" },
  ];

  function injectionMapSVG(counts) {
    const points = [
      { id: "upper_arm_l", x: 148, y: 106 },
      { id: "upper_arm_r", x: 52, y: 106 },
      { id: "abdomen_l", x: 112, y: 151 },
      { id: "abdomen_r", x: 88, y: 151 },
      { id: "thigh_l", x: 114, y: 240 },
      { id: "thigh_r", x: 86, y: 240 },
    ];
    const markers = points.map((point) => {
      const label = t(SITE_KEYS[point.id]);
      return `<g class="injection-point${counts[point.id] ? " has-count" : ""}"
      data-injection-site="${point.id}" data-site-label="${label}" role="button" tabindex="0"
      aria-label="${label}: ${counts[point.id] || 0}">
      <circle class="point-hit" cx="${point.x}" cy="${point.y}" r="16"></circle>
      <circle class="point-core" cx="${point.x}" cy="${point.y}" r="9"></circle>
      <text class="point-count" x="${point.x}" y="${point.y + 3}">${counts[point.id] || "+"}</text>
      </g>`;
    }).join("");
    return bodyMapSVG("front", counts, markers, "injection-map");
  }

  function wireInjectionMap(counts) {
    const list = body.querySelector("#injectionSites");
    const update = () => {
      body.querySelectorAll("[data-injection-site]").forEach((marker) => {
        const n = counts[marker.dataset.injectionSite] || 0;
        marker.classList.toggle("has-count", n > 0);
        marker.querySelector(".point-count").textContent = n || "+";
        marker.setAttribute("aria-label", `${marker.dataset.siteLabel}: ${n}`);
      });
      body.querySelectorAll("[data-site-count]").forEach((counter) => {
        counter.textContent = String(counts[counter.dataset.siteCount] || 0);
      });
      const total = Object.values(counts).reduce((sum, n) => sum + n, 0);
      $("#injectionTotal").textContent = String(total);
      $("#saveInjections").disabled = total === 0;
    };
    const adjust = (id, delta) => {
      const next = Math.max(0, Math.min(20, (counts[id] || 0) + delta));
      if (next) counts[id] = next;
      else delete counts[id];
      update();
    };
    list.addEventListener("click", (event) => {
      const marker = event.target.closest("[data-injection-site]");
      if (marker) { adjust(marker.dataset.injectionSite, 1); return; }
      const button = event.target.closest("[data-site-action]");
      if (button) adjust(button.dataset.siteAction, Number(button.dataset.delta));
    });
    list.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      const marker = event.target.closest("[data-injection-site]");
      if (marker) { event.preventDefault(); adjust(marker.dataset.injectionSite, 1); }
    });
    update();
  }

  /* ---------------------------------------------------------------- front/back body maps */
  const BODY_FRONT = [
    { id: "head", ar: "راس", tag: "ellipse", cx: 100, cy: 34, rx: 20, ry: 24 },
    { id: "neck", d: "M88 57 Q100 62 112 57 L115 74 Q100 79 85 74 Z", x: 100, y: 66 },
    { id: "chest_l", d: "M101 75 Q119 69 137 79 L129 128 Q115 134 101 127 Z", x: 116, y: 101 },
    { id: "chest_r", d: "M99 75 Q81 69 63 79 L71 128 Q85 134 99 127 Z", x: 84, y: 101 },
    { id: "abdomen", d: "M72 128 Q100 136 128 128 L130 174 Q100 183 70 174 Z", x: 100, y: 151 },
    { id: "pelvis", d: "M71 174 Q100 184 129 174 L125 207 Q100 215 75 207 Z", x: 100, y: 193 },
    { id: "arm_l", d: "M137 77 Q145 74 150 84 L164 127 Q162 136 153 137 L135 102 Z", x: 148, y: 106 },
    { id: "arm_r", d: "M63 77 Q55 74 50 84 L36 127 Q38 136 47 137 L65 102 Z", x: 52, y: 106 },
    { id: "forearm_l", d: "M153 137 Q162 135 165 143 L174 185 Q172 194 163 195 L151 158 Z", x: 162, y: 164 },
    { id: "forearm_r", d: "M47 137 Q38 135 35 143 L26 185 Q28 194 37 195 L49 158 Z", x: 38, y: 164 },
    { id: "hand_l", d: "M163 194 Q172 190 178 198 L181 210 Q177 220 167 215 L159 205 Z", x: 171, y: 205 },
    { id: "hand_r", d: "M37 194 Q28 190 22 198 L19 210 Q23 220 33 215 L41 205 Z", x: 29, y: 205 },
    { id: "thigh_l", d: "M101 208 Q113 211 125 206 L123 270 Q118 280 105 273 Z", x: 114, y: 240 },
    { id: "thigh_r", d: "M99 208 Q87 211 75 206 L77 270 Q82 280 95 273 Z", x: 86, y: 240 },
    { id: "shin_l", d: "M105 274 Q114 279 123 270 L120 339 Q116 347 107 342 Z", x: 115, y: 308 },
    { id: "shin_r", d: "M95 274 Q86 279 77 270 L80 339 Q84 347 93 342 Z", x: 85, y: 308 },
    { id: "foot_l", d: "M107 340 Q115 345 120 337 Q131 342 133 352 Q130 358 105 356 Z", x: 119, y: 349 },
    { id: "foot_r", d: "M93 340 Q85 345 80 337 Q69 342 67 352 Q70 358 95 356 Z", x: 81, y: 349 },
  ];

  const BODY_BACK = [
    { id: "back_head", tag: "ellipse", cx: 100, cy: 34, rx: 20, ry: 24, x: 100, y: 34 },
    { id: "back_neck", d: "M88 57 Q100 62 112 57 L115 74 Q100 79 85 74 Z", x: 100, y: 66 },
    { id: "back_upper_l", d: "M101 75 Q119 69 137 79 L129 128 Q115 134 101 127 Z", x: 116, y: 101 },
    { id: "back_upper_r", d: "M99 75 Q81 69 63 79 L71 128 Q85 134 99 127 Z", x: 84, y: 101 },
    { id: "back_lower_l", d: "M101 128 Q115 134 129 128 L130 174 Q115 180 101 174 Z", x: 116, y: 151 },
    { id: "back_lower_r", d: "M99 128 Q85 134 71 128 L70 174 Q85 180 99 174 Z", x: 84, y: 151 },
    { id: "back_hip_l", d: "M101 174 Q115 180 129 174 L125 207 Q113 212 101 207 Z", x: 114, y: 193 },
    { id: "back_hip_r", d: "M99 174 Q85 180 71 174 L75 207 Q87 212 99 207 Z", x: 86, y: 193 },
    { id: "back_arm_l", d: "M137 77 Q145 74 150 84 L164 127 Q162 136 153 137 L135 102 Z", x: 148, y: 106 },
    { id: "back_arm_r", d: "M63 77 Q55 74 50 84 L36 127 Q38 136 47 137 L65 102 Z", x: 52, y: 106 },
    { id: "back_forearm_l", d: "M153 137 Q162 135 165 143 L174 185 Q172 194 163 195 L151 158 Z", x: 162, y: 164 },
    { id: "back_forearm_r", d: "M47 137 Q38 135 35 143 L26 185 Q28 194 37 195 L49 158 Z", x: 38, y: 164 },
    { id: "back_hand_l", d: "M163 194 Q172 190 178 198 L181 210 Q177 220 167 215 L159 205 Z", x: 171, y: 205 },
    { id: "back_hand_r", d: "M37 194 Q28 190 22 198 L19 210 Q23 220 33 215 L41 205 Z", x: 29, y: 205 },
    { id: "back_thigh_l", d: "M101 208 Q113 211 125 206 L123 270 Q118 280 105 273 Z", x: 114, y: 240 },
    { id: "back_thigh_r", d: "M99 208 Q87 211 75 206 L77 270 Q82 280 95 273 Z", x: 86, y: 240 },
    { id: "back_shin_l", d: "M105 274 Q114 279 123 270 L120 339 Q116 347 107 342 Z", x: 115, y: 308 },
    { id: "back_shin_r", d: "M95 274 Q86 279 77 270 L80 339 Q84 347 93 342 Z", x: 85, y: 308 },
    { id: "back_foot_l", d: "M107 340 Q115 345 120 337 Q131 342 133 352 Q130 358 105 356 Z", x: 119, y: 349 },
    { id: "back_foot_r", d: "M93 340 Q85 345 80 337 Q69 342 67 352 Q70 358 95 356 Z", x: 81, y: 349 },
  ];

  function bodyMapSVG(view = "front", injectionCounts = null, injectionMarkers = "", extraClass = "") {
    const regions = view === "back" ? BODY_BACK : BODY_FRONT;
    const shapes = regions.map((region) => {
      const { id, tag = "path", d, x, y, ...geo } = region;
      const shape = tag === "ellipse"
        ? `<ellipse ${Object.entries(geo).map(([key, value]) => `${key}="${value}"`).join(" ")}`
        : `<path d="${d}"`;
      const interaction = injectionCounts
        ? `class="body-region" aria-hidden="true"`
        : `data-region="${id}" data-view="${view}" data-center-x="${x ?? 100}" data-center-y="${y ?? 34}" role="button" aria-label="${REGION_TEXT(id)}" tabindex="0"`;
      return `${shape} ${interaction}></${tag}>`;
    }).join("");
    const silhouette = view === "back"
      ? `<g class="body-base" aria-hidden="true">
          <ellipse cx="100" cy="34" rx="20" ry="24"/>
          <path d="M88 57 Q100 62 112 57 L115 74 Q132 68 141 78 L151 128 L137 134 L130 117 L130 174 Q130 190 124 207 L76 207 Q70 190 70 174 L70 117 L63 134 L49 128 L59 78 Q68 68 85 74 Z"/>
          <path d="M59 79 Q52 73 47 84 L34 128 Q32 137 41 140 L51 137 L66 101 Z M141 79 Q148 73 153 84 L166 128 Q168 137 159 140 L149 137 L134 101 Z"/>
          <path d="M41 137 Q32 135 29 144 L21 185 Q20 195 30 198 L39 197 L50 157 Z M159 137 Q168 135 171 144 L179 185 Q180 195 170 198 L161 197 L150 157 Z"/>
          <path d="M30 195 Q22 191 17 200 L16 211 Q20 220 32 216 L41 206 Z M170 195 Q178 191 183 200 L184 211 Q180 220 168 216 L159 206 Z"/>
          <path d="M76 204 Q87 211 99 207 L96 277 L76 277 Z M101 207 Q113 211 124 204 L124 277 L104 277 Z"/>
          <path d="M76 274 L96 274 L93 343 L80 343 Z M104 274 L124 274 L120 343 L107 343 Z"/>
          <path d="M80 340 Q87 345 94 339 Q101 343 100 354 Q94 359 68 356 Q67 346 80 340 Z M107 339 Q114 345 120 340 Q133 346 132 356 Q106 359 100 354 Q99 343 107 339 Z"/>
          <path class="back-detail" d="M100 75 L100 205
            M96 93 Q87 82 78 91 L83 119 Q91 126 98 119
            M104 93 Q113 82 122 91 L117 119 Q109 126 102 119
            M98 125 Q100 130 102 125 M98 138 Q100 143 102 138 M98 151 Q100 156 102 151 M98 164 Q100 169 102 164 M98 177 Q100 182 102 177 M98 190 Q100 195 102 190
            M77 181 Q88 195 99 199 M123 181 Q112 195 101 199"/>
        </g>`
      : `<g class="body-base" aria-hidden="true">
          <ellipse cx="100" cy="34" rx="20" ry="24"/>
          <path d="M88 57 Q100 62 112 57 L115 74 Q132 68 141 78 L151 128 L137 134 L130 117 L130 174 Q130 190 124 207 L76 207 Q70 190 70 174 L70 117 L63 134 L49 128 L59 78 Q68 68 85 74 Z"/>
          <path d="M59 79 Q52 73 47 84 L34 128 Q32 137 41 140 L51 137 L66 101 Z M141 79 Q148 73 153 84 L166 128 Q168 137 159 140 L149 137 L134 101 Z"/>
          <path d="M41 137 Q32 135 29 144 L21 185 Q20 195 30 198 L39 197 L50 157 Z M159 137 Q168 135 171 144 L179 185 Q180 195 170 198 L161 197 L150 157 Z"/>
          <path d="M30 195 Q22 191 17 200 L16 211 Q20 220 32 216 L41 206 Z M170 195 Q178 191 183 200 L184 211 Q180 220 168 216 L159 206 Z"/>
          <path d="M76 204 Q87 211 99 207 L96 277 L76 277 Z M101 207 Q113 211 124 204 L124 277 L104 277 Z"/>
          <path d="M76 274 L96 274 L93 343 L80 343 Z M104 274 L124 274 L120 343 L107 343 Z"/>
          <path d="M80 340 Q87 345 94 339 Q101 343 100 354 Q94 359 68 356 Q67 346 80 340 Z M107 339 Q114 345 120 340 Q133 346 132 356 Q106 359 100 354 Q99 343 107 339 Z"/>
        </g>`;
    const mapClass = `body${injectionCounts ? " injection-map" : ""}${extraClass ? ` ${extraClass}` : ""}`;
    return `<svg class="${mapClass}" viewBox="0 0 200 380" role="group" aria-label="${t(view === "back" ? "bodyBack" : "bodyFront")}">${silhouette}<g class="body-regions">${shapes}</g>${injectionMarkers}<g class="pain-markers" aria-live="polite"></g></svg>`;
  }

  function wireBodyMap(picked, getSeverity) {
    const canvas = body.querySelector("#painMapCanvas");
    let view = "front";
    const paint = () => {
      const svg = canvas.querySelector(".body");
      if (!svg) return;
      const severity = getSeverity();
      const color = painColor(severity);
      svg.querySelectorAll("[data-region]").forEach((el) => {
        const selected = picked.some((point) => point.view === view && point.id === el.dataset.region);
        el.classList.toggle("on", selected);
        if (selected) el.style.setProperty("--pain-color", color);
        else el.style.removeProperty("--pain-color");
      });
      const markers = svg.querySelector(".pain-markers");
      markers.replaceChildren(...picked.filter((point) => point.view === view).map((point) => {
        const marker = document.createElementNS("http://www.w3.org/2000/svg", "circle");
        marker.setAttribute("class", "pain-marker");
        marker.setAttribute("cx", point.x.toFixed(1));
        marker.setAttribute("cy", point.y.toFixed(1));
        marker.setAttribute("r", "5");
        marker.setAttribute("fill", color);
        marker.setAttribute("aria-label", `${REGION_TEXT(point.id)} · ${severity}/10`);
        return marker;
      }));
      const labels = [...new Set(picked.map((point) => point.id))].map(REGION_TEXT).filter(Boolean);
      $("#picked").textContent = labels.join(" · ");
    };
    const toggle = (el, clientX, clientY) => {
      const svg = canvas.querySelector(".body");
      const rect = svg.getBoundingClientRect();
      const x = clientX === undefined ? Number(el.dataset.centerX) : (clientX - rect.left) * 200 / rect.width;
      const y = clientY === undefined ? Number(el.dataset.centerY) : (clientY - rect.top) * 380 / rect.height;
      const existing = picked.findIndex((point) => point.view === view && point.id === el.dataset.region
        && Math.hypot(point.x - x, point.y - y) < 8);
      if (existing >= 0) picked.splice(existing, 1);
      else picked.push({ id: el.dataset.region, view, x, y });
      paint();
    };
    canvas.addEventListener("click", (ev) => {
      const viewButton = ev.target.closest("[data-body-view]");
      if (viewButton) {
        view = viewButton.dataset.bodyView;
        canvas.querySelector("#bodyViewLabel").textContent = t(view === "back" ? "bodyBack" : "bodyFront");
        canvas.querySelectorAll("[data-body-view]").forEach((button) => {
          button.setAttribute("aria-pressed", String(button.dataset.bodyView === view));
        });
        canvas.querySelector("#bodyMapArt").innerHTML = bodyMapSVG(view);
        paint();
        return;
      }
      const el = ev.target.closest("[data-region]");
      if (el) toggle(el, ev.clientX, ev.clientY);
    });
    canvas.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter" && ev.key !== " ") return;
      const el = ev.target.closest("[data-region]");
      if (el) { ev.preventDefault(); toggle(el); }
    });
    paint();
    return { refresh: paint };
  }

  function painColor(severity) {
    if (severity >= 10) return "#B3261E";
    if (severity >= 6) return "#E36B64";
    return "#F5B7B2";
  }

  $("#grid").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-type]");
    if (!b) return;
    const type = b.dataset.type;

    if (type === "symptome") {
      openSheet(t("symptomTitle"), `
        <span class="label">${t("severityLabel")}</span>
        <div class="faces pain-levels" id="faces" role="group" aria-label="${t("severityLabel")}">
          ${PAIN_LEVELS.map((level) => `<button type="button" data-sev="${level.severity}" aria-label="${t(level.label)}" aria-pressed="false"><span aria-hidden="true">${level.icon}</span><small>${t(level.label)}</small></button>`).join("")}
        </div>
        <span class="label">${t("symptomDetail")}</span>
        <input type="text" id="detail" placeholder="${t("symptomExample")}">
        <label class="label" for="occurredTime">${t("occurredTime")}</label>
        <input type="time" id="occurredTime" value="${nowHM()}">
        <section id="painMapCanvas" class="where" aria-label="${t("bodyLocation")}">
          <div class="body-map-heading"><span class="label">${t("bodyLocation")}</span><span id="bodyViewLabel" class="body-view-label">${t("bodyFront")}</span></div>
          <p class="body-map-hint">${t("painMapHint")}</p>
          <div class="body-view-switch" role="group" aria-label="${t("bodyMap")}">
            <button type="button" data-body-view="front" aria-pressed="true">${t("bodyFront")}</button>
            <button type="button" data-body-view="back" aria-pressed="false">${t("bodyBack")}</button>
          </div>
          <div id="bodyMapArt">${bodyMapSVG()}</div>
          <div class="pain-legend"><span>${t("painMild")}</span><i aria-hidden="true"></i><span>${t("painSevere")}</span></div>
          <p class="picked" id="picked" aria-live="polite"></p>
        </section>
        <div class="row"><button class="primary" id="ok">${t("add")}</button><button class="ghost" data-close>${t("close")}</button></div>`,
        () => {
          let sev = PAIN_LEVELS[0].severity;
          const picked = [];
          const painMap = wireBodyMap(picked, () => sev);
          $("#faces").addEventListener("click", (ev) => {
            const f = ev.target.closest("[data-sev]");
            if (!f) return;
            sev = Number(f.dataset.sev);
            [...$("#faces").children].forEach((c) => {
              const selected = c === f;
              c.classList.toggle("on", selected);
              c.setAttribute("aria-pressed", String(selected));
            });
            painMap.refresh();
          });
          $("#faces").children[0].classList.add("on");
          $("#faces").children[0].setAttribute("aria-pressed", "true");
          $("#ok").addEventListener("click", () => {
            const detail = $("#detail").value.trim() || "عرض";
            postEvent({ time: $("#occurredTime").value || nowHM(), type: "symptome", detail, severity: sev,
                        regions: [...new Set(picked.map((point) => point.id))] });
          });
        });
      return;
    }

    if (type === "glycemie") {
      openSheet(t("bloodSugar"), `
        <span class="label">${t("glucoseField")}</span>
        <input type="number" id="val" step="0.01" min="0.2" max="6" placeholder="1,20">
        <div class="row"><button class="primary" id="ok">${t("add")}</button><button class="ghost" data-close>${t("close")}</button></div>`,
        () => {
          $("#ok").addEventListener("click", () => {
            const v = parseFloat($("#val").value.replace(",", "."));
            if (!v || v <= 0) { $("#val").focus(); return; }
            postEvent({ time: nowHM(), type: "glycemie", detail: "glycémie", value_g_l: v });
          });
        });
      return;
    }

    if (type === "mesure") {
      openSheet(t("photoTitle"), `
        <p class="map-hint">${t("photoPrivacy")}</p>
        <label class="label" for="journalPhoto">${t("choosePhotoLimit")}</label>
        <input type="file" id="journalPhoto" accept="image/*">
        <img id="journalPhotoPreview" class="photo-preview" alt="${t("photoPreview")}" hidden>
        <label class="label" for="photoNote">${t("photoQuestion")}</label>
        <input type="text" id="photoNote" maxlength="160" placeholder="${t("photoExample")}">
        <label class="label" for="photoTime">${t("occurredTime")}</label>
        <input type="time" id="photoTime" value="${nowHM()}">
        <div class="row"><button class="primary" id="saveJournalPhoto">${t("saveDay")} · ${t("photo")}</button><button class="ghost" data-close>${t("close")}</button></div>`,
        () => {
          $("#journalPhoto").addEventListener("change", () => {
            const file = $("#journalPhoto").files[0];
            const preview = $("#journalPhotoPreview");
            if (sheetPhotoPreviewUrl) URL.revokeObjectURL(sheetPhotoPreviewUrl);
            sheetPhotoPreviewUrl = "";
            preview.hidden = true;
            if (!file) return;
            if (!file.type.startsWith("image/") || file.size > PHOTO_MAX) {
              $("#status").textContent = t("chooseImage");
              $("#status").classList.add("err");
              $("#journalPhoto").value = "";
              return;
            }
            sheetPhotoPreviewUrl = URL.createObjectURL(file);
            preview.src = sheetPhotoPreviewUrl;
            preview.hidden = false;
          });
          $("#saveJournalPhoto").addEventListener("click", async () => {
            const button = $("#saveJournalPhoto");
            let image;
            try { image = photoFrom($("#journalPhoto")); }
            catch {
              $("#status").textContent = t("chooseImage");
              $("#status").classList.add("err");
              return;
            }
            if (!image) {
              $("#journalPhoto").focus();
              $("#status").textContent = t("choosePhotoBefore");
              return;
            }
            button.disabled = true;
            try {
              const fd = new FormData();
              fd.append("file", image);
              fd.append("date", todayISO());
              fd.append("time", $("#photoTime").value || nowHM());
              fd.append("note", $("#photoNote").value.trim());
              fd.append("category", "autre");
              await api("/api/media/upload", { method: "POST", body: fd });
              closeSheet();
              $("#status").classList.remove("err");
              $("#status").textContent = t("photoStored");
              await refresh();
            } catch (error) {
              button.disabled = false;
              $("#status").textContent = `${t("imageSaveError")}: ${error.message}`;
              $("#status").classList.add("err");
            }
          });
        });
      return;
    }

    if (type === "insuline") {
      const sites = [["upper_arm_l", "siteArmLeft"], ["upper_arm_r", "siteArmRight"],
        ["abdomen_l", "siteAbdomenLeft"], ["abdomen_r", "siteAbdomenRight"],
        ["thigh_l", "siteThighLeft"], ["thigh_r", "siteThighRight"]];
      openSheet(t("insulin"), `
        <p class="map-hint">${t("insulinInstructions")}</p>
        <div class="injection-layout" id="injectionSites">
          ${injectionMapSVG({})}
          <div class="site-count-list">${sites.map(([id, labelKey]) => {
            const label = t(labelKey);
            return `<div class="site-count-row">
            <span>${label}</span>
            <button type="button" data-site-action="${id}" data-delta="-1" aria-label="${t("decreaseInjection", label)}">−</button>
            <b data-site-count="${id}">0</b>
            <button type="button" data-site-action="${id}" data-delta="1" aria-label="${t("increaseInjection", label)}">＋</button>
          </div>`;
          }).join("")}</div>
        </div>
        <div class="injection-summary">${t("injectionCount")} <strong id="injectionTotal">0</strong></div>
        <label class="label" for="injectionDate">${t("injectionDay")}</label>
        <input type="date" id="injectionDate" value="${todayISO()}">
        <label class="label" for="injectionTime">${t("injectionTime")}</label>
        <input type="time" id="injectionTime" value="${nowHM()}">
        <div class="row"><button class="primary" id="saveInjections" disabled>${t("saveInjections")}</button><button class="ghost" data-close>${t("close")}</button></div>`,
        () => {
          const counts = {};
          wireInjectionMap(counts);
          $("#saveInjections").addEventListener("click", async () => {
            const total = Object.values(counts).reduce((sum, n) => sum + n, 0);
            if (!total) return;
            const saveButton = $("#saveInjections");
            saveButton.disabled = true;
            const date = $("#injectionDate").value || todayISO();
            const time = $("#injectionTime").value || nowHM();
            const selected = Object.entries(counts).flatMap(([site, count]) => Array(count).fill(site));
            let saved = 0, reportTimesSaved = true;
            try {
              for (const site of selected) {
                const recordedAt = new Date().toISOString();
                await api("/api/events", {
                  method: "POST",
                  body: JSON.stringify({ date, time, type: "insuline", detail: site, site }),
                });
                saved++;
                try {
                  await medicalRequest("eventTimes", "readwrite", (store) => store.add({
                    uid: UID, date, type: "insuline", time, detail: site, recordedAt,
                  }));
                } catch { reportTimesSaved = false; }
              }
              closeSheet();
              $("#status").classList.remove("err");
              $("#status").textContent = reportTimesSaved
                ? t("injectionsSaved", saved) : t("injectionsPartial", saved);
              await refresh();
            } catch (error) {
              $("#status").textContent = t("partialFailure", saved, selected.length, error.message);
              $("#status").classList.add("err");
              if (!saved) saveButton.disabled = false;
              await refresh();
            }
          });
        });
      return;
    }

    if (type === "repas") {
      openSheet(t("meal"), `
        <span class="label">${t("whatDidYouEat")}</span>
        <input type="text" id="meal" placeholder="${t("mealExample")}">
        <span class="label">${t("mealWhen")}</span>
        <div class="faces" id="mealType">
          <button data-t="petit_dejeuner">${t("breakfast")}</button><button data-t="dejeuner">${t("lunch")}</button>
          <button data-t="diner">${t("dinner")}</button><button data-t="collation">${t("snack")}</button>
        </div>
        <div class="row"><button class="primary" id="ok">${t("add")}</button><button class="ghost" data-close>${t("close")}</button></div>`,
        () => {
          let mealType = "dejeuner";
          $("#mealType").addEventListener("click", (ev) => {
            const b2 = ev.target.closest("[data-t]");
            if (!b2) return;
            mealType = b2.dataset.t;
            [...$("#mealType").children].forEach((c) => c.classList.toggle("on", c === b2));
          });
          $("#mealType").children[1].classList.add("on");
          $("#ok").addEventListener("click", () => {
            const d = $("#meal").value.trim();
            if (!d) { $("#meal").focus(); return; }
            postEvent({ time: nowHM(), type: "repas", meal_type: mealType, detail: d });
          });
        });
      return;
    }

    openSheet(t("other"), `
      <span class="label">${t("otherEvent")}</span>
      <input type="text" id="free" placeholder="${t("derjaPlaceholder")}">
      <div class="row"><button class="primary" id="ok">${t("add")}</button><button class="ghost" data-close>${t("close")}</button></div>`,
      () => {
        $("#ok").addEventListener("click", () => {
          const d = $("#free").value.trim();
          if (!d) { $("#free").focus(); return; }
          postEvent({ time: nowHM(), type: "autre", detail: d });
        });
      });
  });

  /* ---------------------------------------------------------------- local medical file + appearance */
  const MEDICAL_TEXT = {
    ar: {
      dir: "rtl", title: "ملفّي الصحي", intro: "معلوماتك اللي تسجّلها إنت، باش تلقاهم في بلاصة وحدة.",
      privacy: "الأدوية والفحوصات وتصاورهم ووقت تدوين الأحداث والحساسيّات يبقاو في المتصفح هذا. معلومات البروفايل تتسجّل في تطبيق الديمو. ما تستعملش معلومات حقيقية حسّاسة.",
      profile: "معلوماتي وحساسيّاتي", profileName: "الاسم اللي تحب يظهر", profileAge: "العمر",
      profileDiabetes: "نوع السكري", profileWeight: "الوزن (كغ)", profileHeight: "الطول (سم)",
      profileRegion: "المدينة / المنطقة", profileAllergies: "الحساسيّات اللي صرّحت بيهم",
      allergyPrivacy: "الحساسيّات تتخزّن في المتصفح هذا فقط وتظهر في مراجعة الطبيب على نفس الجهاز.",
      saveProfile: "احفظ معلوماتي", profileSaved: "تسجّلت معلومات البروفايل ✓",
      profileLoadError: "ما نجّمش نحمّل البروفايل.", profileSaveError: "ما نجّمش نحفظ البروفايل.",
      language: "لغة الملف", medicines: "أدويتي", tests: "تحالِيلي وفحوصاتي",
      medName: "اسم الدوا *", medPhoto: "تصويرة العلبة ولا الوصفة (اختياري)", photoLimit: "تصويرة واحدة، حتى 8 ميغا. ما تتبعثش من الجهاز.",
      dose: "الكمية المكتوبة في الوصفة", frequency: "قدّاش من مرة؟", schedule: "وقتاش تاخذو؟ (اختياري)",
      start: "وقتاش بديت؟", end: "وقتاش وفّيت؟ (اختياري)", prescriber: "الطبيب أو الصيدلي (اختياري)",
      notes: "ملاحظات أخرى (اختياري)", saveMed: "زيد الدوا", medEmpty: "ما تسجّل حتى دوا توّا.",
      testName: "اسم التحليل ولا الفحص *", testDate: "التاريخ", testPlace: "وين عملتو؟",
      testResult: "النتيجة ولا ملاحظة (اختياري)", testPhoto: "تصويرة النتيجة (اختياري)",
      saveTest: "زيد الفحص", testEmpty: "ما تسجّل حتى فحص توّا.", disclaimer: "هذا دفتر للمعلومات اللي صرّحت بيها إنت. ما يعطيش تشخيص ولا نصيحة، وما يبدّلش الوصفة ولا كلام طبيبك.",
      medSaved: "تسجّل الدوا في المتصفح ✓", testSaved: "تسجّل الفحص في المتصفح ✓",
      saveError: "ما نجّمش نسجّل. تأكّد من مساحة المتصفح وعاود.", photoError: "اختار تصويرة صحيحة ما تفوتش 8 ميغا.",
      storageError: "التخزين في المتصفح موش متاح. جرّب متصفح آخر ولا راجع إعداداتو.",
      delete: "امسح", confirmDelete: "تحب تمسح المعلومة هاذي والتصويرة متاعها؟",
      date: "التاريخ", place: "المكان", result: "النتيجة", scheduleLabel: "الوقت",
      doseLabel: "الكمية المكتوبة", frequencyLabel: "عدد المرات", startLabel: "بديت",
      endLabel: "وفّيت", prescriberLabel: "الطبيب/الصيدلي", notesLabel: "ملاحظات",
      darkOn: "فعّل الوضع الداكن", darkOff: "فعّل الوضع الفاتح",
    },
    fr: {
      dir: "ltr", title: "Mon dossier de santé", intro: "Rassemblez ici les informations que vous avez déclarées.",
      privacy: "Médicaments, examens, photos, allergies et heures de saisie restent dans ce navigateur. Les informations du profil sont enregistrées par le serveur de démonstration. N’utilisez pas de vraies données sensibles.",
      profile: "Mon profil et mes allergies", profileName: "Nom à afficher", profileAge: "Âge",
      profileDiabetes: "Type de diabète", profileWeight: "Poids (kg)", profileHeight: "Taille (cm)",
      profileRegion: "Ville / région", profileAllergies: "Allergies déclarées",
      allergyPrivacy: "Les allergies sont enregistrées uniquement dans ce navigateur et visibles dans la revue clinicien sur ce même appareil.",
      saveProfile: "Enregistrer mon profil", profileSaved: "Profil enregistré ✓",
      profileLoadError: "Impossible de charger le profil.", profileSaveError: "Impossible d’enregistrer le profil.",
      language: "Langue du dossier", medicines: "Mes médicaments", tests: "Mes analyses et examens",
      medName: "Nom du médicament *", medPhoto: "Photo de la boîte ou de l’ordonnance (facultatif)", photoLimit: "Une photo, jusqu’à 8 Mo. Elle reste sur cet appareil.",
      dose: "Quantité telle qu’indiquée sur l’ordonnance", frequency: "Combien de prises ?", schedule: "À quel moment ? (facultatif)",
      start: "Date de début", end: "Date de fin (facultatif)", prescriber: "Médecin ou pharmacien (facultatif)",
      notes: "Autres notes (facultatif)", saveMed: "Ajouter le médicament", medEmpty: "Aucun médicament enregistré.",
      testName: "Nom de l’analyse ou de l’examen *", testDate: "Date", testPlace: "Lieu de l’examen",
      testResult: "Résultat ou note (facultatif)", testPhoto: "Photo du résultat (facultatif)",
      saveTest: "Ajouter l’examen", testEmpty: "Aucun examen enregistré.", disclaimer: "Ce dossier conserve les informations que vous déclarez. Il ne fournit ni diagnostic ni conseil et ne remplace pas l’ordonnance ou l’avis de votre médecin.",
      medSaved: "Médicament enregistré dans le navigateur ✓", testSaved: "Examen enregistré dans le navigateur ✓",
      saveError: "Enregistrement impossible. Vérifiez l’espace disponible dans le navigateur et réessayez.", photoError: "Choisissez une image valide de 8 Mo maximum.",
      storageError: "Le stockage local du navigateur n’est pas disponible. Essayez un autre navigateur ou vérifiez ses réglages.",
      delete: "Supprimer", confirmDelete: "Supprimer cette information et sa photo ?",
      date: "Date", place: "Lieu", result: "Résultat", scheduleLabel: "Moment",
      doseLabel: "Quantité déclarée", frequencyLabel: "Fréquence", startLabel: "Début",
      endLabel: "Fin", prescriberLabel: "Médecin/pharmacien", notesLabel: "Notes",
      darkOn: "Activer le thème sombre", darkOff: "Activer le thème clair",
    },
    en: {
      dir: "ltr", title: "My health record", intro: "Keep the information you enter together in one place.",
      privacy: "Medicines, tests, photos, allergies and logging times stay in this browser. Profile details are stored by the demo server. Do not enter real sensitive health data.",
      profile: "My profile and allergies", profileName: "Display name", profileAge: "Age",
      profileDiabetes: "Diabetes type", profileWeight: "Weight (kg)", profileHeight: "Height (cm)",
      profileRegion: "City / region", profileAllergies: "Declared allergies",
      allergyPrivacy: "Allergies are stored only in this browser and appear in clinician review on this same device.",
      saveProfile: "Save my profile", profileSaved: "Profile saved ✓",
      profileLoadError: "Could not load the profile.", profileSaveError: "Could not save the profile.",
      language: "Record language", medicines: "My medicines", tests: "My tests and examinations",
      medName: "Medicine name *", medPhoto: "Photo of package or prescription (optional)", photoLimit: "One photo, up to 8 MB. It stays on this device.",
      dose: "Amount as written on the prescription", frequency: "How many times?", schedule: "When do you take it? (optional)",
      start: "Start date", end: "End date (optional)", prescriber: "Doctor or pharmacist (optional)",
      notes: "Other notes (optional)", saveMed: "Add medicine", medEmpty: "No medicines recorded yet.",
      testName: "Test or examination name *", testDate: "Date", testPlace: "Where was it done?",
      testResult: "Result or note (optional)", testPhoto: "Photo of the result (optional)",
      saveTest: "Add test", testEmpty: "No tests recorded yet.", disclaimer: "This record stores information you enter. It does not provide a diagnosis or advice and does not replace your prescription or clinician’s guidance.",
      medSaved: "Medicine saved in this browser ✓", testSaved: "Test saved in this browser ✓",
      saveError: "Could not save. Check available browser storage and try again.", photoError: "Choose a valid image no larger than 8 MB.",
      storageError: "Browser storage is unavailable. Try another browser or check its settings.",
      delete: "Delete", confirmDelete: "Delete this information and its photo?",
      date: "Date", place: "Place", result: "Result", scheduleLabel: "Timing",
      doseLabel: "Reported amount", frequencyLabel: "Frequency", startLabel: "Started",
      endLabel: "Ended", prescriberLabel: "Doctor/pharmacist", notesLabel: "Notes",
      darkOn: "Enable dark theme", darkOff: "Enable light theme",
    },
  };
  let medicalLanguage = localStorage.getItem("wa3y_med_lang");
  if (!MEDICAL_TEXT[medicalLanguage]) medicalLanguage = "ar";
  let medicalDbPromise;
  const MEDICAL_DB = "wa3y-medical-records";
  const PHOTO_MAX = 8 * 1024 * 1024;
  let recordImageUrls = [];

  function medicalText(key) { return MEDICAL_TEXT[medicalLanguage][key]; }

  function applyMedicalLanguage() {
    const text = MEDICAL_TEXT[medicalLanguage];
    const labels = {
      medicalTitle: "title", medicalIntro: "intro", medicalPrivacy: "privacy",
      profileSectionTitle: "profile", profileNameLabel: "profileName", profileAgeLabel: "profileAge",
      profileDiabetesLabel: "profileDiabetes", profileWeightLabel: "profileWeight",
      profileHeightLabel: "profileHeight", profileRegionLabel: "profileRegion",
      profileAllergiesLabel: "profileAllergies", allergyPrivacy: "allergyPrivacy",
      saveProfile: "saveProfile",
      medSectionTitle: "medicines", testSectionTitle: "tests", medNameLabel: "medName",
      medPhotoLabel: "medPhoto", photoLimit: "photoLimit", medDoseLabel: "dose",
      medFrequencyLabel: "frequency", medScheduleLabel: "schedule", medStartLabel: "start",
      medEndLabel: "end", medPrescriberLabel: "prescriber", medNotesLabel: "notes",
      saveMed: "saveMed", medEmpty: "medEmpty", testNameLabel: "testName",
      testDateLabel: "testDate", testPlaceLabel: "testPlace", testResultLabel: "testResult",
      testPhotoLabel: "testPhoto", testPhotoLimit: "photoLimit", saveTest: "saveTest",
      testEmpty: "testEmpty", medicalDisclaimer: "disclaimer",
    };
    Object.entries(labels).forEach(([id, key]) => { $(`#${id}`).textContent = text[key]; });
    $("#medicalView").dir = text.dir;
    $("#medicalView").lang = medicalLanguage === "ar" ? "ar" : medicalLanguage;
    document.querySelectorAll("[data-med-lang]").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.medLang === medicalLanguage));
    });
    $("#medDose").placeholder = text.dose;
    $("#medFrequency").placeholder = medicalLanguage === "ar" ? "مثال: مرّتين في النهار" :
      medicalLanguage === "fr" ? "Ex. : deux fois par jour" : "e.g. twice a day";
    $("#medSchedule").placeholder = medicalLanguage === "ar" ? "مثال: الصباح وبعد العشا" :
      medicalLanguage === "fr" ? "Ex. : matin et après le dîner" : "e.g. morning and after dinner";
    $("#themeToggle").setAttribute("aria-label", text.darkOn);
    $("#themeToggle").title = text.darkOn;
    updateThemeButton();
    renderMedicalRecords();
  }

  let patientProfileLoaded = false;
  async function loadPatientProfile() {
    try {
      const profile = await api("/api/profile");
      $("#profileName").value = profile.display_name || "";
      $("#profileAge").value = profile.age ?? "";
      $("#profileDiabetes").value = profile.diabetes_type || "";
      $("#profileWeight").value = profile.weight_kg ?? "";
      $("#profileHeight").value = profile.height_cm ?? "";
      $("#profileRegion").value = profile.region || "";
      $("#profileAllergies").value = profile.allergies_text ?? (localStorage.getItem(`wa3y_allergies_${UID}`) || "");
      patientProfileLoaded = true;
    } catch (error) {
      $("#medicalStatus").textContent = `${medicalText("profileLoadError")} (${error.message})`;
      $("#medicalStatus").classList.add("err");
    }
  }

  $("#patientProfileForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = $("#saveProfile");
    button.disabled = true;
    $("#medicalStatus").classList.remove("err");
    try {
      const numberOrNull = (selector) => $(selector).value === "" ? null : Number($(selector).value);
      await api("/api/profile", {
        method: "PUT",
        body: JSON.stringify({
          display_name: $("#profileName").value.trim(),
          age: numberOrNull("#profileAge"),
          diabetes_type: $("#profileDiabetes").value.trim(),
          weight_kg: numberOrNull("#profileWeight"),
          height_cm: numberOrNull("#profileHeight"),
          region: $("#profileRegion").value.trim(),
          allergies_text: $("#profileAllergies").value.trim(),
        }),
      });
      localStorage.setItem(`wa3y_allergies_${UID}`, $("#profileAllergies").value.trim());
      $("#medicalStatus").textContent = medicalText("profileSaved");
      patientProfileLoaded = true;
    } catch (error) {
      $("#medicalStatus").textContent = `${medicalText("profileSaveError")} (${error.message})`;
      $("#medicalStatus").classList.add("err");
    } finally {
      button.disabled = false;
    }
  });

  function openMedicalDb() {
    if (!window.indexedDB) return Promise.reject(new Error("IndexedDB is unavailable"));
    if (!medicalDbPromise) {
      medicalDbPromise = new Promise((resolve, reject) => {
        const request = indexedDB.open(MEDICAL_DB, 3);
        request.onupgradeneeded = () => {
          const db = request.result;
          if (!db.objectStoreNames.contains("medicines")) db.createObjectStore("medicines", { keyPath: "id" });
          if (!db.objectStoreNames.contains("tests")) db.createObjectStore("tests", { keyPath: "id" });
          if (!db.objectStoreNames.contains("eventTimes")) db.createObjectStore("eventTimes", { autoIncrement: true });
          if (!db.objectStoreNames.contains("journalPhotos")) db.createObjectStore("journalPhotos", { keyPath: "id" });
        };
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error || new Error("Could not open medical storage"));
      }).catch((error) => {
        medicalDbPromise = null;
        throw error;
      });
    }
    return medicalDbPromise;
  }

  function medicalRequest(storeName, mode, action) {
    return openMedicalDb().then((db) => new Promise((resolve, reject) => {
      const tx = db.transaction(storeName, mode);
      let result;
      const request = action(tx.objectStore(storeName));
      request.onsuccess = () => { result = request.result; };
      request.onerror = () => reject(request.error || new Error("Medical record request failed"));
      tx.oncomplete = () => resolve(result);
      tx.onerror = () => reject(tx.error || new Error("Medical record transaction failed"));
      tx.onabort = () => reject(tx.error || new Error("Medical record transaction was aborted"));
    }));
  }

  async function getEventReportTimes(date) {
    try {
      const records = await medicalRequest("eventTimes", "readonly", (store) => store.getAll());
      return records.filter((record) => record.uid === UID && record.date === date)
        .sort((a, b) => String(a.recordedAt).localeCompare(String(b.recordedAt)));
    } catch (error) {
      $("#status").textContent = `${t("localTimeUnavailable")} (${error.message})`;
      $("#status").classList.add("err");
      return [];
    }
  }

  function addMedicalRecord(storeName, data) {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    return medicalRequest(storeName, "readwrite", (store) =>
      store.add({ ...data, id, uid: UID, createdAt: new Date().toISOString() }));
  }

  async function getMedicalRecords(storeName) {
    const records = await medicalRequest(storeName, "readonly", (store) => store.getAll());
    return records.filter((record) => record.uid === UID)
      .sort((a, b) => String(b.date || b.start || b.createdAt).localeCompare(String(a.date || a.start || a.createdAt)));
  }

  async function deleteMedicalRecord(storeName, id) {
    const db = await openMedicalDb();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(storeName, "readwrite");
      const store = tx.objectStore(storeName);
      const request = store.get(id);
      request.onsuccess = () => {
        if (request.result && request.result.uid === UID) store.delete(id);
      };
      request.onerror = () => reject(request.error || new Error("Could not find medical record"));
      tx.oncomplete = resolve;
      tx.onerror = () => reject(tx.error || new Error("Could not delete medical record"));
      tx.onabort = () => reject(tx.error || new Error("Medical record deletion was aborted"));
    });
  }

  function photoFrom(input) {
    const file = input.files && input.files[0];
    if (!file) return null;
    if (!file.type.startsWith("image/") || file.size > PHOTO_MAX) throw new Error("invalid photo");
    return file;
  }

  function recordDetails(record, keys) {
    return keys.filter(([field]) => record[field])
      .map(([field, label]) => `<p><b>${esc(medicalText(label))}:</b> ${esc(record[field])}</p>`).join("");
  }

  function renderRecordList(list, empty, records, type) {
    const storeName = type === "medicine" ? "medicines" : "tests";
    $(empty).hidden = records.length > 0;
    const ul = $(list);
    ul.innerHTML = "";
    records.forEach((record) => {
      const li = document.createElement("li");
      li.className = "record-item";
      const image = record.photo ? URL.createObjectURL(record.photo) : "";
      if (image) recordImageUrls.push(image);
      const title = esc(record.name);
      const details = type === "medicine"
        ? recordDetails(record, [["dose", "doseLabel"], ["frequency", "frequencyLabel"],
          ["schedule", "scheduleLabel"], ["start", "startLabel"], ["end", "endLabel"],
          ["prescriber", "prescriberLabel"], ["notes", "notesLabel"]])
        : recordDetails(record, [["date", "date"], ["place", "place"], ["result", "result"]]);
      const imageHtml = image ? `<a href="${image}" target="_blank" rel="noopener"><img src="${image}" alt="${esc(medicalText(type === "medicine" ? "medPhoto" : "testPhoto"))}" loading="lazy"></a>` : "";
      li.innerHTML = `<button type="button" class="delete-record" data-delete-store="${storeName}" data-record-id="${esc(record.id)}" aria-label="${esc(medicalText("delete"))}">×</button>
        <h3>${title}</h3>${details}${imageHtml}`;
      ul.appendChild(li);
    });
  }

  async function renderMedicalRecords() {
    recordImageUrls.forEach((url) => URL.revokeObjectURL(url));
    recordImageUrls = [];
    try {
      const [medicines, tests] = await Promise.all([
        getMedicalRecords("medicines"), getMedicalRecords("tests"),
      ]);
      renderRecordList("#medList", "#medEmpty", medicines, "medicine");
      renderRecordList("#testList", "#testEmpty", tests, "test");
    } catch (error) {
      $("#medicalStatus").textContent = error.message.includes("IndexedDB")
        ? medicalText("storageError") : medicalText("saveError");
      $("#medicalStatus").classList.add("err");
    }
  }

  document.querySelectorAll("[data-med-lang]").forEach((button) => {
    button.addEventListener("click", () => {
      medicalLanguage = button.dataset.medLang;
      localStorage.setItem("wa3y_med_lang", medicalLanguage);
      applyMedicalLanguage();
    });
  });

  $("#journalTab").addEventListener("click", () => {
    $("#journalView").hidden = false;
    $("#medicalView").hidden = true;
    $("#journalTab").classList.add("on");
    $("#medicalTab").classList.remove("on");
  });
  $("#medicalTab").addEventListener("click", () => {
    $("#journalView").hidden = true;
    $("#medicalView").hidden = false;
    $("#journalTab").classList.remove("on");
    $("#medicalTab").classList.add("on");
    applyMedicalLanguage();
    if (!patientProfileLoaded) loadPatientProfile();
  });

  const themeToggle = $("#themeToggle");
  function updateThemeButton() {
    const dark = document.documentElement.dataset.theme === "dark";
    themeToggle.textContent = dark ? "☀" : "☾";
    themeToggle.setAttribute("aria-pressed", String(dark));
    const label = t(dark ? "darkOff" : "darkOn");
    themeToggle.setAttribute("aria-label", label);
    themeToggle.title = label;
  }
  document.documentElement.dataset.theme = localStorage.getItem("wa3y_theme") === "dark" ? "dark" : "light";
  updateThemeButton();
  themeToggle.addEventListener("click", () => {
    document.documentElement.dataset.theme =
      document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    localStorage.setItem("wa3y_theme", document.documentElement.dataset.theme);
    updateThemeButton();
  });

  $("#medForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = $("#saveMed");
    button.disabled = true;
    $("#medicalStatus").classList.remove("err");
    try {
      const photo = photoFrom($("#medPhoto"));
      await addMedicalRecord("medicines", {
        name: $("#medName").value.trim(), photo, dose: $("#medDose").value.trim(),
        frequency: $("#medFrequency").value.trim(), schedule: $("#medSchedule").value.trim(),
        start: $("#medStart").value, end: $("#medEnd").value,
        prescriber: $("#medPrescriber").value.trim(), notes: $("#medNotes").value.trim(),
      });
      event.target.reset();
      $("#medicalStatus").textContent = medicalText("medSaved");
      await renderMedicalRecords();
    } catch (error) {
      const message = error.message === "invalid photo" ? medicalText("photoError")
        : error.message.includes("IndexedDB") ? medicalText("storageError") : medicalText("saveError");
      $("#medicalStatus").textContent = message;
      $("#medicalStatus").classList.add("err");
    } finally {
      button.disabled = false;
    }
  });

  $("#testForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = $("#saveTest");
    button.disabled = true;
    $("#medicalStatus").classList.remove("err");
    try {
      const photo = photoFrom($("#testPhoto"));
      await addMedicalRecord("tests", {
        name: $("#testName").value.trim(), date: $("#testDate").value,
        place: $("#testPlace").value.trim(), result: $("#testResult").value.trim(), photo,
      });
      event.target.reset();
      $("#testDate").value = todayISO();
      $("#medicalStatus").textContent = medicalText("testSaved");
      await renderMedicalRecords();
    } catch (error) {
      const message = error.message === "invalid photo" ? medicalText("photoError")
        : error.message.includes("IndexedDB") ? medicalText("storageError") : medicalText("saveError");
      $("#medicalStatus").textContent = message;
      $("#medicalStatus").classList.add("err");
    } finally {
      button.disabled = false;
    }
  });

  document.querySelectorAll(".record-list").forEach((list) => {
    list.addEventListener("click", async (event) => {
      const button = event.target.closest("[data-delete-store]");
      if (!button || !window.confirm(medicalText("confirmDelete"))) return;
      try {
        await deleteMedicalRecord(button.dataset.deleteStore, button.dataset.recordId);
        $("#medicalStatus").classList.remove("err");
        $("#medicalStatus").textContent = medicalText("delete");
        await renderMedicalRecords();
      } catch (error) {
        $("#medicalStatus").textContent = error.message.includes("IndexedDB")
          ? medicalText("storageError") : medicalText("saveError");
        $("#medicalStatus").classList.add("err");
      }
    });
  });

  $("#testDate").value = todayISO();
  applyMedicalLanguage();

  async function refreshSharing() {
    if (!currentUser) return;
    $("#sharingSection").hidden = false;
    try {
      const [docsOut, auditOut] = await Promise.all([api("/api/patient/doctors"), api("/api/audit?limit=15")]);
      const dList = $("#doctorList");
      dList.innerHTML = (docsOut.doctors || []).length
        ? docsOut.doctors.map((d) => `<li class="record-item">
            <button type="button" class="delete-record" data-revoke-doc="${esc(d.doctor_id)}" aria-label="Revoke">×</button>
            <h3>${esc(d.display_name || d.email)}</h3>
            <p>${esc(d.email)} · ${esc(d.linked_at.slice(0, 10))}</p></li>`).join("")
        : `<li class="muted small">لا يوجد طبيب مرتبط حالياً.</li>`;
      const aList = $("#auditList");
      aList.innerHTML = (auditOut.logs || []).length
        ? auditOut.logs.map((l) => `<li class="record-item">
            <p><b>${esc(l.action)}</b> · ${esc(l.actor_name || l.actor_user_id)} (${esc(l.actor_role)}) · ${esc(l.at)}</p></li>`).join("")
        : `<li class="muted small">—</li>`;
    } catch { /* ignore */ }
  }

  $("#genShareCodeBtn")?.addEventListener("click", async () => {
    try {
      const out = await api("/api/patient/share-code", { method: "POST" });
      $("#shareCodeDisplay").textContent = out.code;
    } catch (e) {
      $("#medicalStatus").textContent = e.message;
      $("#medicalStatus").classList.add("err");
    }
  });

  $("#doctorList")?.addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-revoke-doc]");
    if (!btn) return;
    try {
      await api(`/api/patient/doctors/${encodeURIComponent(btn.dataset.revokeDoc)}`, { method: "DELETE" });
      await refreshSharing();
    } catch (e) {
      $("#medicalStatus").textContent = e.message;
      $("#medicalStatus").classList.add("err");
    }
  });

  $("#logoutBtn")?.addEventListener("click", async () => {
    await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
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
        if (currentUser.role === "doctor") {
          location.href = "/clinician";
          return;
        }
        $("#logoutBtn").hidden = false;
        refreshSharing();
      } else if (requireAuth) {
        location.href = "/login?next=/patient";
        return;
      }
    } catch { /* offline fallback */ }
    refresh();
  })();
})();
