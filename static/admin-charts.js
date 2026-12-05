/* The two charts on the admin dashboard, drawn as SVG.
   Labels are set as text, never as HTML. */
"use strict";

function svg(tag, attributes = {}, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) {
    node.setAttribute(name, value);
  }
  node.append(...children);
  return node;
}

// ₹950, ₹25K, ₹1.5L, ₹2Cr: short enough for a chart's side.
function shortRupees(value) {
  const [size, unit] = [[1e7, "Cr"], [1e5, "L"], [1e3, "K"]].find(([s]) => value >= s) || [1, ""];
  return `₹${Math.round((value / size) * 10) / 10}${unit}`;
}

// Four equal steps of a round size that reach the largest value.
function axisStep(largest, whole) {
  const rough = Math.max(largest, 1) / 4;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((n) => n * power).find((n) => n >= rough);
  return whole ? Math.max(1, Math.ceil(step)) : step;
}

/* A filled line, one point per period. Hover, touch or the arrow keys
   read one point at a time.
   points: [{ label, value }]; format: value to text; axis: value to short text */
function lineChart(box, { points, format, axis, whole, name }) {
  const width = Math.max(box.clientWidth, 240);
  const height = 210;
  const [left, right, top, bottom] = [46, 12, 12, 26];
  const step = axisStep(Math.max(...points.map((p) => p.value)), whole);
  const ceiling = step * 4;
  const x = (i) => left + (points.length < 2 ? 0.5 : i / (points.length - 1))
    * (width - left - right);
  const y = (value) => top + (1 - value / ceiling) * (height - top - bottom);

  const grid = [0, 1, 2, 3, 4].flatMap((n) => [
    svg("line", { class: "grid", x1: left, x2: width - right, y1: y(n * step), y2: y(n * step) }),
    svg("text", { class: "tick", x: left - 8, y: y(n * step) + 4, "text-anchor": "end" },
      axis(n * step)),
  ]);
  const every = Math.ceil(points.length / Math.max(2, Math.floor((width - left) / 70)));
  // Counted back from the newest, so that today is always labelled.
  const dates = points.map((p, i) => ((points.length - 1 - i) % every ? null : svg("text", {
    class: "tick",
    x: x(i),
    y: height - 6,
    "text-anchor": i === points.length - 1 && points.length > 1 ? "end" : "middle",
  }, p.label))).filter(Boolean);

  const line = points.map((p, i) => `${i ? "L" : "M"}${x(i)} ${y(p.value)}`).join(" ");
  const area = `${line} L${x(points.length - 1)} ${y(0)} L${x(0)} ${y(0)} Z`;
  const cross = svg("line", { class: "cross", y1: top, y2: y(0), visibility: "hidden" });
  const dot = svg("circle", { class: "point", r: 4.5 });
  const chart = svg("svg", {
    class: "chart",
    width,
    height,
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
    tabindex: 0,
    "aria-label": `${name}. Use the left and right arrow keys to read each point.`,
  }, ...grid, ...dates,
  svg("path", { class: "area", d: area }),
  svg("path", { class: "line", d: line }),
  cross, dot);
  const tip = el("div", { class: "tip", role: "status" });
  tip.hidden = true;

  let shown = points.length - 1;
  function show(i, withTip = true) {
    shown = Math.min(points.length - 1, Math.max(0, i));
    const point = points[shown];
    dot.setAttribute("cx", x(shown));
    dot.setAttribute("cy", y(point.value));
    cross.setAttribute("x1", x(shown));
    cross.setAttribute("x2", x(shown));
    cross.setAttribute("visibility", withTip ? "visible" : "hidden");
    tip.hidden = !withTip;
    if (!withTip) return;
    tip.replaceChildren(el("strong", {}, format(point.value)), el("span", {}, point.label));
    // Kept inside the chart at both ends.
    const half = tip.offsetWidth / 2;
    tip.style.left = `${Math.min(width - half, Math.max(half, x(shown)))}px`;
    tip.style.top = `${Math.max(0, y(point.value) - tip.offsetHeight - 10)}px`;
  }

  chart.addEventListener("pointermove", (event) => {
    const at = event.clientX - chart.getBoundingClientRect().left;
    show(Math.round(((at - left) / (width - left - right)) * (points.length - 1)));
  });
  chart.addEventListener("pointerleave", () => show(points.length - 1, false));
  chart.addEventListener("focus", () => show(shown));
  chart.addEventListener("blur", () => show(points.length - 1, false));
  chart.addEventListener("keydown", (event) => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!move) return;
    event.preventDefault();
    show(shown + move);
  });

  box.replaceChildren(chart, tip);
  show(points.length - 1, false);
}

/* A ring with the total in the middle and a legend that names every part.
   parts: [{ key, label, value }] */
function donutChart(box, parts, unit) {
  const total = parts.reduce((sum, part) => sum + part.value, 0);
  const radius = 58;
  const round = 2 * Math.PI * radius;
  const shown = parts.filter((part) => part.value);
  const gap = shown.length > 1 ? 2.5 : 0;
  let start = 0;
  const arcs = shown.map((part) => {
    const length = (part.value / total) * round;
    const arc = svg("circle", {
      class: `arc cat-${part.key}`,
      cx: 75,
      cy: 75,
      r: radius,
      "stroke-dasharray": `${Math.max(length - gap, 1)} ${round}`,
      "stroke-dashoffset": -start,
      transform: "rotate(-90 75 75)",
    }, svg("title", {}, `${part.label}: ${part.value}`));
    start += length;
    return arc;
  });
  const share = (value) => (total ? Math.round((value / total) * 100) : 0);

  box.replaceChildren(
    svg("svg", { class: "chart donut", viewBox: "0 0 150 150", role: "img", "aria-label": `${total} ${unit}` },
      svg("circle", { class: "ring", cx: 75, cy: 75, r: radius }),
      ...arcs,
      svg("text", { class: "total", x: 75, y: 76, "text-anchor": "middle" }, String(total)),
      svg("text", { class: "tick", x: 75, y: 94, "text-anchor": "middle" }, unit)),
    el("ul", { class: "legend" }, ...parts.map((part) =>
      el("li", {},
        el("span", { class: `key cat-${part.key}` }),
        el("span", {}, part.label),
        el("span", { class: "amount" }, `${part.value} (${share(part.value)}%)`)))),
  );
}
