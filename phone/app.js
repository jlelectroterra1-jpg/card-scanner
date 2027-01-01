// Pages: #/ (all decks), #/cards (your collection), #/sets (how much of each set you have), #/sets/dsk (what is missing in it), #/trade (two piles against each other), #/trade/give and #/trade/get (add a card to one), #/wishlist (cards you want), #/wishlist/add, #/build (pick a commander), #/build/Name (the deck you could make), #/brackets, #/deck/7 (overview), #/deck/7/swaps, #/deck/7/buy (cards to buy for it), #/deck/7/cards, #/deck/7/tokens, #/deck/7/test, #/deck/7/check (scan your real deck again), #/deck/7/print, #/scan, #/add (a card to your collection), #/deck/7/add (to a deck), #/new-deck, #/website (matching with the website), #/phone (on the PC: let a phone in), #/join (on a phone that is not in yet). As a website (online.py): #/in signs you in, #/new/code makes your account, and what needs the PC (Claude, test games) is left out. The PC answers /api/...; a deck only changes when you press a button that says Swap.
const app = document.getElementById("app"), big = document.getElementById("big");
const ONLINE = document.documentElement.classList.contains("online");  // the website: no PC behind it
const pictureOf = (id) => !id ? "" : ONLINE ? `https://cards.scryfall.io/normal/front/${id[0]}/${id[1]}/${id}.jpg` : `/img/${id}`;
const COLOURS = { W: ["White", "#f5ecca"], U: ["Blue", "#64a5f0"], B: ["Black", "#96829b"], R: ["Red", "#f06e5a"], G: ["Green", "#5fc37d"] };
const TYPES = { Land: ["Lands", "#b89b6c"], Creature: ["Creatures", "#4fb477"], Sorcery: ["Sorceries", "#e8604c"], Instant: ["Instants", "#4d9be6"],
  Artifact: ["Artifacts", "#9aa3b5"], Enchantment: ["Enchantments", "#d9b8f0"], Planeswalker: ["Planeswalkers", "#ffc857"],
  Battle: ["Battles", "#ff9d5c"], Other: ["Other", "#5b6478"] };

// Simple line pictures.
const ICONS = { binder: "M6 3h13v18H6zM6 3v18M10 3v18M3 7h4M3 12h4M3 17h4", decks: "M12 3 3 8l9 5 9-5zM3 12l9 5 9-5M3 16l9 5 9-5", star: "m12 3 2.8 5.8 6.2.9-4.5 4.4 1 6.3L12 17.4 6.5 20.4l1-6.3L3 9.7l6.2-.9z",
  swap: "M4 8h15l-4-4M20 16H5l4 4", yes: "m4 12.5 5.5 5.5L20 7", no: "M5 5l14 14M19 5 5 19", right: "M4 12h16m-6-6 6 6-6 6", back: "M20 12H4m6-6-6 6 6 6",
  why: "M8.5 8.5a3.5 3.5 0 1 1 5 3.2c-1 .6-1.5 1.3-1.5 2.8M12 18.5v.2", saved: "M4 4h13l3 3v13H4zM8 4v5h7V4M8 20v-6h8v6", phone: "M7 2h10v20H7zM11 18.5h2",
  chart: "M4 20V10M10 20V4M16 20v-7M21 20H3", cards: "M4 5h11v15H4zM8 5V2h12v15h-5", down: "M12 4v16m-6-6 6 6 6-6", warn: "M12 3 2 20h20zM12 10v5M12 17.5v.2",
  combo: "M10 14a4 4 0 0 0 6 .5l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6-.5l-3 3a4 4 0 0 0 6 6l1-1", search: "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13M15.5 15.5 21 21",
  play: "M7 4v16l13-8z", stop: "M6 6h12v12H6z", hand: "M3 8l8-3 4 12-8 3zM13 5h8v13h-5", land: "M3 20 9 8l4 7 3-4 5 9z",
  bin: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5", edit: "M4 20l1-5L16 4l4 4L9 19zM14 6l4 4", send: "M12 20V5m-6 6 6-6 6 6",
  scan: "M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M8 8h8v8H8z",
  refresh: "M20 11a8 8 0 1 0-2 6M20 4v7h-7",
  build: "M14 4a5 5 0 0 0-1 6l-9 8 2 2 8-9a5 5 0 0 0 6-6l-3 3-3-1-1-3z", lock: "M5 11h14v10H5zM8 11V7a4 4 0 0 1 8 0v4", home: "M3 11 12 4l9 7M6 9v11h12V9",
  print: "M7 9V3h10v6M7 17H4V9h16v8h-3M7 14h10v7H7z", copy: "M8 8h12v12H8zM16 8V4H4v12h4",
  token: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M12 8l4 4-4 4-4-4z",
  plus: "M12 5v14M5 12h14", minus: "M5 12h14", undo: "M4 9h10a6 6 0 0 1 0 12H8M4 9l5-5M4 9l5 5" };
const icon = (name) => `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[name]}"/></svg>`;
const refresh = `<button class="refresh" data-refresh aria-label="Refresh">${icon("refresh")}</button>`;
const badge = (b) => b.number ? `<i class="level b${b.number}">${b.label}</i>` : "";

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const get = async (url, options) => {
  const r = await fetch(url, options).catch(() => { throw Error(ONLINE ? "No internet. Try again in a minute." : "Can't reach your PC. Is it on, with the web app open?"); });
  const data = await r.json();
  if (r.status === 401) location.hash = ONLINE ? "#/in" : "#/join";
  if (!r.ok) throw Error(data.error);
  return data;
};
const post = (what, body) => get(`/api/${what}/${deckId()}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const deckId = () => (location.hash.match(/^#\/deck\/(\d+)/) || [])[1];
const dots = (s) => `<span class="dots">${[...(s || "")].filter((c) => COLOURS[c]).map((c) =>
  `<i class="pip" title="${COLOURS[c][0]}" style="background:${COLOURS[c][1]}">${c}</i>`).join("")}</span>`;
const art = (url) => `background-image:linear-gradient(#0e101930 20%,#0e1019f2)${url ? `,url('${esc(url)}')` : ""}`;
const picture = (src, name, under = "", badge = "") =>
  `<button class="pic" data-big="${esc(src)}" data-name="${esc(name)}"><img loading="lazy" src="${esc(src)}" alt="${esc(name)}">${badge}${under}</button>`;

function donut(parts, middle, under) {
  const total = parts.reduce((t, p) => t + p[2], 0);
  let at = 0;
  const slices = parts.map(([, colour, n]) => `${colour} ${at}deg ${at += n / total * 360}deg`);
  return `<div class="donut"><div class="ring" style="background:conic-gradient(${slices})"><span><b>${middle}</b>${under}</span></div>
    <ul>${parts.map(([name, colour, n]) => `<li><i class="dot" style="background:${colour}"></i>${name}<b>${n}</b></li>`).join("")}</ul></div>`;
}

const nav = (links, on) => `<nav class="tabs">${links.map(([href, name, pic]) =>
  `<a href="${href}" ${href === on ? 'aria-current="page"' : ""}>${icon(pic)}${name}</a>`).join("")}</nav>`;
const PAGES = [["#/", "Decks", "decks"], ["#/cards", "Cards", "cards"], ["#/scan", "Scan", "scan"], ["#/build", "Build", "build"]];
const outside = () => /^#\/(join|in|new)\b/.test(location.hash);  // not signed in or connected yet
function drawBar() {
  const at = location.hash, on = PAGES.slice(1).find(([href]) => at.replace(/^#\/(add|sets|trade|wishlist)\b/, "#/cards").startsWith(href)) || PAGES[0], bar = document.getElementById("bar");
  bar.hidden = outside();
  bar.innerHTML = PAGES.map((p) => `<a href="${p[0]}" ${p === on ? 'aria-current="page"' : ""}>${icon(p[2])}${p[1]}</a>`).join("");
}
const tile = (d) => `<a class="art" href="#/deck/${d.id}" style="${art(d.art)}">
  ${d.swaps ? `<span class="chip" title="${d.swaps} swaps saved">${icon("saved")}${d.swaps}</span>` : ""}
  <b>${esc(d.name)}</b><span class="line"><span class="gold">${esc(d.value)}</span>${dots(d.colours)}</span></a>`;

async function brackets() {
  const r = await get("/api/rules");
  const mine = (c) => c.free ? '<span class="have">You have one free</span>'
    : `<span class="soft">${c.decks.length ? `In ${esc(c.decks.join(", "))}` : c.owned ? "You own it" : "Not owned"}</span>`;
  return `<div class="top"><a class="refresh" href="#/" aria-label="All decks">${icon("back")}</a><h1>Brackets</h1>${refresh}</div>
    <div class="panels">${r.brackets.map((b) => `<section class="panel bracket"><b class="b${Math.max(2, b.number)}">${b.number}</b><div><h2>${esc(b.name)}</h2>
      <ul class="rules">${b.rules.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div></section>`).join("")}</div>
    <h2 class="group">Game Changers <span class="soft">${r.changers.length}</span></h2><p class="soft gap">Extra-strong cards. Green = you have one free.</p>
    <div class="cards">${r.changers.map((c) => picture(pictureOf(c.id), c.name, `${esc(c.name.split(" // ")[0])}<br>${mine(c)}`,
      c.fast ? '<span class="badge gc">Fast mana</span>' : "")).join("")}</div>
    <p class="soft gap">From Wizards, ${esc(r.date)}. List updated ${esc(r.updated)}.</p>`;
}

// ---- your collection: the PC searches, the page gets 60 cards at a time
let find = { search: "", colour: "", type: "", show: "", sort: "value", binder: "" }, looked = 0, typing = 0;
const PIPS = { ...COLOURS, C: ["Colourless", "#b8bfcc"], M: ["More than one colour", "conic-gradient(#f5ecca 20%,#64a5f0 0 40%,#96829b 0 60%,#f06e5a 0 80%,#5fc37d 0)"] };
const choose = (key, name, options) => `<select data-find="${key}" aria-label="${name}">${options.map(([v, says]) =>
  `<option value="${v}" ${find[key] === v ? "selected" : ""}>${says}</option>`).join("")}</select>`;
const searchBox = (f, says) => `<label class="find">${icon("search")}<input type="search" data-find="search" value="${esc(f.search)}" placeholder="${says}" aria-label="${says}" autocomplete="off" autocorrect="off" enterkeyhint="search"></label>
  <div class="colours">${Object.entries(PIPS).map(([c, [name, colour]]) => `<button data-colour="${c}" aria-label="${name}" aria-pressed="${f.colour === c}" style="background:${colour}">${c === "M" ? "" : c}</button>`).join("")}</div>`;
const cardsPage = () => { picked = null; return `<div class="top"><h1>My cards</h1><a class="pill" href="#/add">${icon("plus")}Add</a>${refresh}</div>
  <div id="binders" role="group" aria-label="Binders" hidden></div><div id="binderform"></div>
  ${searchBox(find, "Find a card")}
  <div class="choices">${choose("show", "Show", [["", "All cards"], ["spare", "Free cards"], ["decks", "In a deck"]])}${
    choose("type", "Type", [["", "All types"], ...Object.entries(TYPES).filter(([t]) => t !== "Other").map(([t, [name]]) => [t, name])])}${
    choose("sort", "Sort", [["value", "Top value"], ["name", "A to Z"], ["added", "Newest"]])}</div>
  <p class="count" id="found" role="status"></p><p class="count two"><a class="pill" href="#/sets">${icon("chart")}Sets</a><a class="pill" href="#/trade">${icon("swap")}Trade</a><a class="pill" href="#/wishlist">${icon("star")}Wishlist</a><button class="pill" data-pick aria-pressed="false">${icon("binder")}Move</button><button class="pill" id="download" hidden>${icon("down")}Download</button></p><div class="cards" id="mine"></div><button class="plain" id="more" hidden>${icon("down")}Show more</button><section class="panel" id="moving" hidden></section>`; };
let binders = [], picked = null, goal = "";  // picked: the cards you tapped to move, or null when you are not moving; goal: the binder they go to
function drawBinders(all) {
  binders = all;
  const box = document.getElementById("binders"), at = box.scrollLeft;
  box.hidden = all.length < 2 && !all[0]?.count;
  if (!all.some((b) => `${b.id}` === find.binder)) find.binder = "";
  box.innerHTML = `<button class="art new" data-newbinder>${icon("plus")}<b>New</b></button>` + all.map((b) => `<button class="art" data-binder="${b.id}" aria-pressed="${`${b.id}` === find.binder}" style="${art(b.art)}"><b>${esc(b.name)}</b>
    <span class="line"><span>${b.count.toLocaleString("en")}</span><span class="gold">${esc(b.value)}</span></span></button>`).join("");
  box.scrollLeft = at;
  drawForm();
  drawMoving();
}
function drawForm(fresh) {  // the name of a new binder, or of the one you pressed
  const b = binders.find((x) => `${x.id}` === find.binder), box = document.getElementById("binderform");
  box.innerHTML = fresh ? `<form class="panel say" data-of=""><label for="bindername">${icon("binder")}New binder</label><input id="bindername" name="called" maxlength="60" placeholder="Name" autocomplete="off" required><button class="go">${icon("yes")}Make it</button></form>`
    : b ? `<details class="panel"><summary>${icon("edit")}Change this binder</summary><form class="say" data-of="${b.id}"><label for="bindername">Name</label><input id="bindername" name="called" maxlength="60" value="${esc(b.name)}" autocomplete="off" required><button class="go">${icon("yes")}Save the name</button></form>
      ${b.main ? "" : `<button class="plain" data-nobinder="${b.id}">${icon("bin")}Remove the binder</button><p class="soft">Its cards go to ${esc(binders.find((x) => x.main).name)}.</p>`}</details>` : "";
  if (fresh) document.getElementById("bindername").focus();
}
const binderList = (at) => binders.map((b) => `<option value="${b.id}" ${`${b.id}` === `${at}` ? "selected" : ""}>${esc(b.name)}</option>`).join("");
function drawMoving() {
  const box = document.getElementById("moving");
  box.hidden = !picked;
  app.querySelector("[data-pick]").setAttribute("aria-pressed", !!picked);
  for (const x of document.querySelectorAll("#mine .pic")) if (picked) x.setAttribute("aria-pressed", picked.has(+x.dataset.item)); else x.removeAttribute("aria-pressed");
  if (!picked) return;
  box.innerHTML = `<p class="count" role="status">${picked.size ? `<b>${picked.size.toLocaleString("en")}</b> picked` : "Tap the cards to move"}</p>
    <div class="choices"><select id="goal" aria-label="Move to"><option value="">Move to…</option>${binderList(goal)}</select><button class="go" data-move ${picked.size && goal ? "" : "disabled"}>${icon("yes")}Move</button></div>
    <div class="count two"><button class="pill" data-pickall>${icon("cards")}Pick all of these</button><button class="pill" data-pick>${icon("no")}Stop</button></div>`;
}
async function moveCards(items, to) {
  const name = binders.find((b) => `${b.id}` === `${to}`).name, { moved, undo } = await change("binders", 0, { do: "move", items, to: +to });
  picked = null;
  await look();
  toast(moved ? `${moved.toLocaleString("en")} card${moved === 1 ? "" : "s"} moved to ${name}` : `Already in ${name}`, undo.length && "Undo", async () => {
    try { for (const u of undo) await change("binders", 0, { do: "move", ...u }); toast("Undone"); if (location.hash === "#/cards") await look(); } catch (err) { fail(err); }
  });
}
app.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-newbinder], [data-nobinder], [data-pick], [data-pickall], [data-move]");
  if (!b) return;
  if ("newbinder" in b.dataset) return drawForm(true);
  if ("pick" in b.dataset) { picked = picked ? null : new Set(); goal = ""; return drawMoving(); }
  b.disabled = true;
  try {
    if ("move" in b.dataset) return await moveCards([...picked], goal);
    if ("pickall" in b.dataset) { (await get(`/api/collection?${new URLSearchParams({ ...find, ids: 1 })}`)).ids.forEach((i) => picked?.add(i)); return drawMoving(); }
    await change("binders", 0, { do: "delete", id: +b.dataset.nobinder });
    find.binder = "";
    await look();
    toast("Binder removed. You still have all the cards.");
  } catch (err) { b.disabled = false; fail(err); }
});
app.addEventListener("change", (e) => { if (e.target.id === "goal") { goal = e.target.value; drawMoving(); } });
app.addEventListener("submit", async (e) => {
  const id = e.target.dataset.of;
  if (id === undefined) return;
  e.preventDefault();
  const b = e.target.querySelector("button"), name = e.target.elements.called.value;
  b.disabled = true;
  try {
    const made = await change("binders", 0, id ? { do: "rename", id: +id, name } : { do: "new", name });
    if (!id) [find.binder, picked, goal] = ["", picked || new Set(), `${made.id}`];  // now fill it
    await look();
    if (id) toast("Name saved");  // for a new one the bar with Move says what to do
  } catch (err) { b.disabled = false; fail(err); }
});
const ownTile = (c) => {
  const where = c.decks.length ? `In ${c.decks.join(", ")}${c.free ? ` · ${c.free} free` : ""}` : "Free";
  return picture(pictureOf(c.id), c.name, `${esc(c.name.split(" // ")[0])}<br><span class="gold">${esc(c.price)}</span><br><span class="${c.free ? "have" : "soft"}">${esc(where)}</span>`,
    (c.qty > 1 ? `<span class="badge">×${c.qty}</span>` : "") + (c.finish === "nonfoil" ? "" : `<span class="badge gc">${c.finish === "foil" ? "Foil" : "Etched"}</span>`))
    .replace("data-name=", `data-item="${c.item}" data-qty="${c.qty}" data-box="${esc(c.binder)}" data-where="${esc(`${c.set}. ${c.binder ? `Binder: ${c.binder}. ` : ""}${where}`)}" data-name=`);
};
async function look(more) {
  const now = ++looked, box = document.getElementById("mine"), from = more ? box.children.length : 0;
  const r = await get(`/api/collection?${new URLSearchParams({ ...find, from })}`);
  if (now !== looked || !box.isConnected) return;
  if (!more) drawBinders(r.binders);
  const html = r.cards.map(ownTile).join("");
  if (more) box.insertAdjacentHTML("beforeend", html); else box.innerHTML = html;
  drawMoving();
  document.getElementById("found").innerHTML = r.count ? `<b>${r.count.toLocaleString("en")}</b> card${r.count === 1 ? "" : "s"} <span class="gold">${esc(r.value)}</span>` : "No cards found";
  document.getElementById("download").hidden = !r.count;
  document.getElementById("more").hidden = !r.cards.length || box.children.length >= r.lots;
}

async function download(b) {  // the cards you see, as a ManaBox file
  b.disabled = true;
  try {
    const of = app.querySelector("[data-binder][aria-pressed=true] b")?.textContent || "My cards";
    const r = await get(`/api/download?${new URLSearchParams(find)}`), link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([r.csv], { type: "text/csv" }));
    link.download = `${of.replace(/[^\p{L}\p{N} _-]/gu, "_")} ${new Date().toLocaleDateString("sv")}.csv`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    toast(`${r.count.toLocaleString("en")} card${r.count === 1 ? "" : "s"} in the file`);
  } finally { b.disabled = false; }
}

// ---- sets: how much of each one you have, and which cards are missing. It only looks.
const setView = { search: "", sort: "have", show: "missing", some: 60 };
let sets = [], oneSet = { cards: [] };
const setPick = (key, name, options) => `<select data-set="${key}" aria-label="${name}">${options.map(([v, says]) => `<option value="${v}" ${setView[key] === v ? "selected" : ""}>${says}</option>`).join("")}</select>`;
const part = (have, total) => `<span class="part"><i style="width:${have / total * 100}%"></i></span>`;
const percent = (have, total) => have === total ? 100 : Math.min(99, Math.round(have / total * 100));  // 100% is only for all of them
const moreButton = `<button class="plain" data-more hidden>${icon("down")}Show more</button>`;
async function setsPage() {
  sets = await get("/api/sets");
  setView.some = 60;
  return `<div class="top"><a class="refresh" href="#/cards" aria-label="Back">${icon("back")}</a><h1>Sets</h1></div>
    <label class="find">${icon("search")}<input type="search" data-set="search" value="${esc(setView.search)}" placeholder="Find a set" aria-label="Find a set" autocomplete="off" autocorrect="off" enterkeyhint="search"></label>
    <div class="choices gap-top">${setPick("sort", "Sort", [["have", "Most cards"], ["part", "Most complete"], ["date", "Newest"], ["name", "A to Z"]])}</div>
    <p class="count" id="found" role="status"></p><div class="decks" id="sets"></div>${moreButton}`;
}
async function setPage(code) {
  oneSet = await get(`/api/set?${new URLSearchParams({ code })}`);
  setView.some = 60;
  const have = oneSet.cards.filter((c) => c.qty).length, total = oneSet.cards.length;
  return `<div class="top"><a class="refresh" href="#/sets" aria-label="Back">${icon("back")}</a><h1>${esc(oneSet.name || "Set not found")}</h1></div>
    ${total ? `<section class="panel"><p class="count"><b>${percent(have, total)}%</b><br>${have} of ${total} cards</p>${part(have, total)}</section>
    <div class="choices gap-top">${setPick("show", "Show", [["missing", `Missing (${total - have})`], ["have", `I have (${have})`], ["", `All (${total})`]])}</div>` : ""}
    <p class="count" id="found" role="status"></p><div class="cards" id="setcards"></div>${moreButton}`;
}
function drawSets() {
  const list = document.getElementById("sets"), box = list || document.getElementById("setcards"), words = setView.search.toLowerCase().trim();
  if (!box) return;
  const by = { have: (a, b) => b.have - a.have, part: (a, b) => b.have / b.total - a.have / a.total || b.have - a.have, date: (a, b) => b.date.localeCompare(a.date), name: (a, b) => a.name.localeCompare(b.name) }[setView.sort];
  const found = list ? sets.filter((s) => words ? s.code === words || s.name.toLowerCase().includes(words) : s.have).sort(by)
    : oneSet.cards.filter((c) => setView.show === "missing" ? !c.qty : setView.show === "have" ? c.qty : true);
  box.innerHTML = found.slice(0, setView.some).map((x) => list
    ? `<a class="art" href="#/sets/${esc(x.code)}" style="${art(x.art)}"><b>${esc(x.name)}</b><span class="line"><span>${x.have} of ${x.total}</span><span class="gold">${percent(x.have, x.total)}%</span></span>${part(x.have, x.total)}</a>`
    : picture(pictureOf(x.id), x.name, `${esc(x.name.split(" // ")[0])}<br><span class="gold">${esc(x.price)}</span>${x.other ? '<br><span class="have">From another set</span>' : ""}`, x.qty > 1 ? `<span class="badge">×${x.qty}</span>` : "")
      .replace('class="pic"', `class="pic ${x.qty ? "" : "missing"}" ${x.qty ? "" : `data-want="${esc(x.id)}"`} data-where="#${esc(x.number)}. ${x.qty ? `You have ${x.qty}` : x.other ? "You have it from another set" : "Missing"}"`)).join("");
  document.getElementById("found").textContent = found.length ? "" : list ? words ? "No sets found" : "No cards yet" : !oneSet.cards.length ? "" : setView.show === "missing" ? "You have them all!" : "None yet";
  app.querySelector("[data-more]").hidden = found.length <= setView.some;
}
app.addEventListener("input", (e) => {
  const key = e.target.dataset.set;
  if (!key) return;
  [setView[key], setView.some] = [e.target.value, 60];
  drawSets();
});
app.addEventListener("click", (e) => { if (e.target.closest("[data-more]")) { setView.some += 60; drawSets(); } });

// ---- trade check: what you give against what you get. The piles stay on this phone or computer; your collection does not change.
const PILES = { give: "You give", get: "You get" };
const pileOf = () => (location.hash.match(/^#\/trade\/(give|get)$/) || [])[1];
const traded = (side, codes) => kept(`trade-${side}`, codes);
function putInPile(side, id, finish, qty) {
  const start = `${id}.${finish[0]}.`, had = traded(side).find((c) => c.startsWith(start));
  if (had) return traded(side, traded(side).map((c) => c === had ? `${start}${Math.min(999, +c.slice(start.length) + qty)}` : c));
  if (traded(side).length >= 100) throw Error("That is a big trade! 100 different cards is the most.");
  traded(side, [...traded(side), `${start}${qty}`]);
}
async function tradePage() {
  const r = await get(`/api/trade?${new URLSearchParams({ give: traded("give"), get: traded("get") })}`), any = r.give.length || r.get.length;
  const noPrice = [...r.give, ...r.get].filter((c) => !c.price).length;
  const side = (s) => `<section class="panel pile"><h2>${PILES[s]}</h2><p class="gold">${esc(r.worth[s])}</p><div class="cards">${r[s].map((c) =>
    picture(pictureOf(c.id), c.name, `${esc(c.name.split(" // ")[0])}<br>${c.price ? `<span class="gold">${esc(c.price)}</span>` : '<span class="strong">No price</span>'}${c.finish === "nonfoil" ? "" : `<br><span class="soft">${FOILS[c.finish]}</span>`}${c.note ? `<br><span class="soft">${esc(c.note)}</span>` : ""}`, c.qty > 1 ? `<span class="badge">×${c.qty}</span>` : "")
      .replace('class="pic"', `class="pic" data-trade="${s}" data-code="${esc(c.code)}" data-qty="${c.qty}" data-where="${esc(`${c.set}. ${c.note}`)}"`)).join("")}</div>
    <a class="plain" href="#/trade/${s}">${icon("plus")}Add a card</a></section>`;
  return `<div class="top"><a class="refresh" href="#/cards" aria-label="Back">${icon("back")}</a><h1>Trade</h1>${any ? `<button class="pill" data-newtrade>${icon("bin")}Start again</button>` : ""}</div>
    ${any ? `<section class="panel"><p class="count" role="status"><b>${r.fair ? "Fair trade" : r.more === "give" ? "You give more" : "You get more"}</b><br>${esc(r.gap)} ${r.fair ? "apart" : `from ${r.more === "give" ? "them" : "you"} makes it even`}</p>
      <div class="score" aria-hidden="true"><i class="lost" style="width:${r.share * 100}%"></i><i class="won" style="width:${100 - r.share * 100}%"></i></div>
      ${noPrice ? `<p class="strong">${noPrice} card${noPrice === 1 ? " has" : "s have"} no price. Check ${noPrice === 1 ? "it" : "them"} yourself.</p>` : ""}</section>` : ""}
    <div class="piles">${side("give")}${side("get")}</div>`;
}
app.addEventListener("click", (e) => {
  if (!e.target.closest("[data-newtrade]")) return;
  const was = [traded("give"), traded("get")];
  traded("give", []); traded("get", []);
  show(true);
  toast("New trade", "Undo", () => { traded("give", was[0]); traded("get", was[1]); if (location.hash === "#/trade") show(true); });
});

// ---- wishlist: the cards you want, and what they cost
const wishing = () => location.hash === "#/wishlist/add";
async function wishPage() {
  const r = await get("/api/wishes"), n = r.cards.reduce((t, c) => t + c.qty, 0);
  return `<div class="top"><a class="refresh" href="#/cards" aria-label="Back">${icon("back")}</a><h1>Wishlist</h1><a class="pill" href="#/wishlist/add">${icon("plus")}Add</a></div>
    ${n ? `<p class="count"><b>${n}</b> card${n === 1 ? "" : "s"} <span class="gold">${esc(r.total)}</span></p>` : `<div class="empty">${icon("star")}<b>No wishes yet</b><a class="go" href="#/wishlist/add">${icon("plus")}Add a card I want</a></div>`}
    <div class="cards">${r.cards.map((c) => picture(pictureOf(c.id), c.name, `${esc(c.name.split(" // ")[0])}<br><span class="gold">${esc(c.price || "No price")}</span>${c.finish === "nonfoil" ? "" : `<br><span class="soft">${FOILS[c.finish]}</span>`}${c.have ? '<br><span class="have">You have one</span>' : ""}`, c.qty > 1 ? `<span class="badge">×${c.qty}</span>` : "")
      .replace('class="pic"', `class="pic" data-wish="${esc(c.id)}" data-finish="${c.finish}" data-qty="${c.qty}" data-where="${esc(c.set)}"`)).join("")}</div>`;
}

// ---- cards to buy: what Claude would add to a deck that you don't own. The shops don't let apps look for you, so a button opens their own search.
const SHOPS = [["WZRD TCG", "https://wzrd.co.za/search?q="], ["Big Bang Shop", "https://bigbangshop.co.za/search?q="]];
const shops = (name) => SHOPS.map(([shop, url]) => `<a class="plain" href="${url}${encodeURIComponent(name.split(" // ")[0])}" target="_blank" rel="noopener noreferrer">${icon("search")}Look at ${shop}</a>`).join("");
const buyLink = (d) => d.buy.length ? `<a class="plain see" href="#/deck/${d.id}/buy">${icon("star")}${d.buy.length} card${d.buy.length === 1 ? "" : "s"} worth buying</a>` : "";
const buyPage = (d) => { const left = d.buy.filter((c) => !c.wished);
  return `<div class="top"><a class="refresh" href="#/deck/${d.id}" aria-label="Back">${icon("back")}</a><h1>Worth buying</h1><a class="pill" href="#/wishlist">${icon("star")}Wishlist</a></div>
    <p class="soft gap">${d.buy.length ? `You don't own these. They would help ${esc(d.name)}. Tap one to see why.` : "Nothing to buy for this deck."}</p>
    ${left.length ? `<button class="go" data-wishall="${esc(left.map((c) => c.id).join(" "))}">${icon("star")}Put ${left.length === 1 ? "it" : `all ${left.length}`} on my wishlist</button>` : ""}
    <div class="cards gap-top">${d.buy.map((c) => picture(pictureOf(c.id), c.name, `${esc(c.name.split(" // ")[0])}<br><span class="gold">${esc(c.price || "No price")}</span>${c.wished ? '<br><span class="have">On my wishlist</span>' : ""}`)
      .replace('class="pic"', `class="pic" data-want="${esc(c.id)}" data-reason="${esc(c.why)}" ${c.wished ? "data-wished" : ""}`)).join("")}</div>`; };
app.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-wishall]");
  if (!b) return;
  b.disabled = true;
  const ids = b.dataset.wishall.split(" ");
  try {
    for (const id of ids) await change("wish", 0, { do: "add", id, qty: 1 });
    toast(`${ids.length} card${ids.length === 1 ? "" : "s"} on your wishlist`);
  } catch (err) { fail(err); }
  if (b.isConnected) show(true);  // also after a fault: some may be on the list already
});

// ---- what can I build: pick a commander you own, the PC builds from your free cards. Nothing is saved until you press Save.
const pick = { search: "", colour: "" };
let leaders = [], idea = { of: "" }, built = null, building = 0;
const onBuild = () => location.hash.startsWith("#/build");
const whose = (c) => `<span class="${c.free ? "have" : "soft"}">${c.free ? "Free" : esc(`In ${c.decks.join(", ")}`)}</span>`;
async function leadersPage() {
  leaders = await get("/api/commanders");
  return `<div class="top"><h1>What can I build?</h1>${refresh}</div><p class="soft gap">Pick a commander you own.</p>${searchBox(pick, "Find a commander")}
    <p class="soft gap" id="found" role="status"></p><div class="cards" id="leaders"></div>`;
}
function drawLeaders() {
  const words = pick.search.toLowerCase().split(/\s+/), c = pick.colour;
  const some = leaders.filter((x) => words.every((w) => x.name.toLowerCase().includes(w)) && (!c || (c === "M" ? x.colours.length > 1 : c === "C" ? !x.colours : x.colours === c)));
  document.getElementById("found").textContent = some.length ? `${some.length} commander${some.length === 1 ? "" : "s"}` : "No commanders found";
  document.getElementById("leaders").innerHTML = some.map((x) => `<a class="pic" href="#/build/${encodeURIComponent(x.name)}"><img loading="lazy" src="${pictureOf(x.id)}" alt="">${esc(x.name.split(" // ")[0])}<br>${whose(x)}</a>`).join("");
}
const seek = () => onBuild() ? drawLeaders() : look().catch(fail);

const askBuild = (what, more) => get("/api/build/0", { method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ do: what, commander: idea.of, style: idea.style, seed: idea.seed, weaker: idea.weaker, picks: idea.quick ? null : idea.picks, ...more }) });
function ideaPage(name) {
  if (idea.of !== name) [idea, built] = [{ of: name, style: "balanced", seed: 0, weaker: false, name: name.split(/,| \/\/ /)[0] }, null];
  return `<div id="idea"><div class="top"><h1>${esc(name)}</h1></div><p class="busy">Building from your free cards…</p></div>`;
}
async function loadIdea() {
  const now = ++building, box = document.getElementById("idea");
  const r = await askBuild("look");
  if (now !== building || !box.isConnected) return;
  const job = r.job || {}, claude = !!idea.picks && !idea.quick;
  if (job.cards && !idea.picks) { idea.picks = { cards: job.cards, lands: job.lands, land_count: job.land_count }; if (!idea.quick) return loadIdea(); }
  built = r;
  box.innerHTML = `<header class="art hero" style="${art(r.art)}"><a class="back" href="#/build" aria-label="All commanders">${icon("back")}</a>${refresh}<h1>${esc(r.name)}</h1>
    <span class="line"><span class="gold">${esc(r.value)}</span>${dots(r.colours)}</span></header>
    <section class="panel idea">${job.waiting ? waiting(job.note, "build") : job.busy ? `<p class="busy" data-step="build">${esc(job.step)}…</p><p class="soft">About 7 minutes. You can look around.</p>`
      : claude ? `<p class="count"><span class="chip">${icon("star")}Built by Claude</span></p><p>${esc(job.plan || "")}</p><button class="plain" data-build="ask">${icon("refresh")}Build it again</button>`
      : `${job.error ? `<p class="strong">${esc(job.error)}</p>` : ""}${idea.picks ? `<button class="go" data-build="claude">${icon("star")}Show Claude's deck</button>`
        : r.pc ? `<button class="go" data-build="ask">${icon("star")}Let Claude build it</button><p class="soft">Reads all your free cards. Below is a quick try.</p>` : ""}`}
    <p class="count"><b>${r.total} of 100</b><br>your free cards, plus basic lands</p><div class="score"><i class="won" style="width:${r.total}%"></i></div>
    ${r.style.length ? `<p class="count">${r.style.map((t) => `<span class="chip">${esc(t)}</span>`).join(" ")}</p>` : ""}
    ${r.few.length && !claude ? `<p class="soft">Not many: ${esc(r.few.join(", "))}</p>` : ""}
    ${r.free ? "" : `<p class="soft">Your ${esc(r.name)} is in ${esc(r.decks.join(", "))}.</p>`}
    ${r.complete ? "" : idea.weaker ? '<p class="strong">You need more free cards for this one.</p>' : `<button class="go" data-build="weaker">${icon("cards")}Fill up with weaker cards</button>`}
    <div class="choices two"><select data-style aria-label="How strong">${[["casual", "Casual"], ["balanced", "Balanced"], ["high", "High power"]].map(([v, says]) =>
      `<option value="${v}" ${idea.style === v ? "selected" : ""}>${says}</option>`).join("")}</select><button data-build="${claude ? "quick" : "mix"}">${icon("swap")}${claude ? "Quick try" : "Another mix"}</button></div>
    ${r.complete ? `<form id="keep"><label class="find">${icon("edit")}<input name="title" maxlength="60" value="${esc(idea.name)}" aria-label="Name of the deck" autocomplete="off" required></label><button class="go">${icon("saved")}Save as a new deck</button></form>
      <p class="soft">Nothing is saved until you press Save.</p>` : ""}</section>
    ${r.groups.map((g) => `<h2>${esc(g.name)} (${g.count})</h2><div class="cards">${g.cards.map((c) => picture(pictureOf(c.id), c.name, `<span class="soft">${esc(c.price)}</span>`,
      c.qty > 1 ? `<span class="badge">×${c.qty}</span>` : "").replace("data-name=", `data-where="${esc(c.why)}" data-name=`)).join("")}</div>`).join("")}`;
  pollIdea();
}
async function pollIdea() {  // Claude is building: look now and then how far it is
  clearTimeout(timer);
  const of = idea.of, style = idea.style, was = built?.job;
  if (!was?.busy || !document.getElementById("idea")) return;
  const job = (await get("/api/jobs/0").catch(() => ({ [`build:${style}:${of}`]: was })))[`build:${style}:${of}`];
  if (!document.getElementById("idea") || idea.of !== of || idea.style !== style || built?.job !== was) return;
  if (!job?.busy || job.waiting !== was.waiting || job.note !== was.note) return again().then(() => job?.cards && toast("Claude's deck is ready"));
  was.step = job.step;
  document.querySelectorAll('[data-step="build"]').forEach((p) => { p.textContent = `${job.step}…`; });
  timer = setTimeout(pollIdea, ONLINE ? 10000 : 2500);
}
const again = () => { document.getElementById("idea").setAttribute("aria-busy", "true"); return loadIdea().catch(fail).finally(() => document.getElementById("idea")?.removeAttribute("aria-busy")); };

// ---- scanning: the camera only works on a secure page, so the scanner lives on GitHub Pages. It sends its list back in the address,
// after the #, which browsers never send to a website. A card is "id.finish.moment"; it stays here until you add it or throw it away.
const SCANNER = ONLINE ? `${location.origin}/scanner/` : "https://jlelectroterra1-jpg.github.io/card-scanner/";
const kept = (name, value) => { if (value !== undefined) localStorage.setItem(name, JSON.stringify(value)); return JSON.parse(localStorage.getItem(name) || "[]"); };
const askScan = (what, cards) => get("/api/scan/0", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ do: what, cards }) });
const moment = (c) => c.split(".")[2];

function takeScans() {
  const sent = (location.hash.match(/^#\/scan\/(.+)/) || [])[1];
  if (!sent) return;
  const checking = localStorage.getItem("checking"), pile = checking ? "checked" : "scans";  // you came from Check my deck: these cards are for that
  const cards = sent.split(",").filter((c) => /^[0-9a-f-]{36}\.[nfe]\.[0-9a-z]{1,12}$/.test(c)), have = new Set(kept(pile).map(moment));
  kept(pile, [...kept(pile), ...cards.filter((c) => !have.has(moment(c)))]);
  if (cards.length) kept("lastscan", moment(cards[cards.length - 1]));
  history.replaceState(null, "", checking ? `#/deck/${checking}/check` : "#/scan");
}
const camera = () => { const last = localStorage.getItem("lastscan"); return esc(`${SCANNER}#pc=${location.origin}${last ? `&done=${JSON.parse(last)}` : ""}`); };

const HAVE = { new: ["New", "chip"], spare: ["You have it", "chip old"], deck: ["Only in a deck", "chip"] };
async function scan() {
  localStorage.removeItem("checking");
  const cards = kept("scans").length ? (await askScan("look", kept("scans"))).cards : [], known = cards.filter((c) => c.name), spare = known.filter((c) => c.have === "spare").length;
  const code = (c) => `${c.id}.${c.finish[0]}.${c.key}`, n = known.length;
  kept("scans", cards.map(code));
  return `<div class="top"><h1>Scan</h1>${refresh}</div>
    ${cards.length ? `<h2 class="group">${n} card${n === 1 ? "" : "s"} to add</h2>
      ${spare ? `<p class="gap"><button class="pill" data-scan="spare">${icon("no")}Take out the ${spare} I have</button></p>` : ""}
      <div class="cards">${cards.map((c) => `<div class="scanned">${c.name ? picture(pictureOf(c.id), c.name, `${esc(c.name.split(" // ")[0])}<br><span class="soft">${esc(c.set)}</span> ${esc(c.price)}`,
        c.finish === "nonfoil" ? "" : `<span class="badge gc">${c.finish === "foil" ? "Foil" : "Etched"}</span>`) : `<p class="soft">${ONLINE ? "This card is too new. Try again later." : "This PC does not know this card yet. Get the new prices first (on the Decks page)."}</p>`}
        ${c.name ? `<span class="${HAVE[c.have][1]}">${HAVE[c.have][0]}</span>` : ""}<button class="plain" data-scan="out" data-card="${esc(code(c))}">${icon("no")}Take out</button></div>`).join("")}</div>
      <button class="go sticky" data-scan="add" ${n ? "" : "disabled"}>${icon("yes")}Add ${n} to my collection</button>
      <a class="plain" href="${camera()}">${icon("scan")}Scan more</a>`
    : `<div class="empty">${icon("scan")}<b>Scan cards with your phone</b><ol class="rules steps"><li>Press Open camera</li><li>Hold each card in the box</li><li>Press Send to my ${ONLINE ? "cards" : "PC"}</li></ol>
      <a class="go" href="${camera()}">${icon("scan")}Open camera</a>${["localhost", "127.0.0.1"].includes(location.hostname)
        ? `<a class="pill" href="#/phone">${icon("phone")}On my phone</a>` : ""}</div>`}`;
}

// ---- check my deck: scan the real deck again, see what differs, and change only what you tick
async function checkPage(d) {
  if (localStorage.getItem("checking") !== String(d.id)) { localStorage.setItem("checking", d.id); kept("checked", []); }  // another deck's scans are not this one's
  const back = `<div class="top"><a class="refresh" href="#/deck/${d.id}/cards" aria-label="Back">${icon("back")}</a><h1>Check ${esc(d.name)}</h1></div>`, scans = kept("checked");
  if (!scans.length) return `${back}<div class="empty">${icon("scan")}<b>Scan the whole deck</b><ol class="rules steps"><li>Press Open camera</li><li>Scan every card</li><li>Press Send to my ${ONLINE ? "cards" : "PC"}</li></ol>
    <a class="go" href="${camera()}">${icon("scan")}Open camera</a><p class="soft">Nothing changes until you say so.</p></div>`;
  const r = await post("check", { do: "look", cards: scans }), kind = (c) => !c.have ? "in" : !c.now ? "gone" : "count";
  const row = (c) => `<div class="scanned differs"><label>${picture(pictureOf(c.id), c.name)}<span><input type="checkbox" data-differs='${esc(JSON.stringify({ name: c.name, have: c.have, now: c.now }))}' ${c.now > c.have ? "checked" : ""}>
    ${{ in: "Put in", gone: "Take out", count: `${c.have} → ${c.now}` }[kind(c)]}</span></label>${esc(c.name.split(" // ")[0])}
    ${c.decks.length ? `<select aria-label="Where ${esc(c.name)} came from"><option value="">Where is it from?</option>${c.decks.map(([id, name]) => `<option value="${id}">From ${esc(name)}</option>`).join("")}<option value="0">Another copy</option></select>` : ""}</div>`;
  const group = (title, says, of) => { const some = r.changes.filter((c) => kind(c) === of); return some.length ? `<h2 class="group">${title} (${some.length})</h2>${says ? `<p class="soft gap">${says}</p>` : ""}<div class="cards">${some.map(row).join("")}</div>` : ""; };
  return `${back}<p class="count"><b class="have">${r.matched} cards match</b></p>
    ${r.unseen.length ? `<p class="soft gap">Not scanned: ${esc(r.unseen.join(", "))}. It stays.</p>` : ""}${r.unknown ? `<p class="strong gap">${r.unknown} scanned card${r.unknown === 1 ? " is" : "s are"} too new to know.</p>` : ""}
    ${r.changes.length ? "" : `<div class="empty">${icon("yes")}<b>The app has it right</b></div>`}
    ${group("Only in your real deck", "", "in")}${group("Another number", "", "count")}${group("Only in the app", "Tick the ones you really took out.", "gone")}
    ${r.changes.length ? `<label class="tick"><input type="checkbox" id="checkown" checked> New cards join my collection</label><button class="go sticky" data-check="save">${icon("yes")}Change the deck</button>` : ""}
    <a class="plain" href="${camera()}">${icon("scan")}Scan more</a><button class="plain quiet" data-check="again">${icon("no")}Throw this scan away</button>`;
}
async function pressCheck(b) {
  const id = deckId(), name = document.title;
  if (b.dataset.check === "again") { kept("checked", []); return show(true); }
  const changes = [...app.querySelectorAll("[data-differs]:checked")].map((x) => {
    const from = x.closest(".differs").querySelector("select");
    if (from && !from.value) { from.focus(); throw Error("Say where each card is from first."); }
    return { ...JSON.parse(x.dataset.differs), from_deck: +from?.value || null };
  });
  if (!changes.length) throw Error("Tick at least one card, or go back.");
  const { undo } = await post("check", { do: "save", cards: kept("checked"), changes, own: document.getElementById("checkown").checked });
  kept("checked", []);
  localStorage.removeItem("checking");
  location.replace(`#/deck/${id}/cards`);
  toast(`${name.replace("Check ", "")} is updated`, "Undo", () => change("undo", id, { undo }).then(() => { toast("Undone"); if (id === deckId()) return show(true); }).catch(fail));
}

// ---- print: a Word file with every card at its real size, made here (print.js); or the list as text
const BASIC = /^(Snow-Covered )?(Plains|Island|Swamp|Mountain|Forest|Wastes)$/, LEAD = (g) => g.name === "Commander";
const papers = { lead: true, lands: true, backs: false, gap: 3, lines: "outline", tokens: "too" };
// one of each token and emblem; its picture's address holds the id that print.js needs
const tokenCards = (d) => (d.tokens || []).filter((t) => t.image).map((t) => ({ id: t.image.match(/([0-9a-f-]{36})\.jpg/)[1], name: t.name, qty: 1 }));
const toPrint = (d) => { const extra = papers.tokens ? tokenCards(d) : []; return papers.tokens === "only" && extra.length ? extra : [...deckCards(d), ...extra]; };
const deckCards = (d) => d.groups.filter((g) => !["Companion", "Sideboard", "Maybe"].includes(g.name) && (papers.lead || !LEAD(g))).flatMap((g) => g.cards).filter((c) => papers.lands || !BASIC.test(c.name));
let printed = null, file2 = "";
const printPage = (d) => { printed = d;
  const tick = (key, says) => `<label class="tick"><input type="checkbox" data-paper="${key}" ${papers[key] ? "checked" : ""}> ${says}</label>`;
  const pick = (key, name, of) => `<select data-paper="${key}" aria-label="${name}">${of.map(([v, says]) => `<option value="${v}" ${papers[key] === v ? "selected" : ""}>${says}</option>`).join("")}</select>`;
  return `<div class="top"><a class="refresh" href="#/deck/${d.id}/cards" aria-label="Back">${icon("back")}</a><h1>Print ${esc(d.name)}</h1></div>
    <section class="panel say papers">${tick("lead", "Commander")}${tick("lands", "Basic lands")}${tick("backs", "Backs of double cards")}
      <div class="choices">${pick("gap", "Space between cards", [[3, "3 mm apart"], [2, "2 mm apart"], [0, "No space"]])}${pick("lines", "Cutting lines", [["outline", "Cutting lines"], ["corners", "Corner marks"], ["", "No lines"]])}</div>
      ${d.tokens?.length ? `<div class="choices">${pick("tokens", "Tokens and emblems", [["too", "Cards and tokens"], ["only", "Only the tokens"], ["", "No tokens"]])}</div>` : d.tokens ? "" : '<p class="soft">Couldn\'t look up the tokens just now.</p>'}
      <p class="count" id="sheets"></p><section id="made" role="status"><button class="go" data-print="make">${icon("print")}Make the Word file</button></section>
      <p class="soft">Real card size, 9 on an A4 page. To play with yourself, not to sell.</p></section>
    <button class="plain" data-print="copy">${icon("copy")}Copy the card list</button>`; };
function drawSheets() {
  const n = toPrint(printed).reduce((t, c) => t + c.qty, 0), p = Math.ceil(n / 9);
  document.getElementById("sheets").innerHTML = `<b>${n} cards</b><br>${p} page${p === 1 ? "" : "s"}${papers.backs ? ", plus the backs" : ""}`;
}
app.addEventListener("change", (e) => {
  const key = e.target.dataset.paper;
  if (!key) return;
  papers[key] = e.target.type === "checkbox" ? e.target.checked : key === "gap" ? +e.target.value : e.target.value;
  document.getElementById("made").innerHTML = `<button class="go" data-print="make">${icon("print")}Make the Word file</button>`;  // the file made before is another one
  drawSheets();
});
async function pressPrint(b) {
  const d = printed, box = document.getElementById("made");
  if (b.dataset.print === "copy") {
    await navigator.clipboard.writeText(d.groups.filter((g) => g.name !== "Maybe").flatMap((g) => g.cards.map((c) => `${c.qty} ${c.name}`)).join("\n"));
    b.disabled = false;
    return toast("Copied. Paste it anywhere.");
  }
  const all = app.querySelectorAll("[data-paper]"), some = toPrint(d);
  if (!some.length) throw Error("Nothing to print.");
  all.forEach((x) => { x.disabled = true; });
  box.innerHTML = '<p class="busy">Getting the pictures…</p>';
  try {
    const { make } = await import("/print.js");
    const r = await make(some, papers, (n, of) => { if (box.isConnected) box.innerHTML = `<p class="busy">Getting the pictures…</p><div class="score"><i class="won" style="width:${n / of * 100}%"></i></div>`; });
    if (!box.isConnected) return;
    URL.revokeObjectURL(file2);
    file2 = URL.createObjectURL(r.file);
    box.innerHTML = `${r.missing.length ? `<p class="strong">No picture for: ${esc(r.missing.join(", "))}</p>` : ""}
      <a class="go" href="${file2}" download="${esc(d.name.replace(/[^\p{L}\p{N} _-]/gu, "_"))}.docx">${icon("down")}Save the Word file</a><p><b>Print at 100% on A4.</b> Never "Fit to page".</p>`;
  } catch (err) { if (box.isConnected) box.innerHTML = `<button class="go" data-print="make">${icon("print")}Make the Word file</button>`; throw err;
  } finally { all.forEach((x) => { x.disabled = false; }); }
}

async function pressScan(b) {
  const mine = kept("scans"), what = b.dataset.scan;
  if (what === "add") {
    const { added } = await askScan("add", mine);
    kept("scans", []);
    await show(true);
    return toast(`${added} card${added === 1 ? "" : "s"} added to your collection`);
  }
  const drop = what === "out" ? [b.dataset.card] : (await askScan("look", mine)).cards.filter((c) => c.have === "spare").map((c) => `${c.id}.${c.finish[0]}.${c.key}`);
  kept("scans", mine.filter((c) => !drop.includes(c)));
  await show(true);
}

// ---- adding cards by name (to your collection, or to the deck in the address), and changing what you have
let hits = [], hunted = 0, hunting = "", chosen = null, file = "";
const change = (what, id, body) => get(`/api/${what}/${id}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const outOf = () => decodeURIComponent((location.hash.match(/^#\/deck\/\d+\/add\/(.+)/) || [])[1] || "");  // the card that makes room
const addPage = (deck) => `<div class="top"><a class="refresh" href="${deck ? `#/deck/${deckId()}/cards` : pileOf() ? "#/trade" : wishing() ? "#/wishlist" : "#/cards"}" aria-label="Back">${icon("back")}</a><h1>${outOf() ? `Swap ${esc(outOf())} for` : deck ? `Add to ${esc(deck)}` : PILES[pileOf()] || (wishing() ? "I want" : "Add cards")}</h1></div>
  <label class="find">${icon("search")}<input type="search" id="hunt" value="${esc(hunting)}" placeholder="${outOf() ? "Find a card" : "Type a card name"}" aria-label="Type a card name" autocomplete="off" autocorrect="off" enterkeyhint="search"></label>
  <p class="count" id="found" role="status"></p><div class="cards" id="hits"></div>${outOf() ? `<button class="plain" id="morehits" hidden>${icon("down")}Show more</button>` : ""}
  ${deck || pileOf() || wishing() ? "" : `<div id="ways"><a class="plain" href="#/scan">${icon("scan")}Scan them</a>
    <label class="plain">${icon("down")}From ManaBox (CSV file)<input type="file" id="file" accept=".csv,text/csv" hidden></label><div id="filed"></div></div>`}`;
let shownLots = 0;
async function huntMine(more) {  // for a swap: your own free cards that fit the deck come first, then the other cards you typed
  const now = ++hunted, words = hunting.trim(), box = document.getElementById("hits"), from = more ? shownLots : 0;
  const r = await get(`/api/collection?${new URLSearchParams({ fits: deckId(), search: words, from })}`);
  if (now !== hunted || !box.isConnected) return;
  shownLots = from + r.cards.length;
  if (!more) hits = [];
  const put = (cards) => { for (const c of cards) if (!hits.some((h) => h.name === c.name)) hits.push(c); box.innerHTML = hits.map(hitTile).join(""); };
  put(r.cards.map((x) => ({ name: x.name, id: x.id, mine: x.price || "Yours" })));
  document.getElementById("found").innerHTML = r.count ? `<b>${r.count.toLocaleString("en")}</b> free card${r.count === 1 ? "" : "s"} of yours` : "No free card of yours fits";
  document.getElementById("morehits").hidden = shownLots >= r.lots;
  if (words.length < 2 || shownLots < r.lots) return;  // the other cards come after the last one of yours
  const others = await get(`/api/find?${new URLSearchParams({ search: words })}`);
  if (now === hunted && box.isConnected) put(others);
}
const hitTile = (c, i) => picture(pictureOf(c.id), c.name, `${esc(c.name.split(" // ")[0])}<br><span class="${c.mine || c.free ? "have" : "soft"}">${esc(c.mine || (c.owned ? `You have ${c.owned}${c.free ? `, ${c.free} free` : ""}` : "Not owned"))}</span>`)
  .replace("data-name=", `data-hit="${i}" data-name=`);
async function hunt() {
  if (outOf()) return huntMine();
  const now = ++hunted, words = hunting.trim(), box = document.getElementById("hits");
  const found = words.length > 1 ? await get(`/api/find?${new URLSearchParams({ search: words })}`) : [];
  if (now !== hunted || !box.isConnected) return;
  hits = found;
  document.getElementById("found").textContent = words.length > 1 && !hits.length ? "No cards found" : "";
  document.getElementById("ways")?.toggleAttribute("hidden", !!hits.length);
  box.innerHTML = hits.map(hitTile).join("");
}
const FOILS = { nonfoil: "Normal", foil: "Foil", etched: "Etched" };
const editBox = (html) => { document.getElementById("edit").innerHTML = html; };
const editButton = (what, pic, text, style = "plain") => `<button class="${style}" data-edit="${what}">${icon(pic)}${text}</button>`;
async function pickCard(c) {
  chosen = { ...c, qty: 1 };
  enlarge(pictureOf(c.id), c.name);
  if (outOf()) {
    big.querySelector("p").innerHTML = `<span class="soft">Take out ${esc(outOf())}, put in</span><br><b class="have">${esc(c.name)}</b>`;
    return editBox(editButton("switch", "yes", "Swap them", "go"));
  }
  if (deckId()) return editBox(editButton("in", "plus", "Add to the deck", "go") + (c.lead ? editButton("lead", "star", "Make it the commander") : ""));
  editBox('<p class="busy">Looking up the versions…</p>');
  const all = await get(`/api/versions?${new URLSearchParams({ name: c.name })}`);
  if (chosen?.name !== c.name || !big.open) return;
  chosen.all = all;
  editBox(`<div class="choices"><select id="version" aria-label="Which version">${all.map((v, i) => `<option value="${i}">${esc(v.set)} ${esc(v.name)}${v.have.length ? " (yours)" : ""}</option>`).join("")}</select></div>
    <div class="choices"><select id="foil" aria-label="Normal or foil"></select></div>${stepper(1)}${pileOf() ? editButton("trade", "yes", PILES[pileOf()], "go") : wishing() ? editButton("wish", "star", "Add to my wishlist", "go") : editButton("own", "yes", "Add to my cards", "go")}`);
  if (pileOf() === "give") document.getElementById("version").value = Math.max(0, all.findIndex((v) => v.have.length));  // the one you have
  drawVersion();
}
const stepper = (n) => `<div class="stepper"><button data-edit="less" aria-label="One less">${icon("minus")}</button><b id="qty" role="status">${n}</b><button data-edit="more" aria-label="One more">${icon("plus")}</button></div>`;
function drawVersion() {
  const v = chosen.all[document.getElementById("version").value], foil = document.getElementById("foil");
  big.querySelector("img").src = pictureOf(v.id);
  foil.innerHTML = v.finishes.map(([f, price]) => `<option value="${f}">${FOILS[f]} ${esc(price)}</option>`).join("");
  if (pileOf() === "give" && v.finishes.some(([f]) => f === v.have[0])) foil.value = v.have[0];
}
function editBar(card) {  // under a card you have, or one in a deck
  chosen = null;
  if (card.trade) {
    chosen = { trade: card.trade, code: card.code, was: +card.qty, qty: +card.qty };
    editBox(`${stepper(card.qty)}<button class="go" data-edit="set" disabled>${icon("yes")}Save</button>${editButton("untrade", "no", "Take out of the trade")}`);
  } else if (card.want) {
    chosen = { id: card.want, name: card.name, qty: 1 };
    editBox((card.reason ? `<p>${esc(card.reason)}</p>` : "") + ("wished" in card ? "" : editButton("wish", "star", "Add to my wishlist", "go")) + shops(card.name));
  } else if (card.wish) {
    chosen = { wish: { id: card.wish, finish: card.finish }, name: card.name, was: +card.qty, qty: +card.qty };
    editBox(`${stepper(card.qty)}<button class="go" data-edit="set" disabled>${icon("yes")}Save</button>${shops(card.name)}${editButton("wishtrade", "swap", "Put in my trade")}${editButton("unwish", "no", "Take off the list")}`);
  } else if (card.item) {
    chosen = { item: +card.item, was: +card.qty, qty: +card.qty, name: card.name };
    editBox(`<p class="soft">How many do you have?</p>${stepper(card.qty)}<button class="go" data-edit="set" disabled>${icon("yes")}Save</button>${card.box ? `<div class="choices"><select id="box" aria-label="Binder">${binderList(binders.find((b) => b.name === card.box)?.id)}</select></div>` : ""}`);
  } else if (card.in) {
    chosen = { id: card.in, name: card.name };
    editBox((cuts.has(card.name) ? editButton("mine", "cards", "Swap with my own card") : "") + ("lead" in card ? editButton("lead", "star", "Make it the commander") : "") + editButton("out", "no", "Take out of the deck"));
  }
}
async function pressEdit(b) {
  if (!b) return;
  const what = b.dataset.edit, c = chosen;
  if (what === "less" || what === "more") {
    c.qty = Math.min(999, Math.max(c.item ? 0 : 1, c.qty + (what === "more" ? 1 : -1)));
    document.getElementById("qty").textContent = c.qty;
    const save = big.querySelector("[data-edit=set]");
    if (save) save.disabled = c.qty === c.was;
    return;
  }
  if (what === "mine") {
    hunting = "";
    location.hash = `#/deck/${deckId()}/add/${encodeURIComponent(c.name)}`;
    return;
  }
  big.querySelector("#swap > .strong")?.remove();  // what went wrong last time
  b.disabled = true;
  try {
    if (what === "switch") return await makeSwaps([{ cut: outOf(), add: c.name }], true);
    if (what === "trade") {
      putInPile(pileOf(), c.all[document.getElementById("version").value].id, document.getElementById("foil").value, c.qty);
      big.close();
      hunting = "";
      location.hash = "#/trade";
      return;
    }
    if (what === "wish") {
      const v = c.all?.[document.getElementById("version").value];
      await change("wish", 0, { do: "add", id: v?.id || c.id, finish: v && document.getElementById("foil").value, qty: c.qty });
      big.close();
      toast(`${c.name} is on your wishlist`);
      if (v) { hunting = ""; location.hash = "#/wishlist"; } else if (location.hash.endsWith("/buy")) await show(true);
      return;
    }
    if (what === "wishtrade") {
      putInPile("get", c.wish.id, c.wish.finish, c.qty);
      big.close();
      location.hash = "#/trade";
      return;
    }
    if (c.wish) {
      const qty = what === "unwish" ? 0 : c.qty;
      await change("wish", 0, { do: "set", ...c.wish, was: c.was, qty });
      big.close();
      await show(true);
      if (!qty) toast(`${c.name} is off the list`, "Undo", () => change("wish", 0, { do: "add", ...c.wish, qty: c.was }).then(() => location.hash === "#/wishlist" && show(true)).catch(fail));
      return;
    }
    if (c.trade) {
      traded(c.trade, traded(c.trade).flatMap((x) => x !== c.code ? [x] : what === "untrade" ? [] : [x.replace(/\d+$/, c.qty)]));
      big.close();
      return show(true);
    }
    if (what === "own") {
      const v = c.all[document.getElementById("version").value];
      await change("cards", 0, { do: "add", id: v.id, finish: document.getElementById("foil").value, qty: c.qty });
      big.close();
      toast(`Added ${c.qty > 1 ? `${c.qty} × ` : ""}${c.name}`);
      return hunt();
    }
    if (what === "set") {
      await change("cards", 0, { do: "set", item: c.item, was: c.was, qty: c.qty });
      big.close();
      toast(c.qty ? `You have ${c.qty} × ${c.name}` : `${c.name} is out of your collection`);
      return look();
    }
    const id = deckId(), { undo } = await change("decks", id, { do: what === "in" ? "add" : what, id: c.id, name: c.name });
    big.close();
    const redo = () => document.getElementById("hits") ? hunt() : show(true);
    if (id === deckId()) await redo();
    toast(what === "out" ? `${c.name} is out` : what === "lead" ? `${c.name} leads the deck` : `${c.name} is in the deck`, "Undo", () =>
      change("decks", id, { do: "undo", undo }).then(() => { toast("Undone"); if (id === deckId()) return redo(); }).catch(fail));
  } finally { b.disabled = false; }
}
const newDeckPage = () => `<div class="top"><a class="refresh" href="#/" aria-label="All decks">${icon("back")}</a><h1>New deck</h1></div>
  <form id="newdeck" class="panel say"><label for="deckname">${icon("edit")}Name</label><input id="deckname" name="called" maxlength="60" autocomplete="off" required>
    <label for="list">${icon("cards")}Card list</label><textarea id="list" name="list" rows="7" placeholder="1 Sol Ring&#10;1 Command Tower&#10;10 Forest"></textarea><p class="soft">Paste a list, or leave it empty.</p>
    <label class="tick"><input type="checkbox" name="own" checked> I have these cards</label><p class="soft">New ones join your collection.</p>
    <button class="go">${icon("yes")}Make the deck</button></form>`;
app.addEventListener("submit", async (e) => {
  if (e.target.id !== "newdeck") return;
  e.preventDefault();
  const b = e.target.querySelector("button"), f = e.target.elements;
  b.disabled = true;
  try {
    const { deck, unknown } = await change("decks", 0, { do: "new", name: f.called.value, list: f.list.value, own: f.own.checked });
    location.replace(f.list.value.trim() ? `#/deck/${deck}/cards` : `#/deck/${deck}/add`);
    toast(unknown.length ? `Not found: ${unknown.join(", ")}` : "Deck made");
  } catch (err) { b.disabled = false; fail(err); }
});
app.addEventListener("input", (e) => {
  if (e.target.id !== "hunt") return;
  hunting = e.target.value;
  clearTimeout(typing);
  typing = setTimeout(() => document.getElementById("hits") && hunt().catch(fail), 250);
});
big.addEventListener("change", (e) => {
  if (e.target.id === "version") drawVersion();
  if (e.target.id === "box") { big.close(); moveCards([chosen.item], e.target.value).catch(fail); }
});
app.addEventListener("change", async (e) => {  // a ManaBox file: say what is in it first
  if (e.target.id !== "file" || !e.target.files[0]) return;
  const box = document.getElementById("filed");
  try {
    file = await e.target.files[0].text();
    e.target.value = "";
    box.innerHTML = '<p class="busy">Reading the file…</p>';
    const r = await change("cards", 0, { do: "look", text: file });
    box.innerHTML = `<section class="panel"><p class="count"><b>${r.cards.toLocaleString("en")} cards</b></p>${r.before ? '<p class="strong">You added this file before. Adding it again counts them twice.</p>' : ""}
      ${r.unknown.length ? `<p class="soft">Not found: ${esc(r.unknown.join(", "))}</p>` : ""}<button class="go" data-file="${r.before ? "again" : "add"}">${icon("yes")}Add ${r.before ? "them again" : "them"}</button></section>`;
  } catch (err) { box.innerHTML = ""; fail(err); }
});
app.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-file]");
  if (!b) return;
  b.disabled = true;
  try {
    const { added } = await change("cards", 0, { do: "file", text: file, again: b.dataset.file === "again" });
    file = "";
    location.hash = "#/cards";
    toast(`${added.toLocaleString("en")} cards added`);
  } catch (err) { b.disabled = false; fail(err); }
});

let priceTimer = 0;
function watchPrices() {  // while the new ones are coming
  clearTimeout(priceTimer);
  if (!app.querySelector("[data-prices]")) return;
  priceTimer = setTimeout(async () => {
    const now = await get("/api/prices").catch(() => ({ job: { busy: true } }));
    if (!app.querySelector("[data-prices]")) return;
    if (now.job?.busy) return watchPrices();
    await show(true);
    if (now.job?.done) toast("New prices and sets are in");
  }, ONLINE ? 20000 : 5000);
}
app.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-newprices]");
  if (!b) return;
  b.disabled = true;
  try { await change("prices", 0, {}); await show(true); } catch (err) { b.disabled = false; fail(err); }
});

let asked = false;  // two-card combos are looked up once per visit, for new or changed decks
async function home() {
  const decks = await get("/api/decks"), order = [2, 3, 4, 5, 0];
  const missing = !ONLINE && decks.some((d) => d.bracket.number && !d.bracket.checked);
  if (missing && !asked) {
    asked = true;
    get("/api/combos").then((c) => c.allowed && /^(#\/)?$/.test(location.hash) && show(true)).catch(() => {});
  }
  const here = !ONLINE && ["localhost", "127.0.0.1"].includes(location.hostname);
  const web = ONLINE ? {} : await askWebsite({ do: "state" }).catch(() => ({}));
  const make = `<a class="${decks.length ? "plain" : "go"}" href="#/new-deck">${icon("plus")}New deck</a>`;
  const old = await get("/api/prices").catch(() => null), job = old?.job || {}, weeks = Math.round((old?.days || 0) / 7);
  const prices = !old?.ready ? "" : job.busy ? `<section class="panel prices" data-prices><p class="busy">Getting new prices and sets…</p><p class="soft">${job.waiting ? "Your PC does this. If it is off, it waits." : "A few minutes. You can look around."}</p></section>`
    : old.days > 30 ? `<section class="panel prices">${job.error ? `<p class="strong">${esc(job.error)}</p>` : ""}<p><b>Prices are ${weeks} weeks old</b></p><button class="plain" data-newprices>${icon("refresh")}Get new prices and sets</button></section>` : "";
  return `<div class="top"><h1>My decks</h1>${here ? `<a class="pill" href="#/phone">${icon("phone")}On my phone</a>` : ""}${refresh}</div>
    ${web.ask ? `<section class="panel"><p class="strong">The PC and the website are different.</p><a class="go" href="#/website">Choose which one is right</a></section>` : web.error ? `<p class="strong gap">Website: ${esc(web.error)}</p>` : ""}
    ${prices}${missing ? `<p class="soft gap">Still checking some decks for combos.</p>` : ""}
    ${decks.length ? "" : `<div class="empty">${icon("decks")}<b>No decks yet</b>${make}<a class="plain" href="#/add">${icon("cards")}Add my cards first</a></div>`}
    ${order.map((n) => decks.filter((d) => d.bracket.number === n)).filter((g) => g.length).map((g) => `<h2 class="group b${g[0].bracket.number}-text">${badge(g[0].bracket)}${esc(g[0].bracket.group)}</h2><div class="decks">${g.map(tile).join("")}</div>`).join("")}
    ${decks.length ? `${make}<a class="plain quiet" href="#/brackets">${icon("why")}What do the brackets mean?</a>` : ""}${here || web.on ? `<a class="plain quiet" href="#/website">${icon(web.on && !web.error && !web.ask ? "yes" : "swap")}Website</a>` : ""}${ONLINE ? `${matchMedia("(pointer: fine)").matches ? `<button class="plain quiet" data-match>${icon("swap")}Match with my PC</button>` : ""}<button class="plain quiet" data-out>${icon("lock")}Sign out</button>` : ""}`;
}

// ---- the PC and the website the same (sync.py). The website makes a key and hands it to the web app on this PC: #/website/<key>
const askWebsite = (body) => get("/api/website/0", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
let pcKey = "";
async function websitePage() {
  const given = location.hash.split("/")[2];
  if (given) { pcKey = given; history.replaceState(null, "", "#/website"); }
  const top = `<div class="top"><a class="refresh" href="#/" aria-label="All decks">${icon("back")}</a><h1>Website</h1></div>`;
  if (pcKey) return `${top}<section class="panel match"><h2>Match this PC with ${esc((await askWebsite({ do: "who", key: pcKey })).name)}'s cards?</h2>
    <p class="soft">Changes on one side then show on the other.</p><button class="go" data-web="connect">${icon("yes")}Match them</button><button class="plain" data-web="no">No</button></section>`;
  const w = await askWebsite({ do: "state" });
  if (!w.on) return `${top}<section class="panel match"><h2>Not matched yet</h2><ol class="rules steps"><li>Open the website on this PC</li><li>Press Match with my PC</li></ol>
    <a class="go" href="${esc(w.site)}">Open the website</a></section>`;
  const side = (name, pic, s, text) => `<button class="go" data-web="keep" data-side="${name}">${icon(pic)}${text}</button><p class="soft">${s.cards.toLocaleString("en")} cards, ${s.decks} decks</p>${s.only.length ? `<p>Only here: ${esc(s.only.join(", "))}</p>` : ""}`;
  if (w.ask) return `${top}<section class="panel match"><h2>Which one is right?</h2>${side("pc", "home", w.ask.pc, "The PC")}${side("website", "phone", w.ask.website, "The website")}
    <p class="soft">The other one becomes the same. A backup is made first.</p></section>`;
  return `${top}<section class="panel match"><h2>${w.error ? "Not matched right now" : `${icon("yes")} The same`}</h2><p class="${w.error ? "strong" : "soft"}">${w.error ? esc(w.error) : `${esc(w.name)}'s cards, here and on the website`}</p>
    ${w.at ? `<p class="soft">Last matched ${esc(new Date(w.at * 1000).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" }))}</p>` : ""}
    ${w.list ? `<p class="soft">${w.list === "sending" ? "Sending the new prices and sets…" : "The new prices did not get there. It tries again within an hour."}</p>` : ""}
    <button class="plain" data-web="now">${icon("refresh")}Match now</button>${["localhost", "127.0.0.1"].includes(location.hostname) ? '<button class="plain quiet" data-web="stop">Stop matching</button>' : ""}</section>`;
}
app.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-web], [data-match]");
  if (!b) return;
  const all = app.querySelectorAll("[data-web], [data-match]");
  all.forEach((x) => { x.disabled = true; });
  try {
    if ("match" in b.dataset) return location.assign(`http://localhost:8770/#/website/${(await change("match", 0, {})).key}`);
    if (b.dataset.web !== "no") await askWebsite({ do: b.dataset.web, key: pcKey || undefined, side: b.dataset.side });
    pcKey = "";
    await show(true);
  } catch (err) { all.forEach((x) => { x.disabled = false; }); fail(err); }
});

// ---- letting a phone in: the PC shows a number, the phone types it (or scans the square, which holds it)
const askPhones = (body) => get("/api/phones/0", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
async function phonePage() {
  if (!["localhost", "127.0.0.1"].includes(location.hostname)) throw Error("Open this page on your PC.");
  const p = await askPhones({ do: "code" });
  return `<div class="top"><a class="refresh" href="#/" aria-label="All decks">${icon("back")}</a><h1>On my phone</h1></div>
    <div class="panels"><section class="panel join"><h2>Connect a phone</h2><p>Scan this with your phone's camera</p>
      <img class="code" src="/qr.png?${p.code}" alt="Square code for your phone's camera"><p class="soft">Asked for a number? Type this:</p>
      <p class="number">${p.code.slice(0, 3)} ${p.code.slice(3)}</p><p class="soft">Works once, for 10 minutes</p>
      <button class="plain" data-phone="new">${icon("refresh")}New number</button></section>
    <section class="panel"><h2>Where it works</h2>${p.away ? `<p class="have">${icon("yes")} Anywhere</p><p class="soft">Tailscale must be on, on your phone.</p>`
      : `<p>${icon("home")} At home, on your Wi-Fi</p><p class="soft">To use it anywhere: double-click <b>Use Anywhere.bat</b> on this PC.</p>`}<p class="soft address">${esc(p.address)}</p></section>
    <section class="panel"><h2>Connected phones</h2>${p.phones.map((x) => `<div class="own">${icon("phone")}<span><b>${esc(x.name)}</b><br><span class="soft">Last used ${esc(x.seen)}</span></span>
      <button class="pill strong" data-phone="${esc(x.id)}">Remove</button></div>`).join("") || '<p class="soft">None yet.</p>'}</section></div>`;
}
const joinPage = () => `<form class="empty join" id="join">${icon("lock")}<h1>Connect this phone</h1>
  <ol class="rules steps"><li>Open the web app on your PC</li><li>Press On my phone</li><li>Type the number here</li></ol>
  <input name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="7" placeholder="000 000" aria-label="The number on your PC" value="${esc((location.hash.match(/^#\/join\/(\d{6})$/) || [])[1])}" required>
  <button class="go">${icon("yes")}Connect</button><p class="strong" role="alert"></p></form>`;
app.addEventListener("submit", async (e) => {
  if (e.target.id !== "join") return;
  e.preventDefault();
  const b = e.target.querySelector("button");
  b.disabled = true;
  try {
    await get("/api/join/0", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code: e.target.elements.code.value.replace(/\D/g, "") }) });
    location.replace(kept("scans").length ? "#/scan" : "#/");
    toast("This phone is connected");
  } catch (err) { b.disabled = false; e.target.querySelector("[role=alert]").textContent = err.message; }
});

// ---- the website: sign in, or pick a password with the link you were sent
const inPage = (fresh) => `<form class="empty join words" id="in">${icon("lock")}<h1>${fresh ? "Welcome!" : "Sign in"}</h1>
  ${fresh ? '<p class="soft">Pick a password. At least 10 letters.</p>' : '<input name="name" autocomplete="username" autocapitalize="words" autocorrect="off" spellcheck="false" maxlength="30" placeholder="Name" aria-label="Name" required>'}
  <input name="password" type="password" autocomplete="${fresh ? "new" : "current"}-password" ${fresh ? 'minlength="10"' : ""} maxlength="200" placeholder="Password" aria-label="Password" required>
  <label class="soft"><input type="checkbox" data-see> Show password</label>
  <button class="go">${icon("yes")}${fresh ? "Start" : "Sign in"}</button><p class="strong" role="alert"></p></form>`;
app.addEventListener("change", (e) => { if ("see" in e.target.dataset) e.target.form.elements.password.type = e.target.checked ? "text" : "password"; });
app.addEventListener("submit", async (e) => {
  if (e.target.id !== "in") return;
  e.preventDefault();
  const b = e.target.querySelector("button"), { name, password } = e.target.elements, code = location.hash.split("/")[2];
  b.disabled = true;
  try {
    await get(name ? "/api/in" : "/api/new", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(name ? { name: name.value, password: password.value } : { code, password: password.value }) });
    location.replace("#/");
  } catch (err) { b.disabled = false; e.target.querySelector("[role=alert]").textContent = err.message; }
});

const bracketPanel = (d) => {
  const b = d.bracket, strong = d.groups.filter((g) => !["Sideboard", "Maybe", "Companion"].includes(g.name)).flatMap((g) => g.cards).filter((c) => c.changer);
  return `<section class="panel"><div class="bracket"><b class="b${b.number}">${b.label}</b><div><h2 class="b${b.number}-text">${esc(b.group)}</h2>
    ${b.checked ? '<p class="soft">Bracket</p>' : `<p class="soft">Combos not checked yet</p>`}</div></div>
    <details class="why"><summary>${icon("why")}Why?</summary>${b.explain.map(([h, said]) =>
      `<h3>${esc(h)}</h3>${said.map((x) => `<p>${esc(x)}</p>`).join("")}`).join("")}</details>
    ${strong.length ? `<h3>Game Changers</h3><div class="tokens">${strong.map((c) => picture(pictureOf(c.id), c.name, esc(c.name))).join("")}</div>` : ""}
    ${d.combos.length ? `<h3>Combos (${d.combos.length})</h3>${d.combos.map((c) => `<details class="combo">
      <summary><b>${esc(c.title)}</b><span class="${c.strong ? "strong" : "have"}">${esc(c.grade)}</span><span class="soft">${esc(c.does.join(", "))}</span></summary>
      <div class="tokens">${c.cards.map((x) => picture(pictureOf(x.id), x.name)).join("")}</div>${c.needs ? `<p class="soft"><b>You need:</b> ${esc(c.needs)}</p>` : ""}
      <ol class="rules">${c.how.map((x) => `<li>${esc(x)}</li>`).join("")}</ol></details>`).join("")}` : ""}
    <details><summary>The rules of bracket ${b.label}</summary><ul class="rules">${b.rules.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
    <a class="more" href="#/brackets">All brackets</a></details></section>`;
};

// ---- swaps: Claude looks on the PC, we ask now and then how far it is
let hasPc = false;  // the website: this person's PC does what only a PC can (Claude, real games)
const able = () => !ONLINE || hasPc;
const waiting = (note, name) => `<p class="busy">Waiting for your PC…</p><p class="soft">${note ? esc(note) : "This can take a minute. If your PC is off, it waits. You can close this."}</p>
  <button type="button" class="plain" data-cancel="${esc(name)}">Cancel</button>`;
let jobs = {}, cuts = new Set(), opened = "", card = "", at = 0, timer = 0;

const swapTile = (n, s) => `<article class="swap"><label><input type="checkbox" data-of="${n}" data-cut="${esc(s.cut.name)}" data-add="${esc(s.add.name)}">
  <span class="pair">${picture(pictureOf(s.cut.id), s.cut.name, "", `<i class="mark out">${icon("no")}</i>`)}${icon("right")}${
    picture(pictureOf(s.add.id), s.add.name, "", `<i class="mark in">${icon("yes")}</i>`)}</span>
  <span class="says">${esc(s.short)}</span><span class="two"><span class="plain yes">${icon("yes")}Yes</span><button type="button" class="plain" data-no>${icon("no")}No</button></span></label>
  <details class="why"><summary>Why?</summary><p><b class="have">In:</b> ${esc(s.add.name)}</p><p><b class="strong">Out:</b> ${esc(s.cut.name)}</p>
  <p>${esc(s.why)}</p>${s.loss ? `<p><b class="strong">You lose:</b> ${esc(s.loss)}</p>` : ""}${s.seen ? `<p class="soft">EDHREC: ${esc(s.seen)}</p>` : ""}</details></article>`;
const whyNot = (cut, add) => `<form class="whynot" data-cut="${esc(cut)}" data-add="${esc(add)}"><b>Why not?</b>
  <button type="button" class="plain" data-why="keep">Keep ${esc(cut)}</button>
  <button type="button" class="plain" data-why="fit">Doesn't fit this deck</button>
  <button type="button" class="plain" data-why="dislike">I don't like playing it</button>
  <div><input name="words" maxlength="200" autocomplete="off" placeholder="Something else…" aria-label="Something else"><button class="plain">Save</button></div>
  <button type="button" class="plain quiet" data-why="">Cancel</button></form>`;
const count = (n) => n ? `Make ${n} swap${n === 1 ? "" : "s"}` : "Press Yes on the ones you like";
const swapList = (n, swaps) => `<div class="swaps">${swaps.map((s) => swapTile(n, s)).join("")}</div><button class="go sticky" data-make="${n}" disabled>${count(0)}</button>`;
const drafts = {};  // what you are typing, per deck: the page redraws when Claude is done
const sayBar = (d) => { const job = d.jobs.say || {};
  return `<form class="panel say" id="say"><label for="said">${icon("edit")}Tell Claude what you want</label>
    ${job.waiting ? waiting(job.note, "say") : job.busy ? `<p class="busy" data-step="say">${esc(job.step)}…</p><p class="soft">About 5 minutes. You can look around.</p>`
      : `<textarea id="said" rows="2" maxlength="500" placeholder="More lifelink, less mill…">${esc(drafts[d.id] ?? d.say.note)}</textarea>
    ${job.error ? `<p class="strong">${esc(job.error)}</p>` : ""}<div><span class="soft">${esc(d.say.label)}</span><button class="go">${icon("send")}Send</button></div>`}</form>`; };
// no PC: your own Claude app gets the question, and you paste its answer here. n: a lower bracket to go to, or ""
const ownClaude = (n, text) => `${text === undefined ? "" : `<label for="said">${icon("edit")}What do you want from this deck?</label>
    <textarea id="said" rows="2" maxlength="500" placeholder="More lifelink, less mill…">${esc(text)}</textarea>`}
  <ol class="asks"><li><button type="button" class="go" data-question="${n}">${icon("copy")}Copy the question</button></li>
  <li><a class="plain" href="https://claude.ai/new" target="_blank" rel="noopener noreferrer">${icon("send")}Open Claude</a><span class="soft">Paste it there and send. Then copy the answer.</span></li>
  <li><textarea rows="2" data-pasted aria-label="Paste Claude's answer here" placeholder="Paste the answer here"></textarea><button type="button" class="go" data-answer="${n}">${icon("swap")}Show my swaps</button></li></ol>`;
const ownBar = (d) => `<section class="panel say"><h2>Ask Claude for swaps</h2>${ownClaude("", drafts[d.id] ?? d.say.note)}<p class="soft">Free. You need your own Claude account.</p></section>`;
let question = null;  // {at, text}: kept when the browser did not let us copy, for the next tap
app.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-question], [data-answer]");
  if (!b) return;
  const box = b.closest(".panel"), n = b.dataset.question ?? b.dataset.answer, bracket = n ? { bracket: +n } : {};
  b.disabled = true;
  try {
    if (b.dataset.answer !== undefined) {
      const text = box.querySelector("[data-pasted]").value;
      if (!text.trim()) throw Error("Paste Claude's answer in the box first.");
      const r = await post("ask", { do: "answer", text, ...bracket });
      opened = n;
      await show(true);
      app.querySelector(`${n ? `[data-down="${n}"] ` : ""}.swap`)?.scrollIntoView({ block: "center" });
      toast(r.found ? `${r.found} swap${r.found === 1 ? "" : "s"} found` : "Claude found nothing better in your free cards.");
    } else {
      const words = n ? "" : box.querySelector("#said").value, key = `${deckId()} ${n} ${words}`;
      if (question?.key !== key) {
        b.innerHTML = `${icon("copy")}Getting your cards…`;
        question = { key, text: (await post("ask", { text: words, ...bracket })).text };
      }
      try {
        await navigator.clipboard.writeText(question.text);
        question = null;  // the next time the cards may be others
        b.innerHTML = `${icon("yes")}Copied`;
        toast("Copied. Now open Claude and paste it.");
      } catch { b.innerHTML = `${icon("copy")}Ready. Tap to copy`; }
    }
  } catch (err) { if (b.dataset.question !== undefined) b.innerHTML = `${icon("copy")}Copy the question`; fail(err); }
  b.disabled = false;
});
const swapsTab = (d) => `${able() ? sayBar(d) : ownBar(d)}${d.saved.map((s, i) => `<h2 class="group">${icon(i || s.label.startsWith("Go") ? "star" : "saved")}${esc(s.label)}</h2>
    <p class="gap"><span class="chip ${s.fresh ? "" : "old"}">${icon(s.fresh ? "saved" : "warn")}${s.fresh ? `Saved ${esc(s.when)}` : "Deck changed since"}</span></p>
    ${swapList(s.key, s.swaps)}`).join("") || `<p class="empty">${icon("swap")}<b>No swaps saved yet</b><span class="soft">${able() ? "Type what you want in the box above, then press Send." : "Follow the 3 steps above."}</span></p>`}
  ${buyLink(d)}
  ${d.weaker.length ? `<h2 class="group">${icon("down")}Make it weaker</h2>` : ""}
  ${d.weaker.map((w) => {
    const job = d.jobs[`down:${w.number}`] || {}, ask = (text, style) => `<button class="${style}" data-weaker="${w.number}">${icon("swap")}${text}</button>`;
    return `<details class="panel weaker" data-down="${w.number}" ${opened === String(w.number) || job.busy ? "open" : ""}><summary>${badge(d.bracket)}${icon("right")}<i class="level b${w.number}">${w.label}</i>
        <b>Down to ${w.label}</b>${w.swaps.length ? `<span class="chip">${icon("saved")}${w.swaps.length}</span>` : ""}</summary>
      ${w.steps.map((x) => `<p>${esc(x)}</p>`).join("")}
      ${w.swaps.length ? `<p class="${w.left.length ? "soft" : "have"}">${w.left.length ? `Then still: ${esc(w.left.join(" "))}` : `All of these together make it a ${w.label}.`}</p>${swapList(w.number, w.swaps)}`
        : w.asked && !job.busy ? '<p class="soft">Nothing found right now.</p>' : ""}
      ${job.error ? `<p class="strong">${esc(job.error)}</p>` : ""}
      ${!able() ? ownClaude(w.number) : job.waiting ? waiting(job.note, `down:${w.number}`) : job.busy ? `<p class="busy" data-step="down:${w.number}">${esc(job.step)}…</p><p class="soft">A few minutes. You can look around.</p>`
        : ask(w.asked ? "Look again" : "Get swaps", w.swaps.length ? "plain" : "go")}</details>`;
  }).join("")}${edhrecPanel(d)}`;

// ---- the numbers of an EDHREC page: you open and copy it yourself, this only reads what you paste
let pasted = "";
const edhrecPanel = (d) => !d.edhrec.link ? "" : `<details class="panel weaker edhrec"><summary>${icon("chart")}<b>EDHREC numbers</b>${d.edhrec.when ? `<span class="chip">${icon("saved")}${esc(d.edhrec.when)}</span>` : ""}</summary>
  <ol class="rules steps"><li><a class="more" href="${esc(d.edhrec.link)}" target="_blank" rel="noopener noreferrer">Open the page</a></li><li>Select all, copy</li><li>Paste it here</li></ol>
  <form id="edhrec" class="say"><textarea name="page" rows="3" aria-label="Paste the page here" placeholder="Paste here"></textarea><button class="go">${icon("saved")}Save</button></form>
  <p class="soft">Claude uses them for the next swaps.</p>${d.edhrec.when ? `<button class="plain quiet" data-edhrec="remove">${icon("no")}Remove the numbers</button>` : ""}</details>`;
async function saveEdhrec(sure) {
  const r = await post("edhrec", { text: pasted, sure });
  if (r.ask) return toast(r.ask, "Use it anyway", () => saveEdhrec(true).catch(fail));
  pasted = "";
  await show(true);
  toast(`Got the numbers of ${r.cards} cards`);
}
app.addEventListener("submit", async (e) => {
  if (e.target.id !== "edhrec") return;
  e.preventDefault();
  const b = e.target.querySelector("button");
  pasted = e.target.elements.page.value;
  b.disabled = true;
  await saveEdhrec().catch(fail);
  b.disabled = false;
});
app.addEventListener("click", (e) => {
  const b = e.target.closest("[data-edhrec]");
  if (b) { b.disabled = true; post("edhrec", { do: "remove" }).then(() => show(true)).catch((err) => { b.disabled = false; fail(err); }); }
});

function toast(text, button, then) {
  const t = document.getElementById("toast");
  t.innerHTML = `<span>${esc(text)}</span>${button ? `<button>${esc(button)}</button>` : ""}<button aria-label="Close">✕</button>`;
  t.hidden = false;
  t.onclick = (e) => { const b = e.target.closest("button"); if (!b) return; t.hidden = true; if (b.textContent === button) then(); };
}
const fail = (e) => outside() ? 0 : (big.open ? document.getElementById("swap").insertAdjacentHTML("afterbegin", `<p class="strong">${esc(e.message)}</p>`) : toast(e.message));

async function poll() {
  clearTimeout(timer);
  const id = deckId(), was = jobs;
  if (!id) return;
  const now = await get(`/api/jobs/${id}`).catch(() => null);  // the phone was asleep or the Wi-Fi dropped: ask again
  if (id !== deckId()) return;
  if (now) {
    jobs = now;
    for (const key in was) {
      if (jobs[key]?.busy && (was[key].waiting !== jobs[key].waiting || was[key].note !== jobs[key].note)) big.open ? replacement() : show(true);
      if (!was[key].busy || jobs[key]?.busy) continue;
      const name = key.slice(5);
      if (key === "say") { await show(true); if (jobs.say?.done) toast(jobs.say.found ? `${jobs.say.found} swap${jobs.say.found === 1 ? "" : "s"} ready` : "Nothing better found"); }
      else if (key.startsWith("down:")) show(true);
      else if (big.open && card === name) replacement();
      else toast(jobs[key]?.picks ? `Found a replacement for ${name}` : `No replacement for ${name}`, "Show", () => openCard(name));
    }
    document.querySelectorAll("[data-step]").forEach((p) => { p.textContent = `${jobs[p.dataset.step]?.step || "Almost done"}…`; });
  }
  if (Object.values(jobs).some((j) => j.busy)) timer = setTimeout(poll, ONLINE ? 10000 : 2500);
}

const openCard = (name) => { const pic = [...app.querySelectorAll(".pic")].find((p) => p.dataset.name === name);
  if (pic) enlarge(pic.dataset.big, name, false, name); else { location.hash = `#/deck/${deckId()}/cards`; toast(`Tap ${name} to see it`); } };

function replacement() {  // the part under the big picture
  const box = document.getElementById("swap"), job = jobs[`card:${card}`] || {}, s = job.picks?.[at % job.picks.length], img = big.querySelector("img");
  big.classList.toggle("found", !!s);
  if (!card) box.innerHTML = "";
  else if (job.waiting) box.innerHTML = waiting(job.note, `card:${card}`);
  else if (job.busy) box.innerHTML = '<p class="busy">Finding a card you own…</p><p class="soft">About a minute. You can close this.</p>';
  else if (!s) box.innerHTML = `${job.error ? `<p class="strong">${esc(job.error)}</p>` : ""}<button class="go" data-do="find">${icon("swap")}Find a replacement</button>`;
  else {
    img.src = pictureOf(s.id);
    img.alt = s.name;
    big.querySelector("p").innerHTML = `<span class="soft">Take out ${esc(card)}, put in</span><br><b class="have">${esc(s.name)}</b>`;
    box.innerHTML = `<details class="why"><summary>Why?</summary><p>${esc(s.why)}</p>${s.loss ? `<p class="soft">You lose: ${esc(s.loss)}</p>` : ""}</details>
      <p class="soft">Bracket after: ${esc(job.left)}</p><button class="go" data-do="swap">${icon("yes")}Swap them</button>${job.picks.length > 1 ? `<button class="plain" data-do="next">Next one (${at % job.picks.length + 1} of ${job.picks.length})</button>` : ""}
      <button class="plain" data-do="no">${icon("no")}No</button>`;
  }
}

async function makeSwaps(swaps, mine) {  // mine: you chose the new card yourself
  const id = deckId(), { undo } = await post("swap", { swaps, mine });
  if (big.open) big.close();
  if (id !== deckId()) return;
  if (mine) location.replace(`#/deck/${id}/cards`); else await show(true);
  toast(swaps.length === 1 ? `${swaps[0].cut} is out, ${swaps[0].add} is in` : `${swaps.length} swaps made`, "Undo", () =>
    id === deckId() ? post("undo", { undo }).then(() => show(true)).then(() => toast("Undone. The deck is as it was."), fail) : toast("Open the deck again first"));
}

async function sayNo(form, why) {
  const id = deckId(), { cut, add } = form.dataset, of = (x) => `${x.dataset.of}|${x.dataset.cut}|${x.dataset.add}`;
  if (!why) return form.closest(".swap") ? form.remove() : replacement();
  form.querySelectorAll("button").forEach((b) => b.disabled = true);
  try { await post("no", { cut, add, why }); } catch (err) { form.querySelectorAll("button").forEach((b) => b.disabled = false); return fail(err); }
  if (big.open) big.close();
  if (id !== deckId()) return;
  const again = async () => {  // your other Yes presses stay
    const yes = new Set([...app.querySelectorAll("[data-of]:checked")].map(of));
    await show(true);
    for (const x of app.querySelectorAll("[data-of]")) if (yes.has(of(x))) { x.checked = true; x.dispatchEvent(new Event("change", { bubbles: true })); }
  };
  await again();
  toast(why === "keep" ? `${cut} stays` : `No more ${add} in this deck`, "Undo", () =>
    id === deckId() ? post("no", { cut, add, why, undo: true }).then(again).catch(fail) : toast("Open the deck again first"));
}
document.addEventListener("click", (e) => {
  const no = e.target.closest("[data-no]"), why = e.target.closest("[data-why]");
  if (no) { const tile = no.closest(".swap"), x = tile.querySelector("input");
    if (tile.querySelector(".whynot")) return;
    if (x.checked) x.click();
    tile.querySelector("label").insertAdjacentHTML("afterend", whyNot(x.dataset.cut, x.dataset.add)); }
  if (why) sayNo(why.closest(".whynot"), why.dataset.why);
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-cancel]");
  if (!b) return;
  b.disabled = true;
  try {
    if (b.dataset.cancel === "build") { await get("/api/say/0", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ cancel: `build:${idea.style}:${idea.of}` }) }); return again(); }
    await post("say", { cancel: b.dataset.cancel });
    if (b.dataset.cancel === "games") return watchGames(await get(`/api/test/${trial.of}`));
    if (big.open) { jobs = await get(`/api/jobs/${deckId()}`); replacement(); } else await show(true);
  } catch (err) { b.disabled = false; fail(err); }
});
document.addEventListener("submit", (e) => {
  if (!e.target.matches(".whynot")) return;
  e.preventDefault();
  const words = e.target.elements.words;
  words.value.trim() ? sayNo(e.target, words.value.trim()) : words.focus();
});

const deletePanel = (d) => `<details class="why bin"><summary class="strong">${icon("bin")}Delete deck</summary><div class="panel">
  <h2>Delete ${esc(d.name)}?</h2>
  <button class="go" data-delete="apart" data-name="${esc(d.name)}">Delete deck, keep my cards</button><p class="soft">The cards are free for other decks.</p>
  ${d.uses ? `<button class="plain strong" data-delete="cards" data-name="${esc(d.name)}">Delete deck and ${d.uses} card${d.uses === 1 ? "" : "s"}</button><p class="soft">They leave your collection too.</p>` : ""}</div></details>`;

const statsTab = (d) => {
  const most = Math.max(1, ...d.curve);
  return `${d.saved.length ? `<a class="plain see" href="#/deck/${d.id}/swaps">${icon("saved")}See ${d.saved[0].swaps.length} saved swaps</a>` : ""}${buyLink(d)}<div class="panels">
    ${d.bracket.number ? bracketPanel(d) : ""}
    <section class="panel"><h2>Mana cost</h2><div class="bars">${d.curve.map((n, i) =>
      `<div>${n}<i style="height:${n / most * 110}px"></i>${i === 7 ? "7+" : i}</div>`).join("")}</div>
      <p class="soft">Average ${d.average}, without lands</p></section>
    <section class="panel"><h2>Card types</h2>${donut(d.types.map(([t, n]) => [...TYPES[t], n]), d.count, "cards")}</section>
    ${d.pips.length ? `<section class="panel"><h2>Colours</h2>${donut(d.pips.map(([c, n]) => [...COLOURS[c], n]),
      d.pips.reduce((t, p) => t + p[1], 0), "symbols")}</section>` : ""}
    ${d.leaders.length ? `<section class="panel"><h2>Commander</h2><div class="commander">${d.leaders.map((c) =>
      picture(pictureOf(c.id), c.name)).join("")}</div></section>` : ""}
  </div>${deletePanel(d)}`;
};

const cardsTab = (d) => `<div class="tools"><a class="plain" href="#/deck/${d.id}/add">${icon("plus")}Add cards</a><a class="plain" href="#/deck/${d.id}/check">${icon("scan")}Check</a><a class="plain" href="#/deck/${d.id}/print">${icon("print")}Print</a></div>` + d.groups.map((g) => `<h2>${esc((TYPES[g.name] || [g.name])[0])} (${g.count})</h2><div class="cards">${g.cards.map((c) =>
  picture(pictureOf(c.id), c.name, `<span class="soft">${esc(c.price)}${c.foil ? " foil" : ""}${c.missing ? " · not owned" : ""}</span>`,
    (c.qty > 1 ? `<span class="badge">×${c.qty}</span>` : "") + (c.changer ? '<span class="badge gc">Game Changer</span>' : "")).replace("data-name=", `data-in="${c.id}" ${c.lead ? "data-lead" : ""} data-name=`)).join("")}</div>`).join("");

function fillTokens(x) {
  const tokens = document.getElementById("tokens");
  if (!tokens) return;  // you moved to another page
  const group = (title, some) => !some.length ? "" : `<h2>${title} (${some.length})</h2><div class="cards">${some.map((t) => picture(t.image || "", `${t.name} ${t.pt}`,
    `<b>${esc(t.name)} ${esc(t.pt)}</b>`).replace("data-name=", `data-by="${esc(t.made_by.join(", "))}" data-name=`)).join("")}</div>`;
  const emblem = (t) => t.type.startsWith("Emblem");
  tokens.innerHTML = !x.tokens ? '<p class="soft">Couldn\'t look them up just now. Press refresh to try again.</p>'
    : group("Tokens to bring", x.tokens.filter((t) => !emblem(t))) + group("Emblems", x.tokens.filter(emblem)) || '<p class="soft">This deck makes no tokens or emblems.</p>';
}

// ---- Test: hands are dealt here, the games are played on the PC
let trial = null, hand = [], pile = [], taken = 0, turn = 0, back = 0, testTimer = 0;
const deal = () => {
  pile = [...trial.cards];
  for (let i = pile.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [pile[i], pile[j]] = [pile[j], pile[i]]; }
  [hand, turn, back] = [pile.splice(0, 7), 0, 0];
};
const level = (n, good, fair) => (good < fair ? n <= good : n >= good) ? "good" : (good < fair ? n <= fair : n >= fair) ? "fair" : "bad";
const fact = (n, words, pic, mark) => `<div class="fact ${mark}">${icon(pic)}<b>${n}</b><span>${words}</span></div>`;
const score = (r, total) => `<div class="score">${[["won", r.won], ["lost", r.lost], ["drawn", r.draws]].map(([c, n]) => n ? `<i class="${c}" style="width:${n / total * 100}%">${n}</i>` : "").join("")}</div>`;

function handPanel() {
  const lands = hand.filter((c) => c.land).length;
  const said = back ? `Tap ${back} to put back` : turn ? `Turn ${turn}` : !taken ? "" : taken === 1 ? "Free new hand" : `Keep it and put ${taken - 1} back`;
  return `<h2 class="group">${icon("hand")}Opening hand</h2><p class="deal"><b>${icon("land")}${lands} land${lands === 1 ? "" : "s"}</b><b class="gold">${said}</b></p>
    <div class="cards hand">${hand.map((c, i) => back ? `<button class="pic" data-test="back" data-n="${i}"><img src="${pictureOf(c.id)}" alt="Put back ${esc(c.name)}"></button>` : picture(pictureOf(c.id), c.name)).join("")}</div>
    <div class="pair-of">${turn ? `<button class="go" data-test="draw" ${back || !pile.length ? "disabled" : ""}>Draw a card</button><button class="plain" data-test="restart">${icon("undo")}Start again</button>`
      : `<button class="go" data-test="keep">${icon("yes")}Keep</button><button class="plain" data-test="new">${icon("undo")}New hand</button>`}</div>`;
}

function soloPanel(r) {
  const start = `<h2 class="group">${icon("chart")}Quick games</h2>`;
  if (!r) return start;
  const late = (r.commander || 99) - r.commander_cost, most = Math.max(1, ...r.mana);
  return `${start}<div class="facts">${fact(`${r.keep}%`, "good first hands", "hand", level(r.keep, 72, 60))}${fact(r.lands3, "lands on turn 3", "land", level(r.lands3, 2.7, 2.4))}
    ${fact(`${r.stuck}%`, "stuck on lands", "warn", level(r.stuck, 10, 20))}${fact(`${r.colour}%`, "wrong colours", "star", level(r.colour, 20, 35))}
    ${r.commander_cost ? fact(r.commander ? `Turn ${r.commander}` : "Late", "commander", "star", level(late, 1, 2)) : ""}</div>
    <div class="panels two"><section class="panel"><h2>Mana each turn</h2><div class="bars">${r.mana.map((n, i) => `<div>${Math.round(n)}<i style="height:${n / most * 110}px"></i>${i + 1}</div>`).join("")}</div></section>
    <section class="panel"><h2>Tips</h2>${r.tips.map((t) => `<p class="tip ${t.icon}">${icon(t.icon)}${esc(t.text)}</p>`).join("")}
      <button class="plain" data-test="solo">${icon("undo")}Test again</button></section></div>
    <h2 class="group">${icon("combo")}Combos</h2>${!r.combos.length ? `<p class="soft">${r.checked ? "No combos in this deck" : "Combos not looked up yet"}</p>` : `
    <section class="panel"><p>How often you have all the pieces</p>${(r.combos.length > 1 ? [{ cards: [], by: r.any_combo }] : []).concat(r.combos).map((c, i, all) => `${i === 4 ? `<details class="why"><summary>${all.length - 4} more</summary>` : ""}<div class="odds">
      ${c.cards.length ? `<span class="tokens">${c.cards.map((n) => picture(pictureOf(trial.ids[n]), n)).join("")}</span>` : "<b>Any of them</b>"}
      <span class="by">${c.by.map((n, i) => `<span><b class="${n >= 25 ? "have" : n >= 10 ? "gold" : ""}">${n}%</b>turn ${trial.turns[i]}</span>`).join("")}</span></div>${i > 3 && i === all.length - 1 ? "</details>" : ""}`).join("")}
      <p class="soft">Tutors count. It does not check if the combo then works.</p></section>`}`;
}

function gamesPanel(t) {
  const start = `<h2 class="group">${icon("swap")}Real games</h2>`, p = t.playing, r = t.forge;
  const error = t.error ? `<p class="strong">${esc(t.error)}</p>` : "";
  if (p?.waiting) return `${start}<section class="panel">${waiting(p.note, "games")}</section>`;
  if (p) return `${start}<section class="panel"><p class="busy">Playing in the background…</p>${score(p, p.total)}<p class="count"><b>${p.played + p.failed} of ${p.total}</b><br>${p.won} won, ${p.lost} lost</p>
    <p class="soft">You can look around. Leave the PC on.</p><button class="plain strong" data-test="stop">${icon("stop")}Stop</button></section>`;
  const button = t.ready ? `<button class="${r?.fresh ? "plain" : "go"}" data-test="start">${icon("play")}${r ? "Play again" : `Play ${t.total} games`}</button><p class="soft">About 7 minutes, hidden. The PC plays both decks.</p>`
    : '<p class="soft">Forge is not on the PC. The other tests work.</p>';
  if (!r) return `${start}<section class="panel">${error}${button}</section>`;
  return `${start}<section class="panel"><p class="count"><b>Won ${r.won} of ${r.played}</b></p><p><span class="chip ${r.fresh ? "" : "old"}">${icon(r.fresh ? "saved" : "warn")}${r.fresh ? esc(r.when) : "Deck changed since"}</span></p>
    ${score(r, r.played)}<div class="facts">${r.win_turn ? fact(`Turn ${r.win_turn}`, "usual win", "yes", "good") : ""}${r.lose_turn ? fact(`Turn ${r.lose_turn}`, "usual loss", "no", "bad") : ""}</div>
    ${r.best.length ? `<h3 class="have">Beat fastest</h3><p>${r.best.map(esc).join("<br>")}</p>` : ""}${r.worst.length ? `<h3 class="strong">Lost fastest to</h3><p>${r.worst.map(esc).join("<br>")}</p>` : ""}
    <p class="soft">The PC plays combos badly. Luck can move this by about 7 games.</p>${r.unknown.length ? `<p class="soft">Left out, Forge does not know them: ${esc(r.unknown.join(", "))}</p>` : ""}${error}${button}</section>`;
}

const fill = (name, html) => { const box = document.getElementById(name); if (box) box.innerHTML = html; };
async function loadTest() {
  clearTimeout(testTimer);
  const id = deckId(), here = () => id === deckId() && document.getElementById("test");
  let got = await get(`/api/test/${id}`), note = "";
  if (!got.solo?.fresh && here()) {
    note = await post("test", { do: "solo" }).then(() => "", (e) => e.message);
    if (!note) got = await get(`/api/test/${id}`);
  }
  if (!here()) return;
  trial = got;
  [taken, trial.of] = [0, id];
  deal();
  document.getElementById("test").innerHTML = '<div id="t-hand"></div><div id="t-solo"></div><div id="t-games"></div>';
  fill("t-hand", handPanel());
  fill("t-solo", note ? `<p class="strong gap">${esc(note)}</p>` : soloPanel(trial.solo));
  watchGames(trial);
}
function watchGames(t) {  // only this part changes while the games go on, so your hand stays
  clearTimeout(testTimer);
  fill("t-games", gamesPanel(t));
  if (t.playing) testTimer = setTimeout(async () => {
    if (deckId() !== trial.of || !document.getElementById("t-games")) return;
    watchGames(await get(`/api/test/${trial.of}`).catch(() => t));
  }, ONLINE ? 10000 : 3000);
}
async function pressTest(b) {
  const what = b.dataset.test;
  if (["solo", "start", "stop"].includes(what)) {
    await post("test", { do: what });
    const t = await get(`/api/test/${trial.of}`);
    if (what === "solo") fill("t-solo", soloPanel(t.solo));
    else watchGames(what === "stop" ? { ...t, playing: null } : t);
    return;
  }
  if (what === "new" || what === "restart") { taken = what === "new" ? taken + 1 : 0; deal(); }
  else if (what === "keep") [turn, back] = [1, Math.max(0, taken - 1)];
  else if (what === "back") { pile.push(...hand.splice(+b.dataset.n, 1)); back--; }
  else { hand.push(pile.shift()); turn++; }
  fill("t-hand", handPanel());
}

let shown = 0;
const loading = `<div class="top"><i class="ghost line1"></i></div><div class="decks" role="status" aria-label="Loading">${'<i class="ghost art"></i>'.repeat(6)}</div>`;
let place = 0;  // how far down the decks page was
addEventListener("scroll", () => { if (/^(#\/)?$/.test(location.hash) && app.querySelector(".decks a")) place = scrollY; }, { passive: true });
async function show(stay) {
  takeScans();  // first: it may change the address
  const now = ++shown, [, id, tab] = location.hash.match(/^#\/deck\/(\d+)(?:\/(\w+))?/) || [];
  if (big.open && stay !== true) big.close();
  if (ONLINE && /^#\/(phone|join|website)\b/.test(location.hash)) return location.replace("#/");  // not on the website yet
  let html, title = "My decks";
  drawBar();
  const page = location.hash.split("/").slice(0, 3).join("/"), wait = stay !== true && setTimeout(() => now === shown && (app.innerHTML = loading), 250);  // quick answers show no loading page
  try {
    if (/^#\/(in$|new\/)/.test(location.hash)) [html, title] = [inPage(location.hash.startsWith("#/new/")), "Sign in"];
    else if (location.hash.startsWith("#/join")) [html, title] = [joinPage(), "Connect this phone"];
    else if (location.hash === "#/phone") [html, title] = [await phonePage(), "On my phone"];
    else if (/^#\/website(\/[\w-]+)?$/.test(location.hash)) [html, title] = [await websitePage(), "Website"];
    else if (location.hash === "#/brackets") [html, title] = [await brackets(), "Brackets"];
    else if (location.hash === "#/scan") [html, title] = [await scan(), "Scan"];
    else if (location.hash === "#/cards") [html, title] = [cardsPage(), "My cards"];
    else if (location.hash === "#/sets") [html, title] = [await setsPage(), "Sets"];
    else if (location.hash.startsWith("#/sets/")) { html = await setPage(location.hash.slice(7)); title = oneSet.name || "Sets"; }
    else if (location.hash === "#/trade") [html, title] = [await tradePage(), "Trade"];
    else if (location.hash === "#/wishlist") [html, title] = [await wishPage(), "Wishlist"];
    else if (wishing()) [html, title] = [addPage(), "I want"];
    else if (pileOf()) [html, title] = [addPage(), PILES[pileOf()]];
    else if (location.hash === "#/add") [html, title] = [addPage(), "Add cards"];
    else if (location.hash === "#/new-deck") [html, title] = [newDeckPage(), "New deck"];
    else if (id && tab === "add") [html, title] = [addPage((await get(`/api/deck/${id}`)).name), "Add cards"];
    else if (id && tab === "check") { const d = await get(`/api/deck/${id}`); [html, title] = [await checkPage(d), `Check ${d.name}`]; }
    else if (id && tab === "buy") { const d = await get(`/api/deck/${id}`); [html, title] = [buyPage(d), "Worth buying"]; }
    else if (id && tab === "print") { const [d, t] = await Promise.all([get(`/api/deck/${id}`), get(`/api/tokens/${id}`).catch(() => ({ tokens: null }))]); d.tokens = t.tokens; [html, title] = [printPage(d), `Print ${d.name}`]; }
    else if (location.hash === "#/build") [html, title] = [await leadersPage(), "What can I build?"];
    else if (onBuild()) [html, title] = [ideaPage(decodeURIComponent(location.hash.slice(8))), "What can I build?"];
    else if (!id) html = await home();
    else {
      const d = await get(`/api/deck/${id}`), cards = tab === "cards", swaps = tab === "swaps", tokens = tab === "tokens", test = tab === "test";
      if (now !== shown) return;
      jobs = d.jobs;
      hasPc = !!d.pc;
      cuts = new Set(d.groups.filter((g) => !["Commander", "Companion", "Sideboard", "Maybe"].includes(g.name)).flatMap((g) => g.cards.map((c) => c.name)));
      title = d.name;
      html = `<header class="art hero ${tab ? "low" : ""}" style="${art(d.art)}"><a class="back" href="#/" aria-label="All decks">${icon("back")}</a>${refresh}${badge(d.bracket)}<h1>${esc(d.name)}</h1>
        <span class="line"><span>${d.count} cards <b class="gold">${esc(d.value)}</b></span>${dots(d.colours)}</span></header>
        ${nav([[`#/deck/${id}`, "Deck", "chart"], [`#/deck/${id}/swaps`, "Swaps", "swap"], [`#/deck/${id}/cards`, "Cards", "cards"], [`#/deck/${id}/tokens`, "Tokens", "token"], [`#/deck/${id}/test`, "Test", "play"]],
          `#/deck/${id}${cards ? "/cards" : swaps ? "/swaps" : tokens ? "/tokens" : test ? "/test" : ""}`)}${cards ? cardsTab(d) : swaps ? swapsTab(d) : tokens ? '<div id="tokens"><p class="busy">Looking them up…</p></div>' : test ? '<div id="test"><p class="busy">Shuffling…</p></div>' : statsTab(d)}`;
      if (tokens) get(`/api/tokens/${id}`).catch(() => ({ tokens: null })).then((x) => now === shown && fillTokens(x));
    }
  } catch (e) {
    html = `<div class="top"><h1>Hmm</h1>${refresh}</div><p>${esc(e.message)}</p><p><button class="pill" data-again>Try again</button></p>`;
  }
  clearTimeout(wait);
  if (now !== shown) return;
  document.title = title;
  app.innerHTML = html;
  if (stay !== true) scrollTo(0, page === "#/" || !page ? place : 0);  // back to the deck you were looking at
  if (id && (!ONLINE || Object.values(jobs).some((j) => j.busy))) poll();
  if (document.getElementById("hits")) hunt().catch(fail);
  if (document.getElementById("sheets")) drawSheets();
  watchPrices();
  drawSets();
  if (location.hash === "#/cards") look().catch(fail);
  if (document.getElementById("leaders")) drawLeaders();
  if (document.getElementById("idea")) loadIdea().catch((e) => {
    const said = document.querySelector("#idea .busy");
    if (said) said.outerHTML = `<p>${esc(e.message)}</p><p class="gap"><a class="more" href="#/build">Pick another commander</a></p>`;
  });
  if (tab === "test") loadTest().catch(fail);
}

function enlarge(src, text, code, cut = "") {
  const img = big.querySelector("img");
  img.src = src;
  img.alt = text;
  img.className = code ? "code" : "";
  big.querySelector("p").textContent = text;
  [card, at] = [cut, 0];
  replacement();
  document.getElementById("edit").innerHTML = "";
  if (!big.open) big.showModal();
}
app.addEventListener("click", async (e) => {
  const pic = e.target.closest("[data-big]");
  const b = e.target.closest("[data-weaker], [data-make]"), t = e.target.closest("[data-test]"), s = e.target.closest("[data-scan]");
  const r = e.target.closest("[data-refresh]");
  if (r) {  // only when the PC answers: a home-screen app has no way back from a browser error page
    r.disabled = true;
    return get(ONLINE ? "/api/me" : "/api/address").then(() => location.reload()).catch((err) => { r.disabled = false; fail(err); });
  }
  const c = e.target.closest("[data-colour]"), more = e.target.closest("#more");
  if (c) {
    const f = onBuild() ? pick : find;
    f.colour = f.colour === c.dataset.colour ? "" : c.dataset.colour;
    for (const x of app.querySelectorAll("[data-colour]")) x.setAttribute("aria-pressed", x.dataset.colour === f.colour);
    return seek();
  }
  const save = e.target.closest("#download");
  if (save) return download(save).catch(fail);
  const binder = e.target.closest("[data-binder]");
  if (binder) {  // press it again for all your cards
    find.binder = find.binder === binder.dataset.binder ? "" : binder.dataset.binder;
    for (const x of app.querySelectorAll("[data-binder]")) x.setAttribute("aria-pressed", x.dataset.binder === find.binder);
    return seek();
  }
  if (e.target.closest("[data-again]")) return show();
  if (e.target.closest("[data-out]")) return get("/api/out", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).then(() => { location.hash = "#/in"; }).catch(fail);
  const p = e.target.closest("[data-phone]");
  if (p) {
    p.disabled = true;
    return (p.dataset.phone === "new" ? Promise.resolve() : askPhones({ do: "remove", id: p.dataset.phone })).then(() => show(true)).catch((err) => { p.disabled = false; fail(err); });
  }
  const bin = e.target.closest("[data-delete]");
  if (bin) {
    const { delete: how, name } = bin.dataset, both = app.querySelectorAll("[data-delete]");
    both.forEach((x) => { x.disabled = true; });
    try {
      const { moved } = await post("delete", { do: how, name });
      location.replace("#/");  // Back must not lead to a deck that is gone
      toast(how === "apart" ? `Deleted ${name}. Your cards are free.` : `Deleted ${name} and ${moved} card${moved === 1 ? "" : "s"}`);
    } catch (err) { both.forEach((x) => { x.disabled = false; }); fail(err); }
    return;
  }
  const make = e.target.closest("[data-build]");
  if (make) {
    make.disabled = true;
    const what = make.dataset.build;
    if (what === "ask") return askBuild("ask").then(() => { [idea.picks, idea.quick] = [null, false]; return again(); }).catch((err) => { make.disabled = false; fail(err); });
    if (what === "mix") idea.seed = idea.seed % 999 + 1; else if (what === "weaker") idea.weaker = true; else idea.quick = what === "quick";
    return again().then(() => make.disabled = false);
  }
  const moreHits = e.target.closest("#morehits");
  if (moreHits) { moreHits.disabled = true; return huntMine(true).catch(fail).finally(() => moreHits.disabled = false); }
  if (more) { more.disabled = true; return look(true).catch(fail).finally(() => more.disabled = false); }
  const k = e.target.closest("[data-check], [data-print]");
  if (k) { k.disabled = true; return (k.dataset.check ? pressCheck(k) : pressPrint(k)).catch((err) => { k.disabled = false; fail(err); }); }
  if (s) { s.disabled = true; return pressScan(s).catch((err) => { s.disabled = false; fail(err); }); }
  if (t) { t.disabled = true; return pressTest(t).catch(fail).finally(() => { if (t.isConnected) t.disabled = false; }); }
  if (pic && picked && pic.dataset.item) {
    const i = +pic.dataset.item;
    if (!picked.delete(i)) picked.add(i);
    return drawMoving();
  }
  if (pic) {
    e.preventDefault();  // a picture inside a swap's label must not tick it
    const mine = able() && deckId() && !pic.dataset.by && !pic.closest(".swap") && cuts.has(pic.dataset.name);
    if (pic.dataset.hit) return pickCard(hits[pic.dataset.hit]).catch(fail);
    enlarge(pic.dataset.big, pic.dataset.by ? `${pic.dataset.name}, made by ${pic.dataset.by}` : pic.dataset.where ? `${pic.dataset.name}. ${pic.dataset.where}` : pic.dataset.name, false, mine ? pic.dataset.name : "");
    editBar(pic.dataset);
  } else if (b) {
    b.disabled = true;
    try {
      if (b.dataset.weaker) { await post("weaker", { bracket: +b.dataset.weaker }); await show(true); }
      else await makeSwaps([...app.querySelectorAll(`[data-of="${b.dataset.make}"]:checked`)].map((x) => ({ cut: x.dataset.cut, add: x.dataset.add })));
    } catch (err) { b.disabled = false; fail(err); }
  }
});
app.addEventListener("input", (e) => {
  const key = e.target.dataset.find;
  if (!key) return;
  (onBuild() ? pick : find)[key] = e.target.value;
  clearTimeout(typing);
  typing = setTimeout(() => document.querySelector("#mine, #leaders") && seek(), key === "search" ? 250 : 0);
});
app.addEventListener("input", (e) => {
  if (e.target.name === "title") idea.name = e.target.value;
  if ("style" in e.target.dataset) { idea.style = e.target.value; idea.picks = null; again(); }
});
app.addEventListener("submit", async (e) => {
  if (e.target.id !== "keep") return;
  e.preventDefault();
  const b = e.target.querySelector("button"), name = e.target.elements.title.value;
  b.disabled = true;
  try {
    const { deck } = await askBuild("save", { name, stamp: built.stamp });
    idea = { of: "" };
    location.hash = `#/deck/${deck}`;
    toast(`Saved ${name}`);
  } catch (err) { b.disabled = false; fail(err); }
});
app.addEventListener("input", (e) => { if (e.target.id === "said") drafts[deckId()] = e.target.value; });
app.addEventListener("submit", async (e) => {
  if (e.target.id !== "say") return;
  e.preventDefault();
  const id = deckId(), b = e.target.querySelector("button"), text = e.target.said.value.trim();
  b.disabled = true;
  try {
    await post("say", { text });
    delete drafts[id];
    if (id !== deckId()) return;
    await show(true);
    if (!text) toast("Cleared. Claude will work out the plan by itself.");
  } catch (err) { b.disabled = false; fail(err); }
});
app.addEventListener("change", (e) => {
  const n = e.target.dataset.of, on = n && app.querySelectorAll(`[data-of="${n}"]:checked`).length, b = n && app.querySelector(`[data-make="${n}"]`);
  if (b) [b.innerHTML, b.disabled] = [(on ? icon("yes") : "") + count(on), !on];
});
app.addEventListener("toggle", (e) => { const n = e.target.dataset?.down; if (n && e.target.isConnected) opened = e.target.open ? n : opened === n ? "" : opened; }, true);
big.addEventListener("click", async (e) => {
  if (e.target.closest("#edit")) return pressEdit(e.target.closest("[data-edit]")).catch(fail);
  if (!e.target.closest("#swap")) return big.close();
  if (e.target.closest("details")) return;
  const b = e.target.closest("[data-do]"), job = jobs[`card:${card}`];
  if (!b) return;
  if (b.dataset.do === "no") return void (document.getElementById("swap").innerHTML = whyNot(card, job.picks[at % job.picks.length].add));
  if (b.dataset.do === "next") { at++; return replacement(); }
  b.disabled = true;
  try {
    if (b.dataset.do === "find") { await post("replace", { card }); jobs[`card:${card}`] = { busy: true, waiting: ONLINE }; replacement(); poll(); }
    else await makeSwaps([{ cut: card, add: job.picks[at % job.picks.length].add }]);
  } catch (err) { b.disabled = false; fail(err); }
});
addEventListener("hashchange", show);
show();
