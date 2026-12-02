/* Clinician review — renders structured blocks only. No free-form AI prose. */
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
      let detail = res.statusText;
      try { detail = (await res.json()).detail || detail; } catch { /* ignore */ }
      throw new Error(detail);
    }
    return res.json();
  }

  /* ---------------------------------------------------------------- brand */
  api("/api/brand").then((b) => {
    $("#brandName").textContent = b.name || "Wa3y";
    if (b.logo) { const img = $("#logo"); img.src = b.logo; img.hidden = false; }
    document.title = `Revue clinicien · ${b.name || ""}`.trim();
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
  function renderCard(card) {
    const el = $("#card");
    if (!card || card.empty) {
      el.innerHTML = `<h2>Récapitulatif</h2>
        <p class="muted">Aucune donnée. Chargez la démonstration synthétique pour commencer.</p>
        <button class="mbtn" id="seedBtn">Charger le patient de démonstration</button>`;
      $("#seedBtn")?.addEventListener("click", async () => {
        await api("/api/seed/demo", { method: "POST" });
        location.reload();
      });
      return;
    }
    const p = card.period;
    const rows = [];
    rows.push(`<div class="krow"><span class="k">Période</span><span class="v">${esc(p.start)} → ${esc(p.end)}
      <span class="tag">T1</span></span></div>`);
    rows.push(`<div class="krow"><span class="k">Couverture</span><span class="v">${esc(p.days_logged)} jours
      · ${esc(String(p.coverage_pct).replace(".", ","))} % · trou maximal ${esc(p.longest_gap_days)} j</span></div>`);
    if (card.treatments.length) {
      rows.push(`<div class="krow"><span class="k">Traitements</span><span class="v">${
        card.treatments.map((t) => `<b>${esc(t.name)}</b> ${esc(t.dose_text)} · ${esc(t.frequency_text)}
          · depuis ${esc(t.since)} · déclaré ${t.declared_taken_days}/${t.days_logged} j`).join("<br>")
      }</span></div>`);
    }
    if (card.reported.length) {
      rows.push(`<div class="krow"><span class="k">Rapporté</span><span class="v">${
        card.reported.map((r) => `${esc(r.label)} ${r.days} j (moy ${esc(String(Math.round(r.mean * 10) / 10).replace(".", ","))} / max ${r.max})`).join(" · ")
      }</span></div>`);
    }
    rows.push(`<div class="krow"><span class="k">Non rapporté</span><span class="v">${
      card.not_reported.length ? card.not_reported.map(esc).join(" · ") : "—"}</span></div>`);
    if (card.recent_change) {
      const rc = card.recent_change, ci = rc.ci95_difference;
      rows.push(`<div class="krow"><span class="k">Évolution</span><span class="v">14 j :
        ${esc(String(rc.difference > 0 ? "+" : "") + String(rc.difference).replace(".", ","))} pts
        [IC ${esc(String(ci[0]).replace(".", ","))} – ${esc(String(ci[1]).replace(".", ","))}]
        <span class="tag">T2</span></span></div>`);
    }
    el.innerHTML = `<h2>Récapitulatif de la situation</h2>${rows.join("")}`;

    $("#patientName").textContent = card.patient || "—";
    $("#periodLabel").textContent = `${p.days_logged} j`;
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
        `<button class="mbtn tok img" data-image="${id}" aria-label="Voir la photo">📷</button>`);
  }

  function blockHTML(b) {
    switch (b.type) {
      case "summary":
        return `<div class="blk">${b.title ? `<div class="blk-t">${esc(b.title)}</div>` : ""}
          <p>${renderText(b.text, b.durations)}</p></div>`;

      case "chain":
        return `<div class="blk"><div class="blk-t"><span class="n">2</span>Chaîne du contexte · ${esc(b.date)}</div>
          <ul class="chain">${b.items.map((i) => `<li><time>${esc(i.time || "--:--")}</time>
            <span><span class="kind">${esc(i.kind)}</span><span class="sep"> · </span>${esc(i.text)}${
              (i.regions || []).map((r) => `<span class="reg">${esc(r)}</span>`).join("")
            }</span></li>`).join("")}</ul></div>`;

      case "quote":
        return `<div class="blk"><div class="blk-t"><span class="n">3</span>Ses mots</div>
          <blockquote class="quote"><span class="txt">${renderText(b.text, b.durations)}</span>
          <span class="meta">${esc(b.date)}${b.audio ? " · note vocale" : ""}</span></blockquote></div>`;

      case "media": {
        const tokens = b.tokens || [
          ...(b.audio || []).map((id) => `{{A:${id}}}`),
          ...(b.images || []).map((id) => `{{I:${id}}}`),
        ].join(" ");
        return `<div class="blk"><div class="blk-t"><span class="n">4</span>Médias</div>
          <div class="media-row">${renderText(tokens, b.durations)}</div></div>`;
      }

      case "stats":
        return `<div class="blk"><div class="blk-t"><span class="n">5</span>Statistiques</div><div class="stats">
          ${b.items.map((i) => `<div class="stat"><span class="slot">${esc(i.slot || "T1")}</span>
            <span class="lbl">${esc(i.label)}</span><span class="val">${esc(i.value)}</span></div>`).join("")}
          </div></div>`;

      case "limits":
        return `<div class="blk"><div class="blk-t"><span class="n">6</span>Limites · sources</div>
          <p class="limits">${esc(b.text)}<br>Sources : <span class="src">${esc((b.sources || []).join(" · ") || "—")}</span></p></div>`;

      case "refusal":
        return `<div class="blk refusal"><div class="blk-t"><span class="n">!</span>Hors périmètre</div>
          <p>${esc(b.text)}</p>
          ${b.observed?.length ? `<ul>${b.observed.map((o) => `<li>${esc(o)}</li>`).join("")}</ul>` : ""}</div>`;

      default:
        return ""; // unknown block types are dropped, never rendered raw
    }
  }

  function aiCardHTML(msg) {
    const blocks = (msg.blocks || []).map(blockHTML).join("");
    return `<div class="ai" data-id="${esc(msg.id || "")}">
      <div class="ai-head"><span class="dotlive"></span>Réponse structurée · ${esc(msg.mode || "déterministe")}</div>
      ${blocks}
      <div class="ai-foot">
        <span>${(msg.sources || []).length} source(s)</span>
        <button data-deid>Données envoyées au modèle</button>
      </div>
    </div>`;
  }

  function doctorBubble(text) {
    const d = document.createElement("div");
    d.className = "bubble me";
    d.textContent = text;
    return d;
  }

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
    if (playingBtn) { playingBtn.classList.remove("playing"); playingBtn.textContent = playingBtn.dataset.label || "▶ Audio"; }
    playingBtn = null;
  }

  document.addEventListener("click", async (ev) => {
    const audioBtn = ev.target.closest("[data-audio]");
    if (audioBtn) {
      const id = audioBtn.dataset.audio;
      if (playingBtn === audioBtn) { stopAudio(); return; }
      stopAudio();
      audioBtn.dataset.label = audioBtn.textContent;
      player.src = `/api/media/${encodeURIComponent(id)}`;
      try {
        await player.play();
        playingBtn = audioBtn;
        audioBtn.classList.add("playing");
        audioBtn.textContent = "⏸ En lecture";
        player.onended = stopAudio;
      } catch {
        audioBtn.classList.add("unavailable");
        audioBtn.textContent = "média indisponible";
      }
      return;
    }

    const imgBtn = ev.target.closest("[data-image]");
    if (imgBtn) {
      const id = imgBtn.dataset.image;
      const body = $("#mediaBody");
      body.innerHTML = `<p class="muted small">Chargement…</p>`;
      $("#mediaModal").hidden = false;
      const img = new Image();
      img.alt = "Pièce jointe";
      img.onload = () => { body.innerHTML = ""; body.appendChild(img); };
      img.onerror = () => {
        body.innerHTML = `<p class="unavailable">média indisponible</p>`;
        imgBtn.classList.add("unavailable");
        imgBtn.textContent = "média indisponible";
      };
      img.src = `/api/media/${encodeURIComponent(id)}`;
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
      $("#deidSent").textContent = `Erreur : ${e.message}`;
    }
  }
  $("#deidBtn").addEventListener("click", openDeid);

  /* ---------------------------------------------------------------- ask */
  let busy = false;
  async function ask(question) {
    if (busy || !question.trim()) return;
    busy = true;
    $("#askInput").disabled = true;
    $("#thread").appendChild(doctorBubble(question.trim()));
    scrollDown();
    const thinking = document.createElement("div");
    thinking.className = "ai";
    thinking.innerHTML = `<div class="ai-head"><span class="dotlive"></span>Réponse structurée</div>
      <div class="blk"><div class="skel"></div><div class="skel short"></div></div>`;
    $("#thread").appendChild(thinking);
    scrollDown();
    try {
      const out = await api("/api/doctor/ask", {
        method: "POST",
        body: JSON.stringify({ question: question.trim() }),
      });
      thinking.remove();
      addAI(out.message);
      $("#askInput").value = "";
    } catch (e) {
      thinking.remove();
      const err = document.createElement("div");
      err.className = "bubble ai";
      err.textContent = `Erreur : ${e.message}. Réessayez.`;
      $("#thread").appendChild(err);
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

  /* ---------------------------------------------------------------- boot */
  (async () => {
    try {
      const [card, thread] = await Promise.all([
        api("/api/doctor/card"),
        api("/api/doctor/thread"),
      ]);
      renderCard(card);
      (thread.thread || []).forEach((m) => {
        if (m.role === "doctor") $("#thread").appendChild(doctorBubble(m.text));
        else addAI(m);
      });
      if (!(thread.thread || []).length) {
        // one deterministic opener, so the screen is never blank
        const out = await api("/api/doctor/ask", {
          method: "POST",
          body: JSON.stringify({ question: "Quels sont les motifs rapportés ?" }),
        });
        addAI(out.message);
      }
      scrollDown();
    } catch (e) {
      $("#card").innerHTML = `<h2>Erreur</h2><p class="muted">${esc(e.message)}</p>`;
    }
  })();
})();
