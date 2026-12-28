// Which number each pane of a tab has. Shared by the Chibi sidebar (which asks the core for the tab layout and
// publishes the order) and the pane header (which reads it). Mods cannot import each other's files, so each holds a
// copy of this file; a test keeps them identical. Pure: no app calls.
//
// Panes are numbered left to right, then top to bottom: the way a page is read. A row is the panes that start at the
// same height; inside it the left one comes first. The tab layout is a tree of rows and columns with a weight each
// (weight 1 when none is written), so the edges can be worked out without any pixel size.

/** The one JSON-RPC request that reads the app's shared document from the core (`hc connect` answers on stdout). */
export const DOC_REQUEST = '{"jsonrpc":"2.0","id":1,"method":"doc.get","params":{"name":"herdr-app"}}';

/** The document in an `hc connect` reply, or null. Lines that are not our answer are skipped. */
export function docFromReply(text) {
  for (const line of String(text ?? "").split("\n")) {
    let o;
    try { o = JSON.parse(line); } catch { continue; }
    if (o?.id === 1) return o.result && typeof o.result === "object" && o.result.value && typeof o.result.value === "object" ? o.result.value : null;
  }
  return null;
}

const weightOf = n => (typeof n?.size?.weight === "number" && Number.isFinite(n.size.weight) && n.size.weight > 0 ? n.size.weight : 1);

// Leaves as boxes in a unit square: {id, x, y, i}. `i` is the tree position, to keep ties stable.
function leaves(node, box, out) {
  if (!node || typeof node !== "object") return;
  const kids = Array.isArray(node.children) ? node.children : null;
  if (node.type === "block" || (!kids && typeof node.id === "string" && node.content)) {
    if (typeof node.id === "string") out.push({ id: node.id, x: box.x, y: box.y, i: out.length });
    return;
  }
  if (!kids) return;
  const total = kids.reduce((sum, k) => sum + weightOf(k), 0);
  let at = 0;
  for (const k of kids) {
    const share = weightOf(k) / total;
    if (node.type === "row") leaves(k, { x: box.x + at * box.w, y: box.y, w: box.w * share, h: box.h }, out);
    else if (node.type === "column") leaves(k, { x: box.x, y: box.y + at * box.h, w: box.w, h: box.h * share }, out);
    else leaves(k, box, out); // anything else: its children share the place, in tree order
    at += share;
  }
}

const SAME_ROW = 1e-3; // of the tab's height: tops closer than this are one row

/** Pane ids of a tab's layout tree in reading order. Junk gives an empty list. */
export function readingOrder(root) {
  const list = [];
  leaves(root, { x: 0, y: 0, w: 1, h: 1 }, list);
  list.sort((a, b) => a.y - b.y || a.i - b.i);
  const out = [];
  for (let i = 0; i < list.length;) {
    let j = i + 1;
    while (j < list.length && list[j].y - list[i].y <= SAME_ROW) j++;
    out.push(...list.slice(i, j).sort((a, b) => a.x - b.x || a.i - b.i));
    i = j;
  }
  return out.map(l => l.id);
}

/** {tabId: pane ids in reading order} for every tab of every space in the document. */
export function tabOrders(doc) {
  const out = {};
  for (const s of Array.isArray(doc?.spaces) ? doc.spaces : [])
    for (const t of Array.isArray(s?.tabs) ? s.tabs : []) if (typeof t?.id === "string") out[t.id] = readingOrder(t.root);
  return out;
}

/**
 * The panes of a tab that exist now, in number order (index 0 is P1). `order` is what the core said (it may be old: a
 * closed pane just leaves it, no gap); `live` is the app's own pane list of the tab, which also places a pane the
 * order does not know yet (last, in that list's order). With no order the app's own order is used.
 */
export function paneNumbers(order, live) {
  const have = new Set(live);
  const seen = new Set();
  const out = [];
  for (const id of Array.isArray(order) ? order : []) if (have.has(id) && !seen.has(id)) { seen.add(id); out.push(id); }
  for (const id of live) if (!seen.has(id)) { seen.add(id); out.push(id); }
  return out;
}

// Agents started by an agent in a terminal of their own (`hc run claude ...`) have no pane: the app names the terminal
// that started each, its `parent`. They count as workers of the pane at the top of that line.

const isHere = t => typeof t === "string" && t !== "" && !t.includes("/"); // another machine's terminals are "machine/t1"

/** The panes of a tab and, for every live terminal started below one of them, the same pane again with that terminal. */
export function familyPanes(panes, terminals) {
  const list = (Array.isArray(panes) ? panes : []).filter(p => isHere(p?.terminal));
  const top = new Map(list.map(p => [p.terminal, p.pane]));
  const all = new Map((Array.isArray(terminals) ? terminals : []).filter(t => isHere(t?.address)).map(t => [t.address, t]));
  const out = list.slice();
  for (const [address, t] of all) {
    if (top.has(address) || t.state !== "live") continue;
    let up = t.parent;
    for (let i = 0; i < 20 && isHere(up) && !top.has(up); i++) up = all.get(up)?.parent;
    if (top.has(up)) out.push({ pane: top.get(up), terminal: address });
  }
  return out;
}

/**
 * The agents among them that work or wait for an answer, as rows for the Workers list. `found`: the collector's answer,
 * whose `helper` rows name the model of each; until it has one, the program's name stands in (`label`).
 */
export function helpersOf(terminals, panes, found) {
  const models = new Map((Array.isArray(found) ? found : []).filter(w => w?.kind === "helper" && w.model).map(w => [w.helper, w.model]));
  const own = new Set((Array.isArray(panes) ? panes : []).map(p => p?.terminal));
  const all = Array.isArray(terminals) ? terminals : [];
  return familyPanes(panes, all).filter(p => !own.has(p.terminal)).flatMap(p => {
    const t = all.find(x => x?.address === p.terminal);
    if (!t?.program?.agent || (t.status !== "working" && t.status !== "blocked")) return [];
    return [{ helper: t.address, pane: p.pane, harness: t.app || t.program.key || "", kind: "helper",
      ...(models.has(t.address) ? { model: models.get(t.address) } : { model: "", label: t.program.name || "Agent" }), status: t.status,
      since: Number.isFinite(t.created_ms) ? new Date(t.created_ms).toISOString() : null }];
  });
}

/** What the collector needs to find the model of each helper: "t11=<foreground pid>:<first pid>,...". */
export function helperArgs(terminals, panes) {
  const all = Array.isArray(terminals) ? terminals : [];
  return helpersOf(all, panes).flatMap(h => {
    const t = all.find(x => x?.address === h.helper);
    return Number.isInteger(t.pid) ? [`${h.helper}=${Number.isInteger(t.foreground?.pid) ? t.foreground.pid : t.pid}:${t.pid}`] : [];
  }).join(",");
}
