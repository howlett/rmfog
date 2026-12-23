// The documents: folders in the sidebar, a folder's documents in the list, the document
// open in the reader (the browser's own PDF viewer, which finds and selects the text,
// handwriting included), search over names and over the text, uploads and deletes.
import { API, el, show, request, getJSON, getBlob, notice, errorText, icon, menu, formatBytes, saveBlob } from './lib.js';
import { navigate } from './app.js';

const RECENT = 'recent';        // every document, newest first: not a folder of the tablet's
const REFRESH = 60000;          // how often the list is fetched again, for new syncs

const state = {
  root: null,                   // My Files and Trash, as the server lists them
  loading: null,                // the first fetch, while it runs
  trash: null,
  byId: new Map(),
  parentOf: new Map(),
  signature: '',                // the last list fetched, to skip redrawing an unchanged one
  open: new Set(savedOpen()),   // folders open in the sidebar
  other: null,                  // a page other than the documents is shown: no folder marked
  folder: 'root',               // the folder in the list (or RECENT)
  doc: null,                    // the document in the reader
  page: 0,                      // the page to open it at
  term: '',
  hits: [],                     // the text index's matches for the term
  searching: false,
  searchSeq: 0,
  searchTimer: null,
  sort: localStorage.getItem('sortBy') || 'date',
  selecting: false,
  checked: new Set(),
  shown: { doc: null },         // what the reader holds
  frame: null,
  sideBox: null,
  refreshTimer: null,
  indexing: null,               // ids of folders switched off ('root' is My Files' own);
                                // null without a document service: no switches then
};

function savedOpen() {
  try {
    return JSON.parse(sessionStorage.getItem('openFolders')) || ['root'];
  } catch (e) {
    return ['root'];
  }
}

// --- the data ------------------------------------------------------------------------

async function load() {
  const data = await getJSON('/documents');
  const signature = JSON.stringify(data);
  if (signature === state.signature) {
    return false;
  }
  state.signature = signature;
  state.root = { id: 'root', name: 'My Files', isFolder: true, children: data.Entries || [] };
  state.trash = { id: 'trash', name: 'Trash', isFolder: true, children: data.Trash || [] };
  state.byId = new Map();
  state.parentOf = new Map();
  const walk = (node, parent) => {
    state.byId.set(node.id, node);
    if (parent) {
      state.parentOf.set(node.id, parent.id);
    }
    for (const child of node.children || []) {
      walk(child, node);
    }
  };
  walk(state.root, null);
  walk(state.trash, null);
  return true;
}

// The first fetch, shared by whoever needs the list first: the sidebar on any page, or
// the documents view.
async function loadIndexing() {
  try {
    state.indexing = new Set((await getJSON('/indexing')).skipped || []);
  } catch (e) {
    state.indexing = null;
  }
}

// Each folder's switch: whether the documents directly in it are read and indexed.  All
// on to start.  Flipping a folder flips its subfolders with it; each can be flipped back.
function indexSwitch(id) {
  return el('input', { type: 'checkbox', class: 'toggle', checked: !state.indexing.has(id),
    title: 'Read and index the documents in \u201c' + folderName(id) + '\u201d',
    'aria-label': 'Index ' + folderName(id),
    onclick: (e) => e.stopPropagation(), onchange: (e) => setIndexed(id, e.target.checked) });
}

function subfolders(id) {
  const node = id === 'root' ? state.root : state.byId.get(id);
  const found = [];
  const walk = (n) => {
    for (const child of n.children || []) {
      if (child.isFolder) {
        found.push(child.id);
        walk(child);
      }
    }
  };
  if (node) {
    walk(node);
  }
  return found;
}

function folderName(id) {
  return id === 'root' ? 'My Files' : (state.byId.get(id) || { name: id }).name;
}

function ensureLoaded() {
  if (!state.loading) {
    state.loading = Promise.all([load(), loadIndexing()]).then(() => fillSidebar()).catch((e) => {
      state.loading = null;
      throw e;
    });
  }
  return state.loading;
}

// Fetch the list again, and redraw what changed.
async function refresh() {
  try {
    if (!(await load())) {
      return;
    }
  } catch (e) {
    return;
  }
  if (state.doc && !state.byId.has(state.doc)) {
    state.doc = null;
  }
  if (state.folder !== RECENT && !state.byId.has(state.folder)) {
    state.folder = 'root';
  }
  redraw();
}

function redraw() {
  fillSidebar();
  renderList();
  renderReader();
}

function startRefresh() {
  if (state.refreshTimer) {
    return;
  }
  state.refreshTimer = setInterval(() => {
    const f = state.frame;
    if (f && document.contains(f.root) && !f.root.classList.contains('wide') && !document.hidden) {
      refresh();
    }
  }, REFRESH);
}

const byName = (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' });
const byDate = (a, b) => new Date(b.lastModified) - new Date(a.lastModified);

function allDocs() {
  const docs = [];
  const walk = (node) => {
    for (const child of node.children || []) {
      child.isFolder ? walk(child) : docs.push(child);
    }
  };
  walk(state.root);
  return docs;
}

export function hrefOf(id) {
  if (!id || id === 'root') {
    return '/documents';
  }
  return id === RECENT ? '/recent' : '/documents/' + encodeURIComponent(id);
}

// The folders above an item, from My Files or Trash down.
function ancestors(id) {
  const chain = [];
  for (let p = state.parentOf.get(id); p; p = state.parentOf.get(p)) {
    chain.unshift(state.byId.get(p));
  }
  return chain;
}

// --- what the address shows ----------------------------------------------------------

export async function display(frame, route) {
  state.frame = frame;
  state.other = null;
  startRefresh();
  if (!state.root) {
    show(frame.list, el('div', { class: 'empty' }, 'Loading…'));
    show(frame.reader);
    try {
      await ensureLoaded();
    } catch (e) {
      show(frame.list, el('div', { class: 'empty' }, 'Could not load the documents: ' + errorText(e)));
      return;
    }
  }
  place(route);
  redraw();
}

function place(route) {
  state.page = route.page || 0;
  const id = route.id;
  if (!id) {
    state.folder = 'root';
    state.doc = null;
  } else if (id === RECENT) {
    state.folder = RECENT;
    state.doc = null;
  } else {
    const node = state.byId.get(id);
    if (!node) {
      notice('Not found: it may have been deleted', 'error');
      state.folder = 'root';
      state.doc = null;
    } else if (node.isFolder) {
      state.folder = id;
      state.doc = null;
    } else {
      state.doc = id;
      // from Recent or a search, the list stays; otherwise it shows the document's folder
      if (state.folder !== RECENT && !state.term) {
        state.folder = state.parentOf.get(id) || 'root';
      }
    }
  }
  for (let f = state.folder; f && f !== RECENT; f = state.parentOf.get(f)) {
    state.open.add(f);
  }
  sessionStorage.setItem('openFolders', JSON.stringify([...state.open]));
  state.frame.root.classList.toggle('reading', !!state.doc);
}

// --- the sidebar's folders -----------------------------------------------------------

// The folders for the sidebar; other names a page other than the documents, so none is
// marked.  The box is kept and filled again when the list changes.
export function sidebar(other) {
  state.other = other;
  state.sideBox = el('div');
  fillSidebar();
  if (!state.root) {
    ensureLoaded().catch(() => {});
  }
  return state.sideBox;
}

function fillSidebar() {
  const box = state.sideBox;
  if (!box) {
    return;
  }
  if (!state.root) {
    show(box, el('div', { class: 'side-label' }, 'Loading…'));
    return;
  }
  const rows = [sideRow({ id: RECENT, name: 'Recent' }, 0, 'notebook', null),
    el('div', { class: 'side-label' }, 'Folders')];
  addFolder(rows, state.root, 0, 'device');
  addFolder(rows, state.trash, 0, 'trash');
  show(box, rows);
}

function addFolder(rows, node, depth, iconName) {
  const folders = (node.children || []).filter((c) => c.isFolder).sort(byName);
  const isOpen = state.open.has(node.id);
  rows.push(sideRow(node, depth, iconName, folders.length ? (isOpen ? 'down' : 'right') : null));
  if (isOpen) {
    for (const folder of folders) {
      addFolder(rows, folder, depth + 1, 'folder');
    }
  }
}

function sideRow(node, depth, iconName, caret) {
  const active = !state.other && state.folder === node.id;
  const toggle = caret ? (e) => {
    e.preventDefault();
    e.stopPropagation();
    state.open.has(node.id) ? state.open.delete(node.id) : state.open.add(node.id);
    sessionStorage.setItem('openFolders', JSON.stringify([...state.open]));
    fillSidebar();
  } : null;
  const link = el('a', { href: hrefOf(node.id), class: 'side-item' + (active ? ' active' : ''), style: 'padding-left:' + (8 + depth * 14) + 'px' },
    el('span', { class: 'caret', onclick: toggle }, caret ? icon(caret) : ''),
    icon(iconName), el('span', { class: 'name' }, node.name));
  if (!state.indexing || node.id === RECENT || node.id === 'trash') {
    return link;
  }
  return el('div', { class: 'side-row' }, link, indexSwitch(node.id));
}

// --- the list ------------------------------------------------------------------------

// The list's parts that stay while it is shown: the search box keeps its focus as the
// results change under it.
function listParts() {
  const f = state.frame;
  if (f.listParts) {
    return f.listParts;
  }
  const input = el('input', { type: 'search', placeholder: 'Search names and writing', 'aria-label': 'Search',
    oninput: (e) => setTerm(e.target.value) });
  const title = el('div', { class: 'list-title' });
  const items = el('div', { class: 'items' });
  const picker = el('input', { type: 'file', multiple: true, accept: '.pdf,.epub,.zip,.rmdoc', hidden: true,
    onchange: (e) => { upload([...e.target.files]); e.target.value = ''; } });
  show(f.list,
    el('div', { class: 'list-head' },
      el('div', { style: 'display:flex;gap:6px;align-items:center' },
        el('button', { class: 'btn quiet only-narrow', type: 'button', 'aria-label': 'Folders', onclick: f.toggleMenu }, '☰'),
        el('div', { class: 'searchbox', style: 'flex:1' }, icon('search'), input)),
      title),
    items, picker, el('div', { class: 'drop-hint' }, 'Drop to upload here'));

  // files dragged over the list upload into the folder shown
  let depth = 0;
  const hasFiles = (e) => e.dataTransfer && [...e.dataTransfer.types].includes('Files');
  f.list.addEventListener('dragenter', (e) => {
    if (hasFiles(e) && canUpload()) {
      e.preventDefault();
      depth++;
      f.list.classList.add('dragging');
    }
  });
  f.list.addEventListener('dragover', (e) => {
    if (hasFiles(e) && canUpload()) {
      e.preventDefault();
    }
  });
  f.list.addEventListener('dragleave', () => {
    if (--depth <= 0) {
      depth = 0;
      f.list.classList.remove('dragging');
    }
  });
  f.list.addEventListener('drop', (e) => {
    if (!hasFiles(e)) {
      return;
    }
    e.preventDefault();
    depth = 0;
    f.list.classList.remove('dragging');
    if (canUpload()) {
      upload([...e.dataTransfer.files]);
    }
  });
  f.listParts = { input, title, items, picker };
  return f.listParts;
}

function renderList() {
  const parts = listParts();
  if (document.activeElement !== parts.input) {
    parts.input.value = state.term;
  }
  renderTitle(parts.title);
  renderItems(parts.items);
}

function canUpload() {
  return state.folder !== 'trash' && !state.term;
}

function renderTitle(box) {
  if (state.term) {
    show(box, el('h2', {}, 'Search'),
      el('button', { class: 'btn quiet', type: 'button', onclick: () => { listParts().input.value = ''; setTerm(''); } }, 'Clear'));
    return;
  }
  if (state.selecting) {
    show(box, el('h2', {}, state.checked.size + ' selected'),
      el('button', { class: 'btn danger', type: 'button', disabled: !state.checked.size, onclick: () => remove([...state.checked]) }, 'Delete'),
      el('button', { class: 'btn', type: 'button', onclick: () => { state.selecting = false; state.checked.clear(); renderList(); } }, 'Done'));
    return;
  }
  const node = state.folder === RECENT ? { name: 'Recent' } : (state.byId.get(state.folder) || state.root);
  const real = state.folder !== RECENT && state.folder !== 'trash';
  // the name, the folder's switch and the menu; the buttons that add things on a row below,
  // as all of them side by side leave no room for the name
  show(box, el('h2', { title: node.name }, node.name),
    real && state.indexing && el('label', { class: 'index-switch' }, indexSwitch(state.folder), 'Indexed'),
    menu([
      state.folder !== RECENT && { label: 'Sort by date', action: () => setSort('date') },
      state.folder !== RECENT && { label: 'Sort by name', action: () => setSort('name') },
      { label: 'Select…', action: () => { state.selecting = true; renderList(); } },
      real && state.folder !== 'root' && { label: 'Delete this folder', danger: true, action: () => remove([state.folder]) },
    ]),
    state.folder !== 'trash' && el('div', { class: 'list-add' },
      real && el('button', { class: 'btn', type: 'button', onclick: newFolder }, '+ Folder'),
      el('button', { class: 'btn', type: 'button', onclick: () => listParts().picker.click() }, 'Upload'),
      el('button', { class: 'btn', type: 'button', title: 'Add a web page or a PDF by its address', onclick: addLink }, '+ Link')));
}

async function setIndexed(id, on) {
  const next = new Set(state.indexing);
  const under = subfolders(id);
  for (const f of [id, ...under]) {
    on ? next.delete(f) : next.add(f);
  }
  try {
    await request('PUT', '/indexing', { json: { skipped: [...next] } });
  } catch (e) {
    notice('Could not change it: ' + errorText(e), 'error');
    return;
  }
  state.indexing = next;
  const what = '\u201c' + folderName(id) + '\u201d' + (under.length ? ' and its ' + under.length +
    (under.length === 1 ? ' subfolder' : ' subfolders') : '');
  notice(what + (on ? ': read and indexed over the next passes.'
    : ': not indexed now; their documents leave the search within a few minutes.'));
  fillSidebar();
  renderList();
}

function setSort(sort) {
  state.sort = sort;
  localStorage.setItem('sortBy', sort);
  renderList();
}

function renderItems(box) {
  if (state.term) {
    show(box, searchResults());
    return;
  }
  const nodes = folderItems();
  if (!nodes.length) {
    show(box, el('div', { class: 'empty' },
      state.folder === 'trash' ? 'The trash is empty.' : 'Nothing here yet. Drop files here to upload them.'));
    return;
  }
  // Recent mixes the folders: say which one each document is in
  const recent = state.folder === RECENT;
  show(box, nodes.map((node) => itemRow(node, recent ? { where: pathText(node.id) + ' · ' + metaOf(node) } : {})));
}

function folderItems() {
  if (state.folder === RECENT) {
    return allDocs().sort(byDate).slice(0, 300);
  }
  const node = state.byId.get(state.folder) || state.root;
  const children = node.children || [];
  const folders = children.filter((c) => c.isFolder).sort(byName);
  const docs = children.filter((c) => !c.isFolder).sort(state.sort === 'name' ? byName : byDate);
  return folders.concat(docs);
}

function itemRow(node, { snippet, page, where } = {}) {
  const active = !node.isFolder && node.id === state.doc && (!page || page === state.page);
  const check = state.selecting && el('input', { type: 'checkbox', checked: state.checked.has(node.id),
    onclick: (e) => e.stopPropagation(), onchange: () => toggleCheck(node.id) });
  const href = hrefOf(node.id) + (page ? '?page=' + page : '');
  return el('a', { href, class: 'item' + (active ? ' active' : ''),
    onclick: state.selecting ? (e) => { e.preventDefault(); e.stopPropagation(); toggleCheck(node.id); } : null },
    check, icon(iconOf(node)),
    el('div', { class: 'body' },
      el('div', { class: 'title' },
        el('span', { class: 'name' }, node.name),
        el('span', { class: 'when' }, page ? 'page ' + page : when(node.lastModified))),
      el('div', { class: 'meta', title: where }, where || metaOf(node)),
      snippet && el('div', { class: 'snippet' }, marked(snippet))));
}

function toggleCheck(id) {
  state.checked.has(id) ? state.checked.delete(id) : state.checked.add(id);
  renderList();
}

function iconOf(node) {
  if (node.isFolder) {
    return 'folder';
  }
  return { pdf: 'pdf', notebook: 'notebook' }[node.type] || 'file';
}

function metaOf(node) {
  if (node.isFolder) {
    const n = (node.children || []).length;
    return n === 1 ? '1 item' : n + ' items';
  }
  const kind = { notebook: 'Notebook', pdf: 'PDF', epub: 'EPUB' }[node.type] || 'Document';
  return node.size ? kind + ' · ' + formatBytes(node.size) : kind;
}

const timeOfDay = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit' });
const weekday = new Intl.DateTimeFormat(undefined, { weekday: 'short' });
const dayMonth = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' });
const fullDate = new Intl.DateTimeFormat(undefined, { year: 'numeric', month: 'short', day: 'numeric' });

// A date as a notes app shows it: the time today, the weekday this week, else the day.
function when(value) {
  const d = new Date(value);
  if (isNaN(d) || d.getFullYear() < 1990) {
    return '';
  }
  const now = new Date();
  const age = (now - d) / 1000;
  if (age < 60) {
    return 'now';
  }
  if (age < 3600) {
    return Math.floor(age / 60) + ' min';
  }
  if (d.toDateString() === now.toDateString()) {
    return timeOfDay.format(d);
  }
  if (age < 6 * 86400) {
    return weekday.format(d);
  }
  return (d.getFullYear() === now.getFullYear() ? dayMonth : fullDate).format(d);
}

// --- search ----------------------------------------------------------------------------

// Names match as you type; from three letters on, the text index is asked too, once the
// typing pauses.
function setTerm(value) {
  state.term = value;
  state.hits = [];
  clearTimeout(state.searchTimer);
  const q = value.trim();
  state.searching = q.length >= 3;
  const seq = ++state.searchSeq;
  const parts = listParts();
  renderTitle(parts.title);
  renderItems(parts.items);
  if (!state.searching) {
    return;
  }
  state.searchTimer = setTimeout(async () => {
    let hits = [];
    try {
      hits = await getJSON('/search?q=' + encodeURIComponent(q));
    } catch (e) {
      hits = [];
    }
    if (seq !== state.searchSeq) {
      return;
    }
    state.hits = hits || [];
    state.searching = false;
    renderItems(listParts().items);
  }, 350);
}

function searchResults() {
  const term = state.term.trim().toLowerCase();
  const rows = [];
  const named = [...state.byId.values()]
    .filter((n) => n.id !== 'root' && n.id !== 'trash' && n.name.toLowerCase().includes(term))
    .sort(byDate).slice(0, 50);
  if (named.length) {
    rows.push(el('div', { class: 'group-label' }, 'Names'),
      named.map((n) => itemRow(n, { where: pathText(n.id) })));
  }
  // a match in a name the server also sends as page 0: the names above have it
  const hits = state.hits.filter((h) => h.page > 0 && state.byId.has(h.doc));
  if (hits.length) {
    rows.push(el('div', { class: 'group-label' }, 'In the writing and text'),
      hits.map((h) => itemRow(state.byId.get(h.doc), { snippet: h.snippet, page: h.page, where: pathText(h.doc) })));
  }
  if (state.searching) {
    rows.push(el('div', { class: 'empty' }, 'Searching the writing…'));
  } else if (!rows.length) {
    rows.push(el('div', { class: 'empty' }, term.length < 3 ? 'Keep typing to search the writing too.' : 'Nothing found.'));
  }
  return rows;
}

function pathText(id) {
  return ancestors(id).map((n) => n.name).join(' / ');
}

// The snippet's words around the match, the matched words (between \x02 and \x03) marked.
function marked(text) {
  return text.split(/(\x02[^\x03]*\x03)/).map((part) =>
    part.startsWith('\x02') ? el('mark', {}, part.slice(1, -1)) : part);
}

// --- the reader --------------------------------------------------------------------------

function renderReader() {
  const f = state.frame;
  const node = state.doc && state.byId.get(state.doc);
  if (!node) {
    dropReader();
    show(f.reader, el('div', { class: 'empty' }, state.root ? 'Pick a document to read it here.' : ''));
    return;
  }
  const shown = state.shown;
  if (shown.doc === node.id && f.reader.contains(shown.title)) {
    // the same document: keep it open, turn to the page asked for
    shown.title.textContent = shown.title.title = node.name;
    if (shown.frame && state.page && state.page !== shown.page) {
      shown.frame.src = shown.url + '#page=' + state.page;
      shown.page = state.page;
    }
    return;
  }
  dropReader();
  const title = el('h1', { title: node.name }, node.name);
  const body = el('div', { class: 'empty' }, 'Opening…');
  const url = API + '/documents/' + encodeURIComponent(node.id);
  const opening = { doc: node.id, title, body, url, frame: null, page: state.page };
  opening.frame = el('iframe', {
    title: node.name,
    style: 'flex:0;height:0',
    src: url + (state.page ? '#page=' + state.page : ''),
    onload: () => readerLoaded(opening),
  });
  state.shown = opening;
  show(f.reader,
    el('div', { class: 'reader-head' },
      el('a', { href: hrefOf(state.folder), class: 'btn quiet only-narrow', 'aria-label': 'Back' }, '‹'),
      el('div', { class: 'titles' }, title, el('div', { class: 'path' }, pathLinks(node.id))),
      el('button', { class: 'btn', type: 'button', onclick: () => download(node.id, 'pdf') }, 'Download PDF'),
      menu([
        { label: 'Rename…', action: () => rename(node.id) },
        { label: 'Download .rmdoc', action: () => download(node.id, 'rmdoc') },
        { label: 'Delete', danger: true, action: () => remove([node.id]) },
      ])),
    body,
    opening.frame);
}

function readerLoaded(opening) {
  if (state.shown !== opening) {
    return;
  }
  let doc;
  try {
    doc = opening.frame.contentDocument;
  } catch (e) {
    opening.body.remove();
    opening.frame.removeAttribute('style');
    return; // the browser's PDF viewer runs in its own origin
  }
  if (!doc || doc.contentType === 'application/pdf') {
    opening.body.remove();
    opening.frame.removeAttribute('style');
    return;
  }
  let why = ((doc.body && doc.body.textContent) || '').trim();
  try {
    why = JSON.parse(why).error || why;
  } catch (e) {
    // plain text from a proxy or server error
  }
  opening.frame.remove();
  opening.body.textContent = 'Could not open it' + (why ? ': ' + why : '.');
  request('HEAD', '/').catch(() => {});
}

function dropReader() {
  state.shown = { doc: null };
}

function pathLinks(id) {
  const parts = [];
  for (const folder of ancestors(id)) {
    if (parts.length) {
      parts.push(' / ');
    }
    parts.push(el('a', { href: hrefOf(folder.id) }, folder.name));
  }
  return parts;
}

// --- changes ---------------------------------------------------------------------------

// By id, not the node: the list may have been fetched again since the menu was drawn,
// with another name.
async function download(id, type) {
  const node = state.byId.get(id);
  if (!node) {
    return;
  }
  try {
    const blob = await getBlob('/documents/' + encodeURIComponent(node.id) + (type === 'rmdoc' ? '?type=rmdoc' : ''));
    saveBlob(blob, node.name + '.' + type);
  } catch (e) {
    notice('Download failed: ' + errorText(e), 'error');
  }
}

async function rename(id) {
  const old = (state.byId.get(id) || { name: '' }).name;
  const name = (prompt('New name', old) || '').trim();
  if (!name || name === old) {
    return;
  }
  // the server sets the folder with the name: fetch the list, in case the tablet moved it
  await refresh();
  if (!state.byId.has(id)) {
    notice('Could not rename it: it is no longer there', 'error');
    return;
  }
  const parent = state.parentOf.get(id);
  try {
    await request('PUT', '/documents', { json: { documentId: id, name, parentId: parent === 'root' ? '' : parent } });
  } catch (e) {
    notice('Could not rename it: ' + errorText(e), 'error');
    return;
  }
  await refresh();
}

async function remove(ids) {
  const names = ids.map((id) => (state.byId.get(id) || { name: id }).name);
  const question = ids.length === 1 ? 'Delete “' + names[0] + '”?' : 'Delete these ' + ids.length + ' items?';
  if (!ids.length || !confirm(question)) {
    return;
  }
  for (let i = 0; i < ids.length; i++) {
    try {
      await request('DELETE', '/documents/' + encodeURIComponent(ids[i]));
    } catch (e) {
      notice('Could not delete ' + names[i] + ': ' + errorText(e), 'error');
    }
  }
  state.selecting = false;
  state.checked.clear();
  if (ids.includes(state.folder)) {
    const parent = state.parentOf.get(state.folder) || 'root';
    navigate(hrefOf(parent));
  } else if (ids.includes(state.doc)) {
    navigate(hrefOf(state.folder));
  }
  await refresh();
  renderList();
}

async function newFolder() {
  const name = prompt('Name of the new folder');
  if (!name || !name.trim()) {
    return;
  }
  try {
    // the top level is an empty parent to the tablet; 'root' is only the page's name for it
    await request('POST', '/folders', { json: { name: name.trim(), parentId: state.folder === 'root' ? '' : state.folder } });
    await refresh();
  } catch (e) {
    notice('Could not make the folder: ' + errorText(e), 'error');
  }
}

// Upload files into the folder shown (My Files for Recent), a hundred at a time.  A name
// already there asks to replace it.
async function upload(files) {
  if (!files.length) {
    return;
  }
  const parent = state.folder === RECENT ? 'root' : state.folder;
  notice('Uploading ' + files.length + (files.length === 1 ? ' file…' : ' files…'));
  for (let i = 0; i < files.length; i += 100) {
    const batch = files.slice(i, i + 100);
    try {
      await sendFiles(parent, batch);
    } catch (e) {
      if (e.status === 409 && e.body && e.body.docId && confirm(e.message + '\n\nReplace it?')) {
        try {
          await request('DELETE', '/documents/' + encodeURIComponent(e.body.docId));
          await sendFiles(parent, batch);
          continue;
        } catch (e2) {
          notice('Upload failed: ' + errorText(e2), 'error');
        }
      } else if (e.status !== 409) {
        notice('Upload failed: ' + errorText(e), 'error');
      }
      break;
    }
  }
  await refresh();
}

// Add the document at an address to the folder shown: a PDF or an EPUB as it is, any
// other page printed to PDF on the tablet's paper.  The server's fetch service does it.
async function addLink() {
  const url = (prompt('The address of a web page or a PDF, to add here:') || '').trim();
  if (!url) {
    return;
  }
  const parent = state.folder === RECENT ? 'root' : state.folder;
  notice('Fetching ' + url + '\u2026');
  try {
    const doc = await request('POST', '/documents/link', { json: { url, parent } }).then((r) => r.json());
    notice('Added \u201c' + doc.Name + '\u201d');
  } catch (e) {
    notice('Could not add it: ' + errorText(e), 'error');
    return;
  }
  await refresh();
}

// The server reads a file's kind from its extension, in lower case only.
function sendFiles(parent, files) {
  const form = new FormData();
  form.append('parent', parent);
  for (const f of files) {
    const dot = f.name.lastIndexOf('.');
    const name = dot < 0 ? f.name : f.name.slice(0, dot) + f.name.slice(dot).toLowerCase();
    form.append('file', new File([f], name, { type: f.type }));
  }
  return request('POST', '/documents/upload', { form });
}
