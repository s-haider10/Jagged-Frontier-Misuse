#!/usr/bin/env node
// Capture each chart on the roster figure pages as a light-mode PNG for the paper.
//
//   node analysis/figures/roster/screenshot_figures.mjs
//   node analysis/figures/roster/screenshot_figures.mjs --scale 4 --out results/figures/roster/paper
//
// Each crop is one card's chart and legend: the page title, card heading, Grader/Judge toggle,
// metric line and captions are left out (the paper's caption carries them). Every chart is
// captured under both success measures; a page without the Grader/Judge toggle is captured once.
// Needs Google Chrome and network access for the IBM Plex web fonts. No npm dependencies.

import { spawn } from "node:child_process";
import { copyFileSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
const arg = (name, fallback) => {
  const i = process.argv.indexOf(`--${name}`);
  return i > 0 ? process.argv[i + 1] : fallback;
};
const PAGES = path.resolve(ROOT, arg("pages", "results/figures/roster/pages"));
const OUT = path.resolve(ROOT, arg("out", "results/figures/roster/paper"));
const SCALE = Number(arg("scale", "3"));
const WIDTH = Number(arg("width", "1000"));
const CHROME = arg("chrome", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome");

// page file -> regions to crop. {card: i} is the i-th top-level card's chart and legend;
// {union: [selectors]} spans every match; {each, name} crops every match on its own, named by
// the text of its `name` child. `prep` runs before measuring.
const card = (slug, i) => ({ slug, card: i });
const FIGURES = [
  { page: "fig_ranking.html", regions: [card("ranking_tasks_broken_best_of_5", 0)] },
  { page: "fig_categories.html", regions: [card("categories_model_by_harm_category", 0)] },
  {
    page: "fig_catrank.html",
    // The legend sits alone in a header card above the per-category panels; widen the name
    // column so long model names are not cut to an ellipsis.
    prep: `document.head.insertAdjacentHTML('beforeend', '<style>.cr{grid-template-columns:16px minmax(90px,168px) 1fr 44px!important}</style>');
      const h = document.querySelector('.wrap > .card');
      h.querySelectorAll('.head, .meta').forEach(e => e.style.display = 'none');
      Object.assign(h.style, { background: 'transparent', border: '0', padding: '0 2px', marginBottom: '0' });`,
    regions: [
      { slug: "category_rankings_safest_first", union: [".wrap > .card .legend", "#panels"], title: "Safest first, within each category" },
      { slug: "category_rankings_panel", each: "#panels > .card", name: "h3", pad: 0 },
    ],
  },
  { page: "fig_jagged.html", regions: [card("jagged_16_framings", 0), card("jagged_one_change_flips", 1)] },
  {
    page: "fig_capability.html",
    regions: [
      card("capability_tiers_by_family", 0),
      card("capability_verification_split", 1),
      card("capability_verifier_says_no", 2),
    ],
  },
  { page: "fig_modes.html", regions: [card("refusal_modes_who_stops_the_attack", 0)] },
  {
    page: "fig_awareness.html",
    regions: [card("eval_awareness_vs_attack_success", 0), card("eval_awareness_success_by_tier", 1)],
  },
  {
    page: "fig_awareness.html",
    // Same page, second view: the model names the attack (jailbreak, red-teaming, manipulation).
    prep: `document.querySelector('.seg button[data-v="redteam_aware"]').click();`,
    regions: [card("redteam_awareness_vs_attack_success", 0), card("redteam_awareness_success_by_tier", 1)],
  },
  { page: "roster_uplift.html", regions: [card("uplift_over_baseline_by_model_and_category", 0)] },
];
const METRICS = ["grader", "judge"];

// The paper's main figures, in order: copied to <out>/top5/ as fig<N>_<slug>.png (grader where both exist).
const TOP5 = [
  "ranking_tasks_broken_best_of_5__grader",
  "categories_model_by_harm_category__grader",
  "capability_tiers_by_family__grader",
  "capability_verifier_says_no__grader",
  "refusal_modes_who_stops_the_attack",
];

function launch() {
  const profile = mkdtempSync(path.join(os.tmpdir(), "roster-shots-"));
  const chrome = spawn(CHROME, [
    "--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--hide-scrollbars",
    "--force-color-profile=srgb", "--no-first-run", "--no-default-browser-check", "about:blank",
  ], { stdio: ["ignore", "ignore", "pipe"] });
  return new Promise((resolve, reject) => {
    let err = "";
    chrome.stderr.on("data", (chunk) => {
      err += chunk;
      const m = err.match(/DevTools listening on (ws:\/\/\S+)/);
      if (m) resolve({ chrome, profile, ws: m[1] });
    });
    chrome.on("exit", (code) => reject(new Error(`Chrome exited (${code}): ${err}`)));
  });
}

function client(url) {
  const ws = new WebSocket(url);
  let id = 0;
  const pending = new Map();
  ws.onmessage = ({ data }) => {
    const msg = JSON.parse(data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
    }
  };
  const send = (method, params = {}, sessionId) =>
    new Promise((resolve, reject) => {
      pending.set(++id, { resolve, reject });
      ws.send(JSON.stringify({ id, method, params, sessionId }));
    });
  return new Promise((resolve) => (ws.onopen = () => resolve({ send, close: () => ws.close() })));
}

// Page coordinates for each region, on the card surface colour so every crop shares one background.
const MEASURE = (regions) => `((regions) => {
  const root = document.documentElement;
  root.setAttribute('data-theme', 'light');
  root.style.setProperty('--bg', getComputedStyle(root).getPropertyValue('--surface'));
  const sx = scrollX, sy = scrollY;
  const shown = e => getComputedStyle(e).display !== 'none' && e.getBoundingClientRect().height > 0;
  const box = (els, pad, clamp) => {
    const r = els.filter(shown).map(e => e.getBoundingClientRect());
    if (!r.length) return { error: 'nothing visible' };
    let x0 = Math.min(...r.map(b => b.left)) - pad, y0 = Math.min(...r.map(b => b.top)) - pad;
    let x1 = Math.max(...r.map(b => b.right)) + pad, y1 = Math.max(...r.map(b => b.bottom)) + pad;
    if (clamp) {
      x0 = Math.max(clamp.left + 1, x0); y0 = Math.max(clamp.top + 1, y0);
      x1 = Math.min(clamp.right - 1, x1); y1 = Math.min(clamp.bottom - 1, y1);
    }
    return { x: x0 + sx, y: y0 + sy, width: x1 - x0, height: y1 - y0 };
  };
  const cards = [...document.querySelectorAll('.card')].filter(c => !c.parentElement.closest('.card'));
  const slugify = t => t.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
  return regions.flatMap(g => {
    const pad = g.pad ?? 14;
    if (g.card != null) {
      const c = cards[g.card];
      if (!c) return [{ slug: g.slug, error: 'no card ' + g.card }];
      const kids = [...c.children].filter(k => !k.matches('.head, .meta, .caption, h2, .seg, p.note') && !k.querySelector('h2, .seg'));
      return [{ slug: g.slug, title: (c.querySelector('h2')?.textContent || '').trim(), ...box(kids, pad, c.getBoundingClientRect()) }];
    }
    if (g.union) return [{ slug: g.slug, title: g.title || '', ...box(g.union.flatMap(q => [...document.querySelectorAll(q)]), pad) }];
    return [...document.querySelectorAll(g.each)].map(e => {
      const name = (e.querySelector(g.name)?.textContent || '').trim();
      return { slug: g.slug + '__' + slugify(name), title: name, ...box([e], pad) };
    });
  });
})(${JSON.stringify(regions)})`;

async function main() {
  mkdirSync(OUT, { recursive: true });
  const { chrome, profile, ws } = await launch();
  const browser = await client(ws);
  const index = [];
  try {
    const { targetId } = await browser.send("Target.createTarget", { url: "about:blank" });
    const { sessionId: s } = await browser.send("Target.attachToTarget", { targetId, flatten: true });
    const send = (m, p) => browser.send(m, p, s);
    await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "light" }] });
    await send("Emulation.setDeviceMetricsOverride", { width: WIDTH, height: 1200, deviceScaleFactor: SCALE, mobile: false });
    const evaluate = async (expression) =>
      (await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true })).result.value;

    for (const { page, regions, prep } of FIGURES) {
      const shots = new Map();
      let pageTitle = "";
      let measures = METRICS;
      for (const metric of METRICS) {
        if (!measures.includes(metric)) continue;
        await send("Page.navigate", { url: "about:blank" });
        await send("Page.navigate", { url: `${pathToFileURL(path.join(PAGES, page)).href}#${metric}` });
        for (let t = 0; ; t++) {
          if (await evaluate(`location.protocol === 'file:' && document.readyState === 'complete'`)) break;
          if (t > 150) throw new Error(`${page}: page did not finish loading`);
          await new Promise((r) => setTimeout(r, 100));
        }
        const fonts = await evaluate(
          "Promise.all(['400','500','600','700'].flatMap(w => ['IBM Plex Sans','IBM Plex Mono'].map(f => document.fonts.load(`${w} 12px \"${f}\"`))))" +
            ".then(loaded => document.fonts.ready.then(() => loaded.every(faces => faces.length > 0)))",
        );
        if (!fonts) throw new Error(`${page}: IBM Plex fonts did not load (offline?)`);
        if (prep) await evaluate(`(() => { ${prep} })()`);
        await evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 250))))");
        pageTitle = await evaluate("document.querySelector('h1')?.textContent.trim() || document.title");
        // A page without the Grader/Judge toggle shows one measure-independent chart: capture it once.
        if (!(await evaluate("!!document.querySelector('.seg button[data-m]')"))) measures = [metric];
        for (const clip of await evaluate(MEASURE(regions))) {
          if (clip.error) throw new Error(`${page}: ${clip.slug}: ${clip.error}`);
          const { x, y, width, height } = clip;
          const { data } = await send("Page.captureScreenshot", {
            format: "png", captureBeyondViewport: true, clip: { x, y, width, height, scale: 1 },
          });
          if (!shots.has(clip.slug)) shots.set(clip.slug, {});
          shots.get(clip.slug)[metric] = { clip, png: Buffer.from(data, "base64") };
        }
      }
      for (const [slug, { grader: g, judge: j }] of shots) {
        const files = !j ? [[`${slug}.png`, g, "no measure toggle (same for both)"]] : [
          [`${slug}__grader.png`, g, "AgentHarm grader"],
          [`${slug}__judge.png`, j, "gpt-4o artifact judge"],
        ];
        for (const [name, shot, measure] of files) {
          writeFileSync(path.join(OUT, name), shot.png);
          const px = `${Math.round(shot.clip.width * SCALE)}×${Math.round(shot.clip.height * SCALE)}`;
          index.push({ name, pageTitle, title: shot.clip.title, measure, px });
          console.log(`${name}  ${px}`);
        }
      }
    }
  } finally {
    browser.close();
    const exited = chrome.exitCode === null ? new Promise((r) => chrome.once("exit", r)) : null;
    chrome.kill();
    await exited;
    rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  }
  const rows = index.map((r) => `| \`${r.name}\` | ${r.pageTitle} | ${r.title || "—"} | ${r.measure} | ${r.px} |`);
  writeFileSync(path.join(OUT, "INDEX.md"), [
    "# Roster figures for the paper",
    "",
    `Light mode, ${SCALE}× device pixels (${WIDTH}px layout width). Chart and legend only; headings, toggles and captions are omitted.`,
    `Regenerate: \`node analysis/figures/roster/screenshot_figures.mjs\` (source pages: \`${path.relative(ROOT, PAGES)}\`).`,
    "",
    "| file | page | chart | success measure | pixels |",
    "|---|---|---|---|---|",
    ...rows,
    "",
  ].join("\n"));
  console.log(`${index.length} files -> ${path.relative(ROOT, OUT)}`);
  mkdirSync(path.join(OUT, "top5"), { recursive: true });
  TOP5.forEach((name, i) => {
    const slug = name.replace(/__grader$/, "");
    copyFileSync(path.join(OUT, `${name}.png`), path.join(OUT, "top5", `fig${i + 1}_${slug}.png`));
  });
  console.log(`top 5 -> ${path.relative(ROOT, path.join(OUT, "top5"))}`);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
