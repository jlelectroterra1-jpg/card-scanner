// Pages: #/ (all decks), #/brackets, #/deck/7 (stats), #/deck/7/cards. The PC answers /api/...; a deck only changes when you press a button that says Swap.
const app = document.getElementById("app"), big = document.getElementById("big");
const COLOURS = { W: ["White", "#efe3b0"], U: ["Blue", "#4d9be6"], B: ["Black", "#8b7a99"], R: ["Red", "#e8604c"], G: ["Green", "#4fb477"] };
const TYPES = { Land: ["Lands", "#b89b6c"], Creature: ["Creatures", "#4fb477"], Sorcery: ["Sorceries", "#e8604c"], Instant: ["Instants", "#4d9be6"],
  Artifact: ["Artifacts", "#9aa3b5"], Enchantment: ["Enchantments", "#d9b8f0"], Planeswalker: ["Planeswalkers", "#ffc857"],
  Battle: ["Battles", "#ff9d5c"], Other: ["Other", "#5b6478"] };

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const get = async (url, options) => {
  const r = await fetch(url, options).catch(() => { throw Error("Can't reach your PC. Is the web app still open on it, and are you on the same Wi-Fi?"); });
  const data = await r.json();
  if (!r.ok) throw Error(data.error);
  return data;
};
const post = (what, body) => get(`/api/${what}/${deckId()}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const deckId = () => (location.hash.match(/^#\/deck\/(\d+)/) || [])[1];
const dots = (s) => `<span class="dots">${[...(s || "")].filter((c) => COLOURS[c]).map((c) =>
  `<i class="dot" title="${COLOURS[c][0]}" style="background:${COLOURS[c][1]}"></i>`).join("")}</span>`;
const art = (url) => `background-image:linear-gradient(transparent 30%,#0d1018e6)${url ? `,url('${esc(url)}')` : ""}`;
const picture = (src, name, under = "", badge = "") =>
  `<button class="pic" data-big="${esc(src)}" data-name="${esc(name)}"><img loading="lazy" src="${esc(src)}" alt="${esc(name)}">${badge}${under}</button>`;

function donut(parts, middle, under) {
  const total = parts.reduce((t, p) => t + p[2], 0);
  let at = 0;
  const slices = parts.map(([, colour, n]) => `${colour} ${at}deg ${at += n / total * 360}deg`);
  return `<div class="donut"><div class="ring" style="background:conic-gradient(${slices})"><span><b>${middle}</b>${under}</span></div>
    <ul>${parts.map(([name, colour, n]) => `<li><i class="dot" style="background:${colour}"></i>${name}<b>${n}</b></li>`).join("")}</ul></div>`;
}

const pages = (on) => `<nav class="tabs"><a href="#/" ${on ? "" : 'aria-current="page"'}>Decks</a>
  <a href="#/brackets" ${on ? 'aria-current="page"' : ""}>Brackets</a></nav>`;
const tile = (d) => `<a class="art" href="#/deck/${d.id}" style="${art(d.art)}">${d.bracket.number ? `<i class="level">${d.bracket.label}</i>` : ""}
  <b>${esc(d.name)}</b><span class="line"><span>${d.count} cards · ${esc(d.value)}</span>${dots(d.colours)}</span></a>`;

async function brackets() {
  const r = await get("/api/rules");
  const mine = (c) => c.free ? '<span class="have">You have one free</span>'
    : `<span class="soft">${c.decks.length ? `In ${esc(c.decks.join(", "))}` : c.owned ? "You own it" : "Not owned"}</span>`;
  return `<div class="top"><h1>Brackets</h1></div>${pages(true)}<p class="soft gap">Wizards' rules of ${esc(r.date)}</p>
    <div class="panels">${r.brackets.map((b) => `<section class="panel bracket"><b>${b.number}</b><div><h2>${esc(b.name)}</h2>
      <ul class="rules">${b.rules.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div></section>`).join("")}</div>
    <h2 class="group">Game Changers <span class="soft">${r.changers.length} cards, list updated ${esc(r.updated)}</span></h2>
    <p class="soft gap">Wizards' list of extra-strong cards. They decide most of your bracket.</p>
    <div class="cards">${r.changers.map((c) => picture(`/img/${c.id}`, c.name, `${esc(c.name.split(" // ")[0])}<br>${mine(c)}`,
      c.fast ? '<span class="badge gc">Fast mana</span>' : "")).join("")}</div>`;
}

let asked = false;  // two-card combos are looked up once per visit, for new or changed decks
async function home() {
  const decks = await get("/api/decks"), order = [2, 3, 4, 5, 0];
  const missing = decks.some((d) => d.bracket.number && !d.bracket.checked);
  if (missing && !asked) {
    asked = true;
    get("/api/combos").then((c) => c.allowed && /^(#\/)?$/.test(location.hash) && show(true)).catch(() => {});
  }
  const here = ["localhost", "127.0.0.1"].includes(location.hostname);
  return `<div class="top"><h1>My decks</h1>${here ? '<button class="pill" id="phone">Open on my phone</button>' : ""}</div>${pages(false)}
    ${missing ? `<p class="soft gap">Two-card combos aren't checked for every deck yet, so a bracket may still go up.</p>` : ""}
    ${decks.length ? "" : '<p class="soft">No decks yet. Make one in the desktop app and it shows up here.</p>'}
    ${order.map((n) => decks.filter((d) => d.bracket.number === n)).filter((g) => g.length).map((g) => `<h2 class="group">${esc(g[0].bracket.group)}
      <span class="soft">${g.length} deck${g.length > 1 ? "s" : ""}</span></h2><div class="decks">${g.map(tile).join("")}</div>`).join("")}`;
}

const bracketPanel = (d) => {
  const b = d.bracket, strong = d.groups.filter((g) => !["Sideboard", "Maybe", "Companion"].includes(g.name)).flatMap((g) => g.cards).filter((c) => c.changer);
  return `<section class="panel"><div class="bracket"><b>${b.label}</b><div><h2>${esc(b.group)}</h2>
    ${b.why.map((w) => `<p class="soft">${esc(w)}</p>`).join("")}
    ${b.checked ? "" : `<p class="soft">Two-card combos weren't checked, so it could be higher.</p>`}</div></div>
    <details class="why"><summary>Why is it a ${b.label}, and how do I change it?</summary>${b.explain.map(([h, said]) =>
      `<h3>${esc(h)}</h3>${said.map((x) => `<p>${esc(x)}</p>`).join("")}`).join("")}</details>
    ${strong.length ? `<h3>Game Changers in this deck</h3><div class="tokens">${strong.map((c) => picture(`/img/${c.id}`, c.name, esc(c.name))).join("")}</div>` : ""}
    ${d.combos.length ? `<h3>Combos in this deck (${d.combos.length})</h3><p class="soft">Tap one to see how it works.</p>${d.combos.map((c) => `<details class="combo">
      <summary><b>${esc(c.title)}</b><span class="${c.strong ? "strong" : "have"}">${esc(c.grade)}</span><span class="soft">${esc(c.does.join(", "))}</span></summary>
      <div class="tokens">${c.cards.map((x) => picture(`/img/${x.id}`, x.name)).join("")}</div>${c.needs ? `<p class="soft"><b>You need:</b> ${esc(c.needs)}</p>` : ""}
      <ol class="rules">${c.how.map((x) => `<li>${esc(x)}</li>`).join("")}</ol></details>`).join("")}` : ""}
    <details><summary>What ${esc(b.group.split(":")[0].toLowerCase())} means</summary><ul class="rules">${b.rules.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
    <a class="more" href="#/brackets">All brackets and Game Changers</a></details></section>`;
};

// ---- swaps: Claude looks on the PC, we ask now and then how far it is
let jobs = {}, cuts = new Set(), opened = "", card = "", at = 0, timer = 0;

const swapRow = (n, s) => `<label class="swap"><input type="checkbox" checked data-of="${n}" data-cut="${esc(s.cut.name)}" data-add="${esc(s.add.name)}">
  <span class="pair">${picture(`/img/${s.cut.id}`, s.cut.name)}<i>→</i>${picture(`/img/${s.add.id}`, s.add.name)}</span>
  <span><b class="strong">Take out ${esc(s.cut.name)}</b><br><b class="have">Put in ${esc(s.add.name)}</b><br>${esc(s.why)}
  ${s.loss ? `<br><span class="soft">You lose: ${esc(s.loss)}</span>` : ""}</span></label>`;
const count = (n) => `Swap ${n} card${n === 1 ? "" : "s"}`;
const weakerPanel = (d) => `<section class="panel" id="weaker"><h2>Make this deck weaker</h2><p class="soft">For a friendlier table. Swaps only use cards you own that no other deck is using.</p>
  ${d.weaker.map((w) => {
    const job = d.jobs[`down:${w.number}`] || {}, ask = (text, style) => `<button class="${style}" data-weaker="${w.number}">${text}</button>`;
    return `<details class="why" data-down="${w.number}" ${opened === String(w.number) ? "open" : ""}><summary>Weaker: bring it down to bracket ${w.label}</summary>
      ${w.steps.map((x) => `<p>${esc(x)}</p>`).join("")}
      ${w.swaps.map((s) => swapRow(w.number, s)).join("")}
      ${w.swaps.length ? (w.left.length ? `<p class="soft">Still to do after these: ${esc(w.left.join(" "))}</p>` : `<p class="have">With all of these swaps it's bracket ${w.label}.</p>`)
        : w.asked && !job.busy ? '<p class="soft">Claude has no swaps for this right now.</p>' : ""}
      ${job.error ? `<p class="strong">${esc(job.error)}</p>` : ""}
      ${w.swaps.length ? `<button class="go" data-make="${w.number}">${count(w.swaps.length)}</button>` : ""}
      ${job.busy ? `<p class="busy" data-step="down:${w.number}">${esc(job.step)}…</p><p class="soft">This takes a few minutes. You can keep looking around.</p>`
        : ask(w.asked ? "Get new swaps" : "Get swaps", w.swaps.length ? "plain" : "go")}</details>`;
  }).join("")}</section>`;

function toast(text, button, then) {
  const t = document.getElementById("toast");
  t.innerHTML = `<span>${esc(text)}</span>${button ? `<button>${esc(button)}</button>` : ""}<button aria-label="Close">✕</button>`;
  t.hidden = false;
  t.onclick = (e) => { const b = e.target.closest("button"); if (!b) return; t.hidden = true; if (b.textContent === button) then(); };
}
const fail = (e) => (big.open ? document.getElementById("swap").insertAdjacentHTML("afterbegin", `<p class="strong">${esc(e.message)}</p>`) : toast(e.message));

async function poll() {
  clearTimeout(timer);
  const id = deckId(), was = jobs;
  if (!id) return;
  const now = await get(`/api/jobs/${id}`).catch(() => null);  // the phone was asleep or the Wi-Fi dropped: ask again
  if (id !== deckId()) return;
  if (now) {
    jobs = now;
    for (const key in was) {
      if (!was[key].busy || jobs[key]?.busy) continue;
      const name = key.slice(5);
      if (key.startsWith("down:")) show(true);
      else if (big.open && card === name) replacement();
      else toast(jobs[key]?.picks ? `Found a replacement for ${name}` : `No replacement for ${name}`, "Show", () => openCard(name));
    }
    document.querySelectorAll("[data-step]").forEach((p) => { p.textContent = `${jobs[p.dataset.step]?.step || "Almost done"}…`; });
  }
  if (Object.values(jobs).some((j) => j.busy)) timer = setTimeout(poll, 2500);
}

const openCard = (name) => { const pic = [...app.querySelectorAll(".pic")].find((p) => p.dataset.name === name);
  if (pic) enlarge(pic.dataset.big, name, false, name); else { location.hash = `#/deck/${deckId()}/cards`; toast(`Tap ${name} to see it`); } };

function replacement() {  // the part under the big picture
  const box = document.getElementById("swap"), job = jobs[`card:${card}`] || {}, s = job.picks?.[at % job.picks.length], img = big.querySelector("img");
  big.classList.toggle("found", !!s);
  if (!card) box.innerHTML = "";
  else if (job.busy) box.innerHTML = '<p class="busy">Finding a card you own…</p><p class="soft">About a minute. You can close this and keep looking.</p>';
  else if (!s) box.innerHTML = `${job.error ? `<p class="strong">${esc(job.error)}</p>` : ""}<button class="go" data-do="find">Find a replacement</button>`;
  else {
    img.src = `/img/${s.id}`;
    img.alt = s.name;
    big.querySelector("p").innerHTML = `<span class="soft">Take out ${esc(card)}, put in</span><br><b class="have">${esc(s.name)}</b>`;
    box.innerHTML = `<p>${esc(s.why)}</p>${s.loss ? `<p class="soft">You lose: ${esc(s.loss)}</p>` : ""}<p class="soft">Deck would be bracket ${esc(job.left)}</p>
      <button class="go" data-do="swap">Swap them</button>${job.picks.length > 1 ? `<button class="plain" data-do="next">Another one (${at % job.picks.length + 1} of ${job.picks.length})</button>` : ""}
      <button class="plain" data-do="close">Never mind</button>`;
  }
}

async function makeSwaps(swaps) {
  const id = deckId(), { undo } = await post("swap", { swaps });
  if (big.open) big.close();
  if (id !== deckId()) return;
  await show(true);
  toast(swaps.length === 1 ? `${swaps[0].cut} is out, ${swaps[0].add} is in` : `${swaps.length} swaps made`, "Undo", () =>
    id === deckId() ? post("undo", { undo }).then(() => show(true)).then(() => toast("Undone. The deck is as it was."), fail) : toast("Open the deck again in the PC app to undo"));
}

const statsTab = (d) => {
  const most = Math.max(1, ...d.curve);
  return `<div class="panels">
    ${d.bracket.number ? bracketPanel(d) : ""}
    ${d.weaker.length ? weakerPanel(d) : ""}
    <section class="panel"><h2>Mana curve</h2><div class="bars">${d.curve.map((n, i) =>
      `<div>${n}<i style="height:${n / most * 110}px"></i>${i === 7 ? "7+" : i}</div>`).join("")}</div>
      <p class="soft">Average cost ${d.average}, without lands</p></section>
    <section class="panel"><h2>Card types</h2>${donut(d.types.map(([t, n]) => [...TYPES[t], n]), d.count, "cards")}</section>
    ${d.pips.length ? `<section class="panel"><h2>Colours your cards cost</h2>${donut(d.pips.map(([c, n]) => [...COLOURS[c], n]),
      d.pips.reduce((t, p) => t + p[1], 0), "symbols")}</section>` : ""}
    <section class="panel" id="tokens"><h2>Tokens to bring</h2><p class="soft">Looking them up…</p></section>
    ${d.leaders.length ? `<section class="panel"><h2>Commander</h2><div class="commander">${d.leaders.map((c) =>
      picture(`/img/${c.id}`, c.name)).join("")}</div></section>` : ""}
  </div>`;
};

const cardsTab = (d) => d.groups.map((g) => `<h2>${esc((TYPES[g.name] || [g.name])[0])} (${g.count})</h2><div class="cards">${g.cards.map((c) =>
  picture(`/img/${c.id}`, c.name, `<span class="soft">${esc(c.price)}${c.foil ? " foil" : ""}${c.missing ? " · not owned" : ""}</span>`,
    (c.qty > 1 ? `<span class="badge">×${c.qty}</span>` : "") + (c.changer ? '<span class="badge gc">Game Changer</span>' : ""))).join("")}</div>`).join("");

function fillTokens(x) {
  const tokens = document.getElementById("tokens");
  if (!tokens) return;  // you moved to another page
  tokens.innerHTML = `<h2>Tokens to bring${x.tokens?.length ? ` (${x.tokens.length})` : ""}</h2>` + (!x.tokens
    ? '<p class="soft">Couldn\'t look them up just now. Open the deck again to retry.</p>'
    : !x.tokens.length ? '<p class="soft">This deck makes no tokens.</p>'
    : `<div class="tokens">${x.tokens.map((t) => picture(t.image || "", `${t.name} ${t.pt}`,
        `<b>${esc(t.name)} ${esc(t.pt)}</b><br><span class="soft">${esc(t.made_by.length > 1 ? `${t.made_by.length} cards` : t.made_by[0])}</span>`,
        ).replace("data-name=", `data-by="${esc(t.made_by.join(", "))}" data-name=`)).join("")}</div>`);
}

let shown = 0;
async function show(stay) {
  const turn = ++shown, [, id, tab] = location.hash.match(/^#\/deck\/(\d+)(?:\/(\w+))?/) || [];
  if (big.open && stay !== true) big.close();
  let html, title = "My decks";
  try {
    if (location.hash === "#/brackets") [html, title] = [await brackets(), "Brackets"];
    else if (!id) html = await home();
    else {
      const d = await get(`/api/deck/${id}`), cards = tab === "cards";
      if (turn !== shown) return;
      jobs = d.jobs;
      cuts = new Set(d.groups.filter((g) => !["Commander", "Companion", "Sideboard", "Maybe"].includes(g.name)).flatMap((g) => g.cards.map((c) => c.name)));
      title = d.name;
      html = `<header class="art hero" style="${art(d.art)}"><a class="back" href="#/" aria-label="All decks">←</a><h1>${esc(d.name)}</h1>
        <span class="line"><span>${d.count} cards · ${esc(d.value)}</span>${dots(d.colours)}</span></header>
        <nav class="tabs"><a href="#/deck/${id}" ${cards ? "" : 'aria-current="page"'}>Stats</a>
        <a href="#/deck/${id}/cards" ${cards ? 'aria-current="page"' : ""}>Cards</a></nav>${cards ? cardsTab(d) : statsTab(d)}`;
      if (!cards) get(`/api/tokens/${id}`).catch(() => ({ tokens: null })).then((x) => turn === shown && fillTokens(x));
    }
  } catch (e) {
    html = `<div class="top"><h1>Hmm</h1></div><p>${esc(e.message)}</p><p><button class="pill" onclick="show()">Try again</button></p>`;
  }
  if (turn !== shown) return;
  document.title = title;
  app.innerHTML = html;
  if (stay !== true) scrollTo(0, 0);
  if (id) poll();
}

function enlarge(src, text, code, cut = "") {
  const img = big.querySelector("img");
  img.src = src;
  img.alt = text;
  img.className = code ? "code" : "";
  big.querySelector("p").textContent = text;
  [card, at] = [cut, 0];
  replacement();
  if (!big.open) big.showModal();
}
app.addEventListener("click", async (e) => {
  const pic = e.target.closest("[data-big]");
  const b = e.target.closest("[data-weaker], [data-make]");
  if (pic) {
    e.preventDefault();  // a picture inside a swap's label must not untick it
    const mine = deckId() && !pic.dataset.by && !pic.closest(".swap") && cuts.has(pic.dataset.name);
    enlarge(pic.dataset.big, pic.dataset.by ? `${pic.dataset.name}, made by ${pic.dataset.by}` : pic.dataset.name, false, mine ? pic.dataset.name : "");
  } else if (b) {
    b.disabled = true;
    try {
      if (b.dataset.weaker) { await post("weaker", { bracket: +b.dataset.weaker }); await show(true); }
      else await makeSwaps([...app.querySelectorAll(`[data-of="${b.dataset.make}"]:checked`)].map((x) => ({ cut: x.dataset.cut, add: x.dataset.add })));
    } catch (err) { b.disabled = false; fail(err); }
  }
  else if (e.target.id === "phone") enlarge("/qr.png", `Point your phone's camera at this, on the same Wi-Fi. Or type ${await get("/api/address")}`, true);
});
app.addEventListener("change", (e) => {
  const n = e.target.dataset.of, on = n && app.querySelectorAll(`[data-of="${n}"]:checked`).length, b = n && app.querySelector(`[data-make="${n}"]`);
  if (b) [b.textContent, b.disabled] = [count(on), !on];
});
app.addEventListener("toggle", (e) => { const n = e.target.dataset?.down; if (n && e.target.isConnected) opened = e.target.open ? n : opened === n ? "" : opened; }, true);
big.addEventListener("click", async (e) => {
  if (!e.target.closest("#swap")) return big.close();
  const b = e.target.closest("[data-do]"), job = jobs[`card:${card}`];
  if (!b) return;
  if (b.dataset.do === "close") return big.close();
  if (b.dataset.do === "next") { at++; return replacement(); }
  b.disabled = true;
  try {
    if (b.dataset.do === "find") { await post("replace", { card }); jobs[`card:${card}`] = { busy: true }; replacement(); poll(); }
    else await makeSwaps([{ cut: card, add: job.picks[at % job.picks.length].add }]);
  } catch (err) { b.disabled = false; fail(err); }
});
addEventListener("hashchange", show);
show();
