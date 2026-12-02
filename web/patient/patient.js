/* Patient — Derja. Logs a day, quick-adds an event, plays nothing back. */
(() => {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  const UID = (() => {
    let u = localStorage.getItem("wa3y_uid");
    if (!u) { u = "demo"; localStorage.setItem("wa3y_uid", u); }
    return u;
  })();

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      ...opts,
      headers: { "Content-Type": "application/json", "X-User-Id": UID, ...(opts.headers || {}) },
    });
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

  const KIND = { insuline: "إنسولين", glycemie: "سكّر الدم", repas: "ماكلة", activite: "حركة",
                 mesure: "قياس", symptome: "عرض", autre: "أخرى" };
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
    document.title = `${b.name || "وعي"} · اليوم`;
  }).catch(() => {});

  $("#dateLine").textContent = new Date().toLocaleDateString("ar-TN", {
    weekday: "long", day: "numeric", month: "long",
  });

  /* ---------------------------------------------------------------- timeline */
  function renderTimeline(entry) {
    const ul = $("#timeline");
    const empty = $("#emptyDay");
    ul.innerHTML = "";
    const events = (entry && entry.events) || [];
    const note = entry && (entry.raw_text || entry.notes) ? (entry.raw_text || entry.notes) : "";
    if (!events.length && !note) { empty.hidden = false; return; }
    empty.hidden = true;
    events.forEach((ev) => {
      const li = document.createElement("li");
      const sev = ev.severity ? `<span class="sev">${esc(ev.severity)}/10</span>` : "";
      const detail = ev.value_g_l
        ? `${Number(ev.value_g_l).toFixed(2).replace(".", ",")} g/L`
        : esc(detailAr(ev.detail));
      li.innerHTML = `<time>${esc(ev.time || "--:--")}</time>
        <span><span class="k">${esc(KIND[ev.type] || "أخرى")}</span>
        <span class="d"> · ${detail}</span>${sev}</span>`;
      ul.appendChild(li);
    });
    if (!events.length && note) {
      const li = document.createElement("li");
      li.innerHTML = `<time>--:--</time><span><span class="k">ملاحظة</span>
        <span class="d"> · ${esc(note)}</span></span>`;
      ul.appendChild(li);
    }
  }

  async function refresh() {
    try {
      const out = await api("/api/entries");
      const entries = out.entries || [];
      const today = todayISO();
      const entry = entries.find((e) => e.date === today) || entries[entries.length - 1] || null;
      renderTimeline(entry);
      if (!entries.length) {
        $("#status").textContent = "ما فماش معطيات. اكتب ولا احكي، و بعدها سجّل.";
      }
    } catch (e) {
      $("#status").textContent = `مشكل: ${e.message}`;
      $("#status").classList.add("err");
    }
  }

  /* ---------------------------------------------------------------- mic */
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null, recording = false;

  if (!SR) {
    $("#micHint").textContent = "الميكرو ما يخدمش في هذا المتصفح. اكتب تحت، عادي.";
  }

  $("#micBtn").addEventListener("click", () => {
    if (!SR) { $("#note").focus(); return; }
    if (recording) { rec && rec.stop(); return; }
    rec = new SR();
    rec.lang = "ar-TN";
    rec.interimResults = true;
    rec.continuous = false;
    const base = $("#note").value;
    rec.onstart = () => { recording = true; $("#micBtn").classList.add("rec"); $("#micHint").textContent = "راني نسمع…"; };
    rec.onresult = (ev) => {
      let text = "";
      for (let i = ev.resultIndex; i < ev.results.length; i++) text += ev.results[i][0].transcript;
      $("#note").value = (base ? base + " " : "") + text;
    };
    rec.onerror = () => { $("#micHint").textContent = "ما سمعتش مزيان. عاود ولا اكتب."; };
    rec.onend = () => {
      recording = false;
      $("#micBtn").classList.remove("rec");
      $("#micHint").textContent = "ولا اكتب تحت، كيما تحب";
    };
    try { rec.start(); } catch { $("#micHint").textContent = "عاود اضغط على الميكرو."; }
  });

  /* ---------------------------------------------------------------- save day */
  async function saveDay() {
    const text = $("#note").value.trim();
    if (!text) { $("#status").textContent = "اكتب شي حاجة قبل ما تسجّل."; return; }
    const btn = $("#sendBtn");
    btn.disabled = true;
    $("#status").textContent = "راني نسجّل…";
    $("#status").classList.remove("err");
    try {
      const out = await api("/api/entries", {
        method: "POST",
        body: JSON.stringify({ text, date: todayISO() }),
      });
      $("#note").value = "";
      if (out.red_flags && out.red_flags.length) {
        $("#status").textContent = "⚠️ ذكرت حاجة لازم الطبيب يشوفها. كان تحس بخطر، اتصل بالإسعاف.";
        $("#status").classList.add("err");
      } else {
        $("#status").textContent = "تسجّل ✓";
      }
      await refresh();
    } catch (e) {
      $("#status").textContent = `ما نجحش: ${e.message}`;
      $("#status").classList.add("err");
    } finally {
      btn.disabled = false;
    }
  }
  $("#sendBtn").addEventListener("click", saveDay);

  /* ---------------------------------------------------------------- quick add sheet */
  const sheet = $("#sheet");
  const body = $("#sheetBody");

  function openSheet(title, html, wire) {
    $("#sheetTitle").textContent = title;
    body.innerHTML = html;
    sheet.hidden = false;
    wire && wire();
  }
  function closeSheet() { sheet.hidden = true; body.innerHTML = ""; }

  document.addEventListener("click", (e) => {
    if (e.target.closest("[data-close]") || e.target === sheet) closeSheet();
  });

  async function postEvent(payload) {
    await api("/api/events", { method: "POST", body: JSON.stringify({ date: todayISO(), ...payload }) });
    closeSheet();
    $("#status").textContent = "تزادت ✓";
    await refresh();
  }

  const ICONS = { 1: "🙂", 2: "😐", 3: "😣", 4: "😖", 5: "😫" };

  /* ---------------------------------------------------------------- body map (18 zones) */
  const BODY = [
    { id: "head", ar: "راس", tag: "ellipse", cx: 100, cy: 34, rx: 21, ry: 25 },
    { id: "neck", ar: "رقبة", tag: "rect", x: 90, y: 57, w: 20, h: 13, rx: 4 },
    { id: "chest_l", ar: "صدر يسار", tag: "rect", x: 102, y: 73, w: 31, h: 52, rx: 6 },
    { id: "chest_r", ar: "صدر يمين", tag: "rect", x: 67, y: 73, w: 31, h: 52, rx: 6 },
    { id: "abdomen", ar: "كرش", tag: "rect", x: 69, y: 127, w: 62, h: 46, rx: 8 },
    { id: "pelvis", ar: "حوض", tag: "rect", x: 73, y: 175, w: 54, h: 28, rx: 8 },
    { id: "arm_l", ar: "ذراع يسار", tag: "rect", x: 137, y: 74, w: 20, h: 58, rx: 9 },
    { id: "arm_r", ar: "ذراع يمين", tag: "rect", x: 43, y: 74, w: 20, h: 58, rx: 9 },
    { id: "forearm_l", ar: "ساعد يسار", tag: "rect", x: 141, y: 134, w: 17, h: 54, rx: 8 },
    { id: "forearm_r", ar: "ساعد يمين", tag: "rect", x: 42, y: 134, w: 17, h: 54, rx: 8 },
    { id: "hand_l", ar: "يد يسار", tag: "ellipse", cx: 149, cy: 200, rx: 10, ry: 14 },
    { id: "hand_r", ar: "يد يمين", tag: "ellipse", cx: 51, cy: 200, rx: 10, ry: 14 },
    { id: "thigh_l", ar: "فخذ يسار", tag: "rect", x: 103, y: 205, w: 23, h: 62, rx: 9 },
    { id: "thigh_r", ar: "فخذ يمين", tag: "rect", x: 74, y: 205, w: 23, h: 62, rx: 9 },
    { id: "shin_l", ar: "ساق يسار", tag: "rect", x: 105, y: 269, w: 20, h: 66, rx: 8 },
    { id: "shin_r", ar: "ساق يمين", tag: "rect", x: 75, y: 269, w: 20, h: 66, rx: 8 },
    { id: "foot_l", ar: "رجل يسار", tag: "ellipse", cx: 115, cy: 345, rx: 13, ry: 9 },
    { id: "foot_r", ar: "رجل يمين", tag: "ellipse", cx: 85, cy: 345, rx: 13, ry: 9 },
  ];

  function bodyMapSVG() {
    const shapes = BODY.map((r) => {
      const { id, ar, tag, ...geo } = r;
      const attrs = Object.entries(geo).map(([k, v]) => `${k}="${v}"`).join(" ");
      return `<${tag} ${attrs} data-region="${id}" role="button" aria-label="${ar}" tabindex="0"></${tag}>`;
    }).join("");
    return `<svg class="body" viewBox="0 0 200 380" role="group" aria-label="خريطة الجسم">${shapes}</svg>`;
  }

  function wireBodyMap(picked) {
    const svg = body.querySelector(".body");
    if (!svg) return;
    const paint = () => {
      $("#picked").textContent = [...picked]
        .map((id) => (BODY.find((b) => b.id === id) || {}).ar)
        .filter(Boolean)
        .join(" · ");
    };
    const toggle = (el) => {
      const id = el.dataset.region;
      if (picked.has(id)) { picked.delete(id); el.classList.remove("on"); }
      else { picked.add(id); el.classList.add("on"); }
      paint();
    };
    svg.addEventListener("click", (ev) => {
      const el = ev.target.closest("[data-region]");
      if (el) toggle(el);
    });
    svg.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter" && ev.key !== " ") return;
      const el = ev.target.closest("[data-region]");
      if (el) { ev.preventDefault(); toggle(el); }
    });
  }

  $("#grid").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-type]");
    if (!b) return;
    const type = b.dataset.type;

    if (type === "symptome") {
      openSheet("وجيعة / عرض", `
        <span class="label">شحال قوية؟</span>
        <div class="faces" id="faces">
          ${[1, 2, 3, 4, 5].map((n) => `<button data-sev="${n * 2}" aria-label="${n}">${ICONS[n]}</button>`).join("")}
        </div>
        <span class="label">شنية؟ (اختياري)</span>
        <input type="text" id="detail" placeholder="مثال: راسي، دوخة…">
        <details class="where">
          <summary>وين بالضبط؟ (اختياري)</summary>
          ${bodyMapSVG()}
          <p class="picked" id="picked"></p>
        </details>
        <div class="row"><button class="primary" id="ok">زيد</button><button class="ghost" data-close>غلق</button></div>`,
        () => {
          let sev = 6;
          const picked = new Set();
          wireBodyMap(picked);
          $("#faces").addEventListener("click", (ev) => {
            const f = ev.target.closest("[data-sev]");
            if (!f) return;
            sev = Number(f.dataset.sev);
            [...$("#faces").children].forEach((c) => c.classList.toggle("on", c === f));
          });
          $("#faces").children[2].classList.add("on");
          $("#ok").addEventListener("click", () => {
            const detail = $("#detail").value.trim() || "عرض";
            postEvent({ time: nowHM(), type: "symptome", detail, severity: sev,
                        regions: [...picked] });
          });
        });
      return;
    }

    if (type === "glycemie") {
      openSheet("سكّر الدم", `
        <span class="label">القراية (g/L)</span>
        <input type="number" id="val" step="0.01" min="0.2" max="6" placeholder="1,20">
        <div class="row"><button class="primary" id="ok">زيد</button><button class="ghost" data-close>غلق</button></div>`,
        () => {
          $("#ok").addEventListener("click", () => {
            const v = parseFloat($("#val").value.replace(",", "."));
            if (!v || v <= 0) { $("#val").focus(); return; }
            postEvent({ time: nowHM(), type: "glycemie", detail: "glycémie", value_g_l: v });
          });
        });
      return;
    }

    if (type === "insuline") {
      const sites = [["abdomen_l", "كرش يسار"], ["abdomen_r", "كرش يمين"], ["thigh_l", "فخذ يسار"],
                     ["thigh_r", "فخذ يمين"], ["upper_arm_l", "ذراع يسار"], ["upper_arm_r", "ذراع يمين"]];
      openSheet("إنسولين", `
        <span class="label">وين غرزت؟</span>
        <div class="grid" style="grid-template-columns:repeat(2,1fr);margin:0">
          ${sites.map(([id, label]) => `<button data-site="${id}">${label}</button>`).join("")}
        </div>
        <div class="row"><button class="ghost" data-close>غلق</button></div>`,
        () => {
          body.querySelectorAll("[data-site]").forEach((btn) => btn.addEventListener("click", () => {
            // The site is stored as an id; each side renders it in its own language.
            postEvent({ time: nowHM(), type: "insuline", detail: btn.dataset.site, site: btn.dataset.site });
          }));
        });
      return;
    }

    if (type === "repas") {
      openSheet("ماكلة", `
        <span class="label">شنية كليت؟</span>
        <input type="text" id="meal" placeholder="مثال: كسكسي، سلاطة">
        <span class="label">وقتاش؟</span>
        <div class="faces" id="mealType">
          <button data-t="petit_dejeuner">فطور</button><button data-t="dejeuner">غدا</button>
          <button data-t="diner">عشا</button><button data-t="collation">سناك</button>
        </div>
        <div class="row"><button class="primary" id="ok">زيد</button><button class="ghost" data-close>غلق</button></div>`,
        () => {
          let t = "dejeuner";
          $("#mealType").addEventListener("click", (ev) => {
            const b2 = ev.target.closest("[data-t]");
            if (!b2) return;
            t = b2.dataset.t;
            [...$("#mealType").children].forEach((c) => c.classList.toggle("on", c === b2));
          });
          $("#mealType").children[1].classList.add("on");
          $("#ok").addEventListener("click", () => {
            const d = $("#meal").value.trim();
            if (!d) { $("#meal").focus(); return; }
            postEvent({ time: nowHM(), type: "repas", detail: d });
          });
        });
      return;
    }

    openSheet(b.dataset.label || "أخرى", `
      <span class="label">شنية صار؟</span>
      <input type="text" id="free" placeholder="اكتب بالدارجة…">
      <div class="row"><button class="primary" id="ok">زيد</button><button class="ghost" data-close>غلق</button></div>`,
      () => {
        $("#ok").addEventListener("click", () => {
          const d = $("#free").value.trim();
          if (!d) { $("#free").focus(); return; }
          postEvent({ time: nowHM(), type: "autre", detail: d });
        });
      });
  });

  refresh();
})();
