/* Media viewers and speech synthesis.  Media bytes never go to a model. */
import { mediaURL } from "./api.js";
import { currentLang, t } from "./i18n.js";
import { el, openDialog } from "./ui.js";

export function isPDF(mime) { return String(mime || "").includes("pdf"); }

export function mediaChip(id, { kind = "image", mime = "", label = "" } = {}) {
  const pdf = isPDF(mime) || kind === "document";
  return el("button", {
    type: "button",
    class: `media-chip ${pdf ? "media-pdf" : ""}`,
    "aria-label": `${label || (pdf ? t("file_pdf") : t("file_image"))} — ${t("document_view")}`,
    onclick: () => openMedia(id, { kind, mime, label }),
  }, [
    el("span", { class: "media-icon", text: pdf ? "PDF" : "◉" }),
    el("span", { class: "media-label", text: label || (pdf ? t("file_pdf") : t("file_image")) }),
  ]);
}

export function openMedia(id, { kind = "image", mime = "", label = "" } = {}) {
  const body = el("div", { class: "media-view" });
  if (kind === "audio" || String(mime).startsWith("audio/")) {
    const audio = el("audio", { controls: true, src: mediaURL(id), preload: "metadata" });
    body.append(audio);
    setTimeout(() => audio.play().catch(() => {}), 120);
  } else if (isPDF(mime) || kind === "document") {
    body.append(el("iframe", { src: mediaURL(id), title: label || t("file_pdf"), class: "pdf-frame" }));
    body.append(el("a", { href: mediaURL(id), target: "_blank", rel: "noopener", class: "btn ghost", text: t("document_view") }));
  } else {
    const img = el("img", { src: mediaURL(id), alt: label || t("file_image"), class: "media-image" });
    img.addEventListener("error", () => {
      body.innerHTML = "";
      body.append(el("p", { class: "muted", text: t("translation_unavailable") }));
    });
    body.append(img);
  }
  openDialog({ title: label || t("document_view"), body, className: "media-dialog" });
}

let currentUtterance = null;
export function speak(text) {
  if (!("speechSynthesis" in window) || !text) return false;
  speechSynthesis.cancel();
  currentUtterance = new SpeechSynthesisUtterance(text);
  currentUtterance.lang = currentLang() === "ar-TN" ? "ar-TN" : currentLang() === "fr" ? "fr-FR" : "en-GB";
  const voices = speechSynthesis.getVoices();
  const match = voices.find((v) => v.lang.toLowerCase().startsWith(currentUtterance.lang.toLowerCase().slice(0, 2)));
  if (match) currentUtterance.voice = match;
  currentUtterance.rate = 0.96;
  speechSynthesis.speak(currentUtterance);
  return true;
}

export function ttsAvailable() {
  return "speechSynthesis" in window;
}
