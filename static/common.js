/* Helpers shared by the customer and admin pages.
   Text from the server is only ever set as text, never as HTML. */
"use strict";

const $ = (id) => document.getElementById(id);

function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    node.setAttribute(name, value);
  }
  node.append(...children);
  return node;
}

const rupees = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 0,
});

function niceDate(iso) {
  return new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

// Today in India, the same rule the server uses.
function today() {
  return new Date(Date.now() + 5.5 * 3600 * 1000).toISOString().slice(0, 10);
}

async function api(path, options) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("Could not reach the server. Check your connection and try again.");
  }
  const body = await response.json().catch(() => null);
  if (!response.ok || !body) {
    const error = new Error(body?.error || "Something went wrong on our side. Please try again.");
    error.status = response.status;
    throw error;
  }
  return body;
}

/* A photo made small enough to send: a JPEG whose longer side is at most longest
   pixels and whose size is at most maxBytes. Drawn on a canvas, which also drops
   what the camera stored in the file, such as where it was taken. */
async function shrinkPicture(file, { longest = 1400, smallest = 800, maxBytes = 320 * 1024 } = {}) {
  const picture = await createImageBitmap(file).catch(() => {
    throw new Error("That file is not a picture this browser can read.");
  });
  const side = Math.max(picture.width, picture.height);
  if (side < smallest) {
    throw new Error(`Use a picture at least ${smallest} pixels across, so it is not blurry.`);
  }
  const scale = Math.min(1, longest / side);
  const canvas = el("canvas", { width: String(Math.round(picture.width * scale)),
    height: String(Math.round(picture.height * scale)) });
  canvas.getContext("2d").drawImage(picture, 0, 0, canvas.width, canvas.height);
  for (const quality of [0.85, 0.77, 0.7, 0.6, 0.5]) {
    const data = canvas.toDataURL("image/jpeg", quality).split(",")[1];
    if (data.length * 0.75 <= maxBytes) return { data, canvas };
  }
  throw new Error("That picture is too detailed to make small enough. Try another.");
}

// A small copy of a canvas, to show what was chosen.
function thumbnail(canvas, width = 160) {
  const small = el("canvas", { width: String(width),
    height: String(Math.round((canvas.height * width) / canvas.width)), "aria-hidden": "true" });
  small.getContext("2d").drawImage(canvas, 0, 0, small.width, small.height);
  return small;
}

function showError(id, text) {
  const node = $(id);
  node.textContent = text;
  node.hidden = !text;
  const input = document.querySelector(`[aria-describedby="${id}"]`);
  if (input) input.setAttribute("aria-invalid", String(Boolean(text)));
}

/* ---------- installing on a phone ---------- */

// Only works over HTTPS, or on localhost while developing.
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}

// Chrome says when the app can be installed: offer our own button for it.
let installPrompt = null;

window.addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  installPrompt = event;
  $("install").hidden = false;
});
window.addEventListener("appinstalled", () => { $("install").hidden = true; });

$("install").addEventListener("click", async () => {
  $("install").hidden = true;
  const prompt = installPrompt;
  installPrompt = null; // Chrome allows each offer to be used once
  await prompt?.prompt();
});
