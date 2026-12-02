/* Shared browser identity and API helpers.
 *
 * The old demo used the literal id "demo" in both clients, so every visitor shared one
 * record.  We now create a random per-browser demo id.  This is still a demo identity,
 * not authentication: the server must not hold real records until real accounts exist.
 */
const UID_KEY = "wa3y_uid";

export function getUID() {
  let uid = localStorage.getItem(UID_KEY);
  if (!uid || uid === "demo") {
    uid = `demo_${randomId()}`;
    localStorage.setItem(UID_KEY, uid);
  }
  return uid;
}

export function setUID(uid) {
  if (uid) localStorage.setItem(UID_KEY, uid);
}

function randomId() {
  if (crypto?.randomUUID) return crypto.randomUUID().replace(/-/g, "").slice(0, 24);
  return Math.random().toString(36).slice(2) + Date.now().toString(36);
}

export async function api(path, opts = {}) {
  const headers = { "X-User-Id": getUID(), ...(opts.headers || {}) };
  if (opts.body && !(opts.body instanceof FormData)) headers["Content-Type"] = "application/json";
  const res = await fetch(path, { ...opts, headers });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch { /* keep status text */ }
    const err = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    err.status = res.status;
    throw err;
  }
  return res.json();
}

export function mediaURL(id) {
  return `/api/media/${encodeURIComponent(id)}`;
}

export function uploadDocument(formData, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/documents");
    xhr.setRequestHeader("X-User-Id", getUID());
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable && onProgress) onProgress(Math.round((ev.loaded / ev.total) * 100));
    };
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText || "{}"); } catch { /* ignore */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(new Error(data.detail || xhr.statusText || "upload failed"));
    };
    xhr.onerror = () => reject(new Error("network error"));
    xhr.send(formData);
  });
}

export async function compressImage(file, maxSide = 1600, quality = 0.85) {
  if (!file || !file.type.startsWith("image/")) return file;
  const bitmap = await createImageBitmap(file).catch(() => null);
  if (!bitmap) return file;
  const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", quality));
  if (!blob) return file;
  return new File([blob], file.name.replace(/\.[^.]+$/, "") + ".jpg", { type: "image/jpeg" });
}
