/* The home banner's pictures take turns, each with its own line under the
   headline. A picture is only downloaded shortly before it is shown. Anyone can
   pause them, and they start paused for people who ask their device for less
   movement. */
"use strict";

(async () => {
  const SECONDS = 6;
  const hero = document.querySelector(".hero");
  // Photos uploaded in the admin page take the place of the built-in ones.
  const site = await siteDetails;
  const own = site.photos || [];
  if (own.length) {
    hero.classList.add("own-photos"); // how light they are is not known
    hero.querySelector(".hero-pictures").replaceChildren(...own.map((url, index) =>
      el("picture", { class: index ? "own" : "own on" },
        el("img", { [index ? "data-src" : "src"]: url, alt: "" }))));
  }
  const pictures = [...hero.querySelectorAll(".hero-pictures picture")];
  const controls = hero.querySelector(".hero-controls");
  const lead = hero.querySelector(".hero-lead");
  // Words set in the admin page stay put; so does the first line for own photos.
  const lines = site.lead ? [] : pictures.map((picture) => picture.dataset.lead || lead.textContent);

  if (pictures.length < 2) return; // nothing to take turns with

  let current = 0;
  let wanted = 0; // the latest asked for, so a slow download cannot overtake it
  let timer;
  let paused = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const button = (className, label, onClick) => {
    const node = document.createElement("button");
    node.type = "button";
    node.className = className;
    node.setAttribute("aria-label", label);
    node.addEventListener("click", onClick);
    return node;
  };

  const pause = button("hero-pause", "", () => {
    paused = !paused;
    drawPause();
    wait();
  });
  const dots = pictures.map((_, index) =>
    button("hero-dot", `Show picture ${index + 1} of ${pictures.length}`, () => show(index)));

  function drawPause() {
    pause.classList.toggle("paused", paused);
    pause.setAttribute("aria-label", paused ? "Play the pictures" : "Pause the pictures");
  }

  // Resolves to false if the picture could not be downloaded.
  async function download(picture) {
    for (const source of picture.querySelectorAll("source[data-srcset]")) {
      source.srcset = source.dataset.srcset;
      source.removeAttribute("data-srcset");
    }
    const image = picture.querySelector("img");
    if (image.dataset.src) {
      image.src = image.dataset.src;
      image.removeAttribute("data-src");
    }
    try {
      await image.decode();
    } catch {
      return image.complete && image.naturalWidth > 0;
    }
    return true;
  }

  async function show(index) {
    wanted = index;
    clearTimeout(timer);
    const ready = await download(pictures[index]);
    if (wanted !== index) return;
    if (ready) {
      pictures[current].classList.remove("on");
      dots[current].removeAttribute("aria-current");
      current = index;
      pictures[current].classList.add("on");
      dots[current].setAttribute("aria-current", "true");
      showLine(lines[current]);
    }
    wait();
  }

  // Fade the old line out and the new one in. Not announced: it changes by itself.
  function showLine(text) {
    if (!text || lead.textContent === text) return;
    lead.classList.add("swap");
    setTimeout(() => {
      lead.textContent = text;
      lead.classList.remove("swap");
    }, window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 300);
  }

  function wait() {
    clearTimeout(timer);
    if (paused) return;
    timer = setTimeout(() => {
      // Nothing changes while nobody can see it: another tab, or another page here.
      if (document.hidden || !hero.offsetParent) wait();
      else show((wanted + 1) % pictures.length);
    }, SECONDS * 1000);
  }

  controls.replaceChildren(pause, ...dots);
  controls.hidden = false;
  dots[0].setAttribute("aria-current", "true");
  drawPause();
  wait();
})();
