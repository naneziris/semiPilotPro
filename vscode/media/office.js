// The office. Gets one status object per change (extension.js) and draws it. Text from the project only ever goes in as text.
"use strict";
(() => {
  const api = acquireVsCodeApi();
  const INK = "#23252b";
  // What each one wears. Drawn for a head with its centre at 44,58 and a radius of 25, looking right.
  const CREW = [
    ["scoper", "Scout", "#f2a541", `<path d="M20 44Q44 22 68 44Z" fill="#7a5b34"/><path d="M12 45H76" stroke="#5d4426" stroke-width="5" stroke-linecap="round"/>`],
    ["drafter", "Writer", "#e8718d", `<ellipse cx="40" cy="34" rx="22" ry="8" fill="#6b3fa0"/><circle cx="42" cy="25" r="3" fill="#6b3fa0"/>`],
    ["critic", "Critic", "#8d6cc9", `<circle cx="57" cy="53" r="9.5" fill="none" stroke="#e3b341" stroke-width="2.5"/><path d="M57 63Q54 74 46 82" fill="none" stroke="#e3b341" stroke-width="1.5"/><path d="M34 34L48 38M53 37L65 41" stroke="${INK}" stroke-width="3.5" stroke-linecap="round"/>`],
    ["planner", "Planner", "#4a9bd9", `<path d="M12 47L30 40" stroke="#f0c53a" stroke-width="5" stroke-linecap="round"/><path d="M30 40L34 38.5" stroke="${INK}" stroke-width="3" stroke-linecap="round"/><path d="M44 83L39 92L44 101L49 92Z" fill="#c43d3d"/>`],
    ["plancritic", "Plan critic", "#3fae9e", `<g fill="none" stroke="${INK}" stroke-width="2.5"><rect x="34" y="45" width="15" height="14" rx="3"/><rect x="52" y="45" width="15" height="14" rx="3"/><path d="M49 51H52M34 50L20 47"/></g>`],
    ["tester", "Tester", "#7cb950", `<path d="M20 50H68" stroke="#4c5563" stroke-width="4"/><rect x="33" y="43" width="35" height="18" rx="8" fill="#bfe8ff" fill-opacity=".45" stroke="#4c5563" stroke-width="3"/>`],
    ["builder", "Builder", "#ef7d4f", `<path d="M21 42Q22 22 44 22Q66 22 67 42Z" fill="#f6cf3c"/><path d="M15 43H75" stroke="#d9ad1c" stroke-width="5" stroke-linecap="round"/><path d="M44 22V36" stroke="#d9ad1c" stroke-width="4"/>`],
    ["reviewer", "Reviewer", "#d75a5a", `<path d="M22 44Q30 30 44 31Q60 31 66 44Q44 36 22 44Z" fill="#39424e"/><path d="M60 41L77 45" stroke="#39424e" stroke-width="5" stroke-linecap="round"/>`],
    ["checks", "Checks", "#97a3b3", `<path d="M44 33V20" stroke="#5f6b7a" stroke-width="3"/><circle cx="44" cy="17" r="4.5" fill="#e0483e"/><path d="M19 58H13M13 52V64" stroke="#5f6b7a" stroke-width="4" stroke-linecap="round"/>`],
  ];

  const draw = (colour, wears, delay) => `<svg viewBox="0 0 150 132" aria-hidden="true">
    <path d="M28 104H60M44 104V122M32 125L44 119L56 125" fill="none" stroke="#6b7280" stroke-width="4" stroke-linecap="round"/>
    <path class="limb" d="M38 82Q38 100 56 100V118H63M48 82Q50 95 66 97V117H73"/>
    <rect x="78" y="88" width="68" height="6" rx="2" fill="var(--desk)"/><path d="M86 94V126M138 94V126" stroke="var(--desk-dark)" stroke-width="5"/>
    <path d="M124 88V78M114 88H134" stroke="#4c5563" stroke-width="4"/>
    <path d="M114 44L136 40V80L114 76Z" fill="#39424e"/><path class="screenon" d="M116.5 48L133.5 45V76.500L116.5 73.500Z" fill="#9fe0ff"/>
    <g class="screenon"><path class="code" d="M119 54L130 52.500M119 60L127 59.500M119 66L131 67" stroke="#1f5f7a" stroke-width="2" fill="none"/></g>
    <path d="M84 86H106" stroke="#4c5563" stroke-width="4" stroke-linecap="round"/>
    <g class="body"><circle cx="44" cy="58" r="25" fill="${colour}"/>
      <g class="blink" style="--d:-${delay}s"><circle class="eye" cx="42" cy="53" r="6"/><circle class="eye" cx="58" cy="53" r="6"/>
        <circle class="pupil" cx="44" cy="54" r="2.7"/><circle class="pupil" cx="60" cy="54" r="2.7"/></g>
      <path class="lid mouth" d="M37 53Q42 57 47 53M53 53Q58 57 63 53"/><path class="mouth" d="M45 68Q51 73 58 67"/>${wears}
      <path class="wave limb" d="M62 74Q78 66 80 44M80 44L75 37M80 44L81 35M80 44L87 38"/>
      <path class="up limb" d="M22 70Q6 60 6 40M64 70Q82 60 82 40"/>
      <g class="mug"><path class="limb" d="M60 74Q70 84 78 74"/><path d="M76 62H90V75Q90 78 87 78H79Q76 78 76 75Z" fill="#fff" stroke="${INK}" stroke-width="2"/><path d="M90 66Q96 66 95 70Q95 74 90 74" fill="none" stroke="${INK}" stroke-width="2"/></g>
      <path class="steam" d="M80 58Q77 54 80 50M86 58Q83 54 86 50" fill="none" stroke="#9aa3af" stroke-width="2" stroke-linecap="round"/>
      <text class="zzz" x="72" y="36">z</text><text class="zzz" x="80" y="26">Z</text></g>
    <g class="arms"><path class="limb hand1" d="M58 78Q74 90 88 83"/><path class="limb hand2" d="M54 81Q78 96 100 83"/></g>
  </svg>`;

  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  };
  const byId = (id) => document.getElementById(id);
  const desks = {};
  CREW.forEach(([role, name, colour, wears], i) => {
    const d = el("div", "desk");
    const bubble = el("div", "bubble"), words = el("span"), small = el("small");
    bubble.append(words, small);
    const pic = el("div");
    pic.innerHTML = draw(colour, wears, i * 0.6); // only the constants above
    d.append(bubble, pic, el("div", "name", name));
    byId("office").append(d);
    desks[role] = { d, words, small, i };
  });

  const clock = (ms) => {
    const s = Math.max(0, Math.floor(ms / 1000)), two = (n) => String(n).padStart(2, "0");
    return s < 60 ? `${s}s` : s < 3600 ? `${Math.floor(s / 60)}m ${two(s % 60)}s` : `${Math.floor(s / 3600)}h ${two(Math.floor(s / 60) % 60)}m`;
  };

  let now = null;
  const tell = () => { // every second
    if (!now || !now.active || !desks[now.active.role]) return;
    const a = now.active;
    desks[a.role].small.textContent = [a.model, a.attempt > 1 ? `attempt ${a.attempt}` : "", now.since ? clock(Date.now() - now.since) : ""]
      .filter(Boolean).join(" · ");
  };

  const MOOD = { asking: "waving", review: "cheer", working: "coffee" };
  const STATE = { done: "done", building: "being built", stuck: "not built", skipped: "left out" };

  let gap = 0;
  function show(s, sure) {
    clearTimeout(gap);
    if (!sure && s.mode === "working" && !s.active && now && now.active) { // a moment between two steps: nobody jumps up
      gap = setTimeout(() => show(s, true), 3000);
      return;
    }
    now = s;
    const at = s.active && desks[s.active.role] ? s.active.role : null;
    for (const [role, k] of Object.entries(desks)) {
      const mood = role === at ? "typing" : s.mode === "working" ? (k.i % 2 ? "coffee" : "sleep") : MOOD[s.mode] || "sleep";
      k.d.className = `desk ${mood}${role === at ? " active" : ""}`;
      if (role === at) k.words.textContent = s.active.bubble;
    }
    const bar = byId("bar");
    bar.className = s.mode;
    const heading = s.mode === "asking" ? "semiPilot needs you" : s.title || "semiPilot Office";
    if (s.others && s.others.length) bar.title = s.project || "";
    const line = el("p", "", s.note || (at ? "" : s.active ? s.active.bubble : ""));
    bar.replaceChildren(el("h1", "", heading), line);
    line.setAttribute("role", "status");
    if (s.mode === "asking") bar.append(el("p", "", "Answer in the chat."));
    if (s.mode === "review" && s.url) {
      const b = el("button", "", "Open the request");
      b.addEventListener("click", () => api.postMessage({ type: "open" }));
      bar.append(b);
    }
    const list = byId("changes");
    list.replaceChildren();
    for (const c of s.changes) {
      const done = c.tasks.filter((t) => t.status === "done").length;
      const h = el("h2", "", c.title);
      const word = c.tasks.length ? `${done} of ${c.tasks.length} tasks` : STATE[c.status] || "";
      if (word) h.append(el("span", "state", ` · ${word}`));
      list.append(h);
      if (c.reason) list.append(el("p", "why", c.reason));
      if (c.tasks.length) {
        const ul = el("ul"), next = c.tasks.findIndex((t) => t.status !== "done");
        c.tasks.forEach((t, i) => ul.append(el("li", t.status === "done" ? "done" : i === next ? "now" : "", t.title)));
        list.append(ul);
      }
    }
    if (s.others && s.others.length) {
      list.append(el("h2", "beside", "Beside this"));
      for (const o of s.others) {
        const p = el("p", o.mode === "asking" ? "needs" : "state", `${o.title || o.project} · ${o.note || "working"}`);
        p.title = o.project;
        list.append(p);
      }
    }
    if (s.cost) list.append(el("p", "state", `$${s.cost.toFixed(2)} so far, at list prices`));
    tell();
  }

  window.addEventListener("message", (e) => { if (e.data && Array.isArray(e.data.changes)) show(e.data); });
  setInterval(tell, 1000);
  api.postMessage({ type: "ready" });
})();
