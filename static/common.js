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
