// A Word document with every card at its real size (63 x 88 mm), nine on an A4 page. Made on your phone or PC itself: only the pictures come from
// Scryfall. For playing with your own decks, never for selling. Sizes are in twips (1/1440 inch), the pictures' in EMU (36000 = 1 mm).
const W = 63, H = 88, NINE = 9, PAD = 0.15, BAND = 3, LINE = 2 / 8 * 25.4 / 72;  // PAD: the cutting line runs just outside the picture; LINE: how thick it is, mm
const twips = (mm) => Math.round(mm * 1440 / 25.4);
export const pages = (n) => Math.ceil(n / NINE);

// The rows (or columns) of a page's table: the three cards, the gaps between them, and room for corner marks around them
function tracks(card, gap, corners) {
  const pad = gap ? PAD : 0, sizes = corners ? [BAND] : [], at = [];
  for (let i = 0; i < 3; i++) {
    if (i && gap) sizes.push(gap - 2 * pad);
    at.push(sizes.length);
    sizes.push(card + 2 * pad);
  }
  if (corners) sizes.push(BAND);
  return { sizes, at, all: sizes.reduce((a, b) => a + b, 0) };
}

const SIDES = { top: [-1, 0, "bottom"], left: [0, -1, "right"], bottom: [1, 0, "top"], right: [0, 1, "left"] };
function table(cells, cols, rows, lines, gap) {  // cells: up to nine pieces of text (XML)
  const cards = new Map(cells.map((x, i) => [`${rows.at[Math.floor(i / 3)]},${cols.at[i % 3]}`, x])), drawn = new Set();
  const line = (r, c, side) => {  // both cells that share the edge get it, so Word has nothing to choose
    const [dr, dc, other] = SIDES[side];
    drawn.add(`${r},${c},${side}`).add(`${r + dr},${c + dc},${other}`);
  };
  for (const key of lines ? cards.keys() : []) {
    const [r, c] = key.split(",").map(Number);
    if (lines === "outline") Object.keys(SIDES).forEach((s) => line(r, c, s));
    else for (const [dr, dc, a, b] of [[-1, 0, "left", "right"], [1, 0, "left", "right"], [0, -1, "top", "bottom"], [0, 1, "top", "bottom"]])
      if (!cards.has(`${r + dr},${c + dc}`)) { line(r + dr, c + dc, a); line(r + dr, c + dc, b); }  // never over the next card
  }
  const none = Object.keys(SIDES).map((s) => `<w:${s} w:w="0" w:type="dxa"/>`).join("");
  return `<w:tbl><w:tblPr><w:tblW w:w="${cols.sizes.reduce((t, x) => t + twips(x), 0)}" w:type="dxa"/><w:jc w:val="center"/><w:tblLayout w:type="fixed"/><w:tblCellMar>${none}</w:tblCellMar></w:tblPr>
    <w:tblGrid>${cols.sizes.map((x) => `<w:gridCol w:w="${twips(x)}"/>`).join("")}</w:tblGrid>${rows.sizes.map((h, r) =>
    `<w:tr><w:trPr><w:cantSplit/><w:trHeight w:val="${twips(h - (lines && gap && rows.at.includes(r) ? 2 * LINE : 0))}" w:hRule="exact"/></w:trPr>${cols.sizes.map((w, c) =>
      `<w:tc><w:tcPr><w:tcW w:w="${twips(w)}" w:type="dxa"/><w:tcBorders>${Object.keys(SIDES).map((s) => drawn.has(`${r},${c},${s}`)
        ? `<w:${s} w:val="single" w:sz="2" w:space="0" w:color="BFBFBF"/>` : `<w:${s} w:val="nil"/>`).join("")}</w:tcBorders><w:vAlign w:val="center"/></w:tcPr>
      <w:p><w:pPr><w:jc w:val="center"/></w:pPr>${cards.get(`${r},${c}`) || ""}</w:p></w:tc>`).join("")}</w:tr>`).join("")}</w:tbl>`;
}

const xml = (s) => s.replace(/[<>&"]/g, (c) => `&#${c.charCodeAt(0)};`);
const drawing = (id, rel) => `<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="${W * 36000}" cy="${H * 36000}"/><wp:docPr id="${id}" name="Card ${id}"/>
  <a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">
  <pic:nvPicPr><pic:cNvPr id="${id}" name="Card ${id}"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="${rel}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
  <pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="${W * 36000}" cy="${H * 36000}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>`;
const gone = (name) => `<w:r><w:rPr><w:sz w:val="20"/></w:rPr><w:t>No picture: ${xml(name)}</w:t></w:r>`;

// ---- a .docx is a zip; the pictures are small already, so nothing is packed
const CRC = Uint32Array.from({ length: 256 }, (_, n) => { for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1; return n >>> 0; });
const crc = (b) => { let c = ~0; for (const x of b) c = CRC[(c ^ x) & 255] ^ (c >>> 8); return ~c >>> 0; };
function zip(files) {
  const parts = [], list = [], numbers = (...of) => { const b = new DataView(new ArrayBuffer(of.reduce((t, [n]) => t + n, 0))); let at = 0; for (const [n, v] of of) { n === 2 ? b.setUint16(at, v, true) : b.setUint32(at, v, true); at += n; } return new Uint8Array(b.buffer); };
  let at = 0;
  for (const [path, what] of files) {
    const name = new TextEncoder().encode(path), body = typeof what === "string" ? new TextEncoder().encode(what) : what;
    const same = [[2, 20], [2, 0x800], [2, 0], [2, 0], [2, 33], [4, crc(body)], [4, body.length], [4, body.length], [2, name.length], [2, 0]];
    const head = numbers([4, 0x04034b50], ...same);
    parts.push(head, name, body);
    list.push(numbers([4, 0x02014b50], [2, 20], ...same, [2, 0], [2, 0], [2, 0], [4, 0], [4, at]), name);
    at += head.length + name.length + body.length;
  }
  const size = list.reduce((t, x) => t + x.length, 0);
  return new Blob([...parts, ...list, numbers([4, 0x06054b50], [2, 0], [2, 0], [2, files.length], [2, files.length], [4, size], [4, at], [2, 0])],
    { type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document" });
}

// One picture. null: this card has none (a one-sided card has no back). Another version of the card is never used instead.
async function photo(id, side) {
  for (let again = 0; ; again++) {
    try {
      const r = await fetch(`https://cards.scryfall.io/large/${side}/${id[0]}/${id[1]}/${id}.jpg`);
      if (r.status === 404) return null;
      const b = new Uint8Array(await r.arrayBuffer());
      if (r.ok && b[0] === 0xff && b[1] === 0xd8) return b;
    } catch { /* the internet dropped: once more */ }
    if (again === 2) return undefined;
    await new Promise((done) => setTimeout(done, 1000 * (again + 1)));
  }
}

// cards: [{id, name, qty}]; gap: mm between cards (0, 2 or 3); lines: "outline", "corners" or ""; backs: also print the other side of double cards
export async function make(cards, { gap = 3, lines = "outline", backs = false }, step = () => {}) {
  const want = new Map(), fronts = [], others = [], missing = [];
  for (const c of cards) {
    want.set(`front/${c.id}`, c);
    if (backs && c.name.includes(" // ")) want.set(`back/${c.id}`, c);
  }
  const got = new Map(), todo = [...want];
  let done = 0;
  await Promise.all([1, 2, 3, 4].map(async () => {  // four at a time is quick, and polite to Scryfall
    for (let next; (next = todo.shift());) {
      const [side, id] = next[0].split("/"), b = await photo(id, side);
      if (b) got.set(next[0], { b, n: got.size + 1 });
      else if (b === undefined || side === "front") missing.push(next[1].name);
      step(++done, want.size);
    }
  }));
  for (const c of cards) for (let i = 0; i < c.qty; i++) {
    fronts.push([`front/${c.id}`, c.name]);
    if (got.has(`back/${c.id}`)) others.push([`back/${c.id}`, c.name]);
  }
  const cols = tracks(W, gap, lines === "corners"), rows = tracks(H, gap, lines === "corners");
  let id = 0;
  const cell = ([key, name]) => got.has(key) ? drawing(++id, `p${got.get(key).n}`) : gone(name), sheets = [];
  for (const side of [fronts, others]) for (let i = 0; i < side.length; i += NINE) sheets.push(table(side.slice(i, i + NINE).map(cell), cols, rows, lines, gap));
  const edge = (297 - rows.all) / 2, side = twips((210 - cols.all) / 2);
  const NS = "http://schemas.openxmlformats.org", REL = `${NS}/officeDocument/2006/relationships`, top = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n';
  const pack = (of) => `${top}<Relationships xmlns="${NS}/package/2006/relationships">${of.map(([rel, kind, to]) => `<Relationship Id="${rel}" Type="${REL}/${kind}" Target="${to}"/>`).join("")}</Relationships>`;
  const file = zip([
    ["[Content_Types].xml", `${top}<Types xmlns="${NS}/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Default Extension="jpg" ContentType="image/jpeg"/>
      <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>`],
    ["_rels/.rels", pack([["d", "officeDocument", "word/document.xml"]])],
    ["word/_rels/document.xml.rels", pack([["s", "styles", "styles.xml"], ...[...got.values()].map(({ n }) => [`p${n}`, "image", `media/${n}.jpg`])])],
    // letters of 1 point: the empty line Word wants after a table must not make an extra page
    ["word/styles.xml", `${top}<w:styles xmlns:w="${NS}/wordprocessingml/2006/main"><w:docDefaults><w:rPrDefault><w:rPr><w:sz w:val="2"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults></w:styles>`],
    ["word/document.xml", `${top}<w:document xmlns:w="${NS}/wordprocessingml/2006/main" xmlns:r="${REL}" xmlns:wp="${NS}/drawingml/2006/wordprocessingDrawing"><w:body>${
      sheets.map((t, i) => `${t}<w:p>${i < sheets.length - 1 ? '<w:r><w:br w:type="page"/></w:r>' : ""}</w:p>`).join("")}
      <w:sectPr><w:pgSz w:w="${twips(210)}" w:h="${twips(297)}"/><w:pgMar w:top="${twips(edge)}" w:right="${side}" w:bottom="${twips(Math.max(4, edge - 4))}" w:left="${side}" w:header="0" w:footer="0" w:gutter="0"/></w:sectPr></w:body></w:document>`],
    ...[...got.values()].map(({ b, n }) => [`word/media/${n}.jpg`, b])]);
  return { file, cards: fronts.length, pages: sheets.length, missing: [...new Set(missing)] };
}
