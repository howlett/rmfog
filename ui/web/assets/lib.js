// What every part of the page shares: the server's API, building elements, notices,
// icons.  No libraries: the browser has all this.

export const API = '/ui/api';

export class ApiError extends Error {
  constructor(message, status, body) {
    super(message);
    this.status = status;
    this.body = body;
  }
}

// what to do when the server says the login is gone; app.js sets it
let loggedOut = () => {};
export function onLoggedOut(fn) {
  loggedOut = fn;
}

// A request to the API.  json goes as a JSON body, form as multipart.  Throws ApiError
// with the server's message when it answers with an error.
export async function request(method, path, { json, form } = {}) {
  const options = { method, headers: {} };
  if (json !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(json);
  }
  if (form) {
    options.body = form;
  }
  const r = await fetch(API + path, options);
  if (r.status === 401) {
    loggedOut();
    throw new ApiError('Not logged in', 401);
  }
  if (!r.ok) {
    let message = r.statusText || String(r.status);
    let body = null;
    const type = r.headers.get('Content-Type') || '';
    if (type.startsWith('application/json')) {
      body = await r.json().catch(() => null);
      if (body && body.error) {
        message = body.error;
      }
    } else {
      const text = await r.text().catch(() => '');
      if (text) {
        message = text;
      }
    }
    throw new ApiError(message, r.status, body);
  }
  return r;
}

export const getJSON = (path) => request('GET', path).then((r) => r.json());
export const getBlob = (path) => request('GET', path).then((r) => r.blob());

// An element: el('a', {href: '/x', class: 'y', onclick: f}, 'text', child, ...).  Strings
// become text, never HTML, so names from the server cannot inject anything.
export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === undefined || value === null || value === false) {
      continue;
    }
    if (key.startsWith('on')) {
      node.addEventListener(key.slice(2), value);
    } else if (key === 'class') {
      node.className = value;
    } else if (key in node && typeof value !== 'string') {
      node[key] = value;
    } else {
      node.setAttribute(key, value === true ? '' : value);
    }
  }
  append(node, children);
  return node;
}

function append(node, children) {
  for (const child of children) {
    if (child === undefined || child === null || child === false) {
      continue;
    }
    if (Array.isArray(child)) {
      append(node, child);
    } else {
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
  }
}

// Replace what a container shows.
export function show(container, ...children) {
  container.replaceChildren();
  append(container, children);
}

// A short notice in the corner, gone after a few seconds.
export function notice(message, kind = 'info') {
  let box = document.getElementById('notices');
  if (!box) {
    box = el('div', { id: 'notices' });
    document.body.append(box);
  }
  const item = el('div', { class: 'notice ' + kind, role: 'status' }, message);
  box.append(item);
  setTimeout(() => item.remove(), kind === 'error' ? 6000 : 2500);
}

export function errorText(e) {
  return e && e.message ? e.message : String(e);
}

export function formatBytes(bytes) {
  if (!bytes) {
    return '0 bytes';
  }
  const units = ['bytes', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  return parseFloat((bytes / Math.pow(1024, i)).toFixed(1)) + ' ' + units[i];
}

export function formatDate(value) {
  const d = new Date(value);
  return isNaN(d) ? '' : d.toLocaleString();
}

// Save a blob as a file, as a download would.
export function saveBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = el('a', { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

// The few icons the page uses, as SVG of our own (16x16, drawn with currentColor).
const ICONS = {
  folder: '<path d="M1.5 3h4l1.5 1.5h7.5v9h-13z" fill="none" stroke="currentColor"/>',
  file: '<path d="M3.5 1.5h6l3 3v10h-9z M9.5 1.5v3h3" fill="none" stroke="currentColor"/>',
  notebook: '<path d="M3.5 1.5h9v13h-9z M5.5 4.5h5 M5.5 7h5 M5.5 9.5h3" fill="none" stroke="currentColor"/>',
  pdf: '<path d="M3.5 1.5h6l3 3v10h-9z M9.5 1.5v3h3" fill="none" stroke="currentColor"/><text x="8" y="12" font-size="4.5" text-anchor="middle" fill="currentColor" font-family="sans-serif">PDF</text>',
  device: '<path d="M3.5 1.5h9v13h-9z M7 12.5h2" fill="none" stroke="currentColor"/>',
  trash: '<path d="M2.5 4h11 M6 4V2.5h4V4 M4 4l.7 10h6.6L12 4" fill="none" stroke="currentColor"/>',
  search: '<circle cx="6.5" cy="6.5" r="4.5" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M10 10l4.5 4.5" stroke="currentColor" stroke-width="1.5"/>',
  refresh: '<path d="M13 8a5 5 0 1 1-1.5-3.5 M11.5 1.5v3h-3" fill="none" stroke="currentColor" stroke-width="1.3"/>',
  right: '<path d="M6 4l4 4-4 4" fill="none" stroke="currentColor" stroke-width="1.5"/>',
  down: '<path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.5"/>',
  logout: '<path d="M6.5 2.5h-4v11h4 M10 5l3 3-3 3 M13 8H6" fill="none" stroke="currentColor" stroke-width="1.3"/>',
};

export function icon(name) {
  const span = el('span', { class: 'icon', 'aria-hidden': 'true' });
  // a constant of this file, never data from the server
  span.innerHTML = '<svg viewBox="0 0 16 16" width="16" height="16">' + (ICONS[name] || ICONS.file) + '</svg>';
  return span;
}

// A "more" button opening a short menu: entries [{label, action, danger}], falsy ones left out.
export function menu(entries) {
  const box = el('div', { class: 'menu' });
  const toggle = el('button', { class: 'btn quiet', type: 'button', 'aria-label': 'More', onclick: (e) => {
    e.stopPropagation();
    closeMenus(box);
    box.classList.toggle('open');
  } }, '\u22ef');
  const items = el('div', { class: 'menu-items' }, entries.filter(Boolean).map((entry) =>
    el('button', { type: 'button', class: entry.danger ? 'danger' : '', onclick: (e) => {
      e.stopPropagation();
      box.classList.remove('open');
      entry.action();
    } }, entry.label)));
  box.append(toggle, items);
  return box;
}

function closeMenus(except) {
  document.querySelectorAll('.menu.open').forEach((m) => {
    if (m !== except) {
      m.classList.remove('open');
    }
  });
}

document.addEventListener('click', () => closeMenus(null));
