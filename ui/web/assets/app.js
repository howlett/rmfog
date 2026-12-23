// rmfog's web page: the frame (sidebar, list, reader), the address bar's pages,
// logging in and out, and the small pages.  The documents are library.js's; admin,
// integrations and screen share load from their own files when first opened.
import { el, show, request, getJSON, notice, errorText, icon, onLoggedOut } from './lib.js';
import * as library from './library.js';

const root = document.getElementById('app');
let user = storedUser();
let frame = null;       // the panes, built once logged in
let page = null;        // the page shown in the wide pane: {name, cleanup}
let requestsTimer = null;

// The login token's claims (UserID, Email, Roles, exp), as the server signed them.
function claimsOf(token) {
  const part = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
  const padded = part + '='.repeat((4 - (part.length % 4)) % 4);
  const bytes = Uint8Array.from(atob(padded), (c) => c.charCodeAt(0));
  return JSON.parse(new TextDecoder().decode(bytes));
}

function storedUser() {
  try {
    const u = JSON.parse(localStorage.getItem('currentUser'));
    if (u && (!u.exp || u.exp * 1000 > Date.now())) {
      return u;
    }
  } catch (e) {
    // nothing stored, or not ours
  }
  return null;
}

export function currentUser() {
  return user;
}

function isAdmin() {
  return !!(user && user.Roles && user.Roles.includes('Admin'));
}

function forgetUser() {
  user = null;
  frame = null;
  page = null;
  localStorage.removeItem('currentUser');
  localStorage.removeItem('authToken');
  clearInterval(requestsTimer);
}

onLoggedOut(() => {
  if (user) {
    forgetUser();
    notice('Logged out: log in again', 'error');
    navigate('/login', { replace: true });
  }
});

// --- the address bar ---------------------------------------------------------------

const ROUTES = [
  [/^\/?$/, () => ({ name: 'library', id: null })],
  [/^\/documents\/?$/, () => ({ name: 'library', id: null })],
  [/^\/documents\/([^/]+)\/?$/, (m) => ({ name: 'library', id: decodeURIComponent(m[1]) })],
  [/^\/recent\/?$/, () => ({ name: 'library', id: 'recent' })],
  [/^\/(connect|pair|pair\/app)\/?$/, () => ({ name: 'connect' })],
  [/^\/profile\/?$/, () => ({ name: 'profile' })],
  [/^\/integrations\/?$/, () => ({ name: 'integrations' })],
  [/^\/screenshare\/?$/, () => ({ name: 'screenshare' })],
  [/^\/admin\/?$/, () => ({ name: 'admin' })],
  [/^\/login\/?$/, () => ({ name: 'login' })],
];

function routeOf(location) {
  for (const [pattern, make] of ROUTES) {
    const m = location.pathname.match(pattern);
    if (m) {
      const route = make(m);
      route.page = parseInt(new URLSearchParams(location.search).get('page'), 10) || 0;
      return route;
    }
  }
  return { name: 'missing' };
}

export function navigate(path, { replace = false } = {}) {
  if (path !== location.pathname + location.search) {
    history[replace ? 'replaceState' : 'pushState'](null, '', path);
  }
  render();
}

window.addEventListener('popstate', render);

// links within the page move in it, without loading it again
document.addEventListener('click', (e) => {
  const a = e.target.closest('a[href]');
  if (!a || a.target || a.hasAttribute('download') || e.button !== 0 ||
      e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) {
    return;
  }
  const url = new URL(a.href);
  if (url.origin !== location.origin || url.pathname.startsWith('/ui/api')) {
    return;
  }
  e.preventDefault();
  if (frame) {
    frame.root.classList.remove('menu-open');
  }
  navigate(url.pathname + url.search);
});

function render() {
  const route = routeOf(location);
  if (route.name === 'login') {
    return user ? navigate('/documents', { replace: true }) : showLogin();
  }
  if (!user) {
    sessionStorage.setItem('afterLogin', location.pathname + location.search);
    return navigate('/login', { replace: true });
  }
  if (!frame) {
    buildFrame();
  }
  renderSidebar(route);

  if (route.name === 'library') {
    leavePage();
    frame.root.classList.remove('wide');
    library.display(frame, route);
    return;
  }
  frame.root.classList.add('wide');
  frame.root.classList.remove('reading');
  if (page && page.name === route.name) {
    return;
  }
  leavePage();
  page = { name: route.name, cleanup: null };
  const pages = { connect: showConnect, profile: showProfile, missing: showMissing };
  if (pages[route.name]) {
    page.cleanup = pages[route.name](frame.page);
  } else {
    showLoaded(route.name, frame.page);
  }
}

function leavePage() {
  if (page && page.cleanup) {
    page.cleanup();
  }
  page = null;
}

// Admin, integrations and screen share are their own files, fetched when first opened.
async function showLoaded(name, container) {
  show(container, el('p', { class: 'lead' }, 'Loading…'));
  const shown = page;
  try {
    const module = await import('./' + name + '.js');
    if (page === shown) {
      page.cleanup = module.render(container, { user, isAdmin: isAdmin(), navigate });
    }
  } catch (e) {
    show(container, el('h1', {}, 'Not here'), el('p', { class: 'lead' }, errorText(e)));
  }
}

// --- the frame -----------------------------------------------------------------------

function buildFrame() {
  const f = {
    root: el('div', { class: 'frame' }),
    banner: el('div', { class: 'banner' }),
    sidebar: el('nav', { class: 'sidebar' }),
    list: el('section', { class: 'list' }),
    reader: el('section', { class: 'reader' }),
    page: el('main', { class: 'page' }),
  };
  // on a phone, the wide pages have no list with its folders button: this one opens the sidebar
  f.menuButton = el('button', { class: 'btn quiet menu-button', type: 'button', 'aria-label': 'Folders and pages',
    onclick: () => f.root.classList.toggle('menu-open') }, '\u2630');
  f.root.append(f.banner, f.sidebar, f.list, f.reader, f.page, f.menuButton);
  show(root, f.root);
  frame = f;
  frame.toggleMenu = () => f.root.classList.toggle('menu-open');
  watchRequests();
}

function renderSidebar(route) {
  // on a library page, library.js marks the folder shown; on others, the page's link
  const active = route.name === 'library' ? null : route.name;
  const link = (href, name, iconName, isActive) =>
    el('a', { href, class: 'side-item' + (isActive ? ' active' : '') }, icon(iconName), el('span', { class: 'name' }, name));
  show(frame.sidebar,
    el('div', { class: 'brand' }, el('a', { href: '/documents' }, 'rmfog')),
    el('div', { class: 'section grow' }, library.sidebar(active)),
    el('div', { class: 'section' },
      link('/connect', 'Connect a device', 'device', active === 'connect'),
      link('/integrations', 'Integrations', 'refresh', active === 'integrations'),
      link('/screenshare', 'Screen share', 'notebook', active === 'screenshare'),
      isAdmin() && link('/admin', 'Admin', 'folder', active === 'admin')),
    el('div', { class: 'account' },
      el('div', { class: 'who', title: user.Email || '' }, user.UserID),
      link('/profile', 'Profile', 'file', active === 'profile'),
      el('a', { href: '#', class: 'side-item', onclick: (e) => { e.preventDefault(); e.stopPropagation(); logout(); } },
        icon('logout'), el('span', { class: 'name' }, 'Log out'))));
}

// A tablet asking to reset its passcode shows at the top until approved or dismissed.
function watchRequests() {
  const load = () => getJSON('/passcode/resets').then(showRequests).catch(() => {});
  load();
  clearInterval(requestsTimer);
  requestsTimer = setInterval(load, 5000);
}

function showRequests(list) {
  if (!frame) {
    return;
  }
  const act = (method, path) => request(method, path)
    .then(() => getJSON('/passcode/resets').then(showRequests))
    .catch((e) => notice(errorText(e), 'error'));
  show(frame.banner, (list || []).map((r) =>
    el('div', { class: 'request' },
      el('div', { class: 'what' },
        el('strong', {}, 'Passcode reset requested'), ' by ', r.DeviceName || 'a device',
        el('br'), el('small', {}, r.DeviceID, ' · ', new Date(r.Created).toLocaleString())),
      el('button', { class: 'btn', onclick: () => act('DELETE', '/passcode/resets/' + r.RequestID) }, 'Dismiss'),
      el('button', { class: 'btn primary', onclick: () => act('POST', '/passcode/resets/' + r.RequestID + '/approve') }, 'Approve'))));
}

// --- logging in and out --------------------------------------------------------------

function showLogin() {
  frame = null;
  const error = el('div', { class: 'form-error' });
  const name = el('input', { type: 'text', id: 'username', autocomplete: 'username', autofocus: true });
  const password = el('input', { type: 'password', id: 'password', autocomplete: 'current-password' });
  const button = el('button', { class: 'btn primary', type: 'submit' }, 'Log in');
  const form = el('form', { class: 'card', onsubmit: async (e) => {
    e.preventDefault();
    button.disabled = true;
    error.textContent = '';
    try {
      const pw = password.value;
      const r = await request('POST', '/login', { json: { email: name.value, password: pw } });
      user = claimsOf(await r.text());
      localStorage.setItem('currentUser', JSON.stringify(user));
      const after = sessionStorage.getItem('afterLogin') || '/documents';
      sessionStorage.removeItem('afterLogin');
      navigate(after === '/login' ? '/documents' : after, { replace: true });
    } catch (err) {
      // the server answers a wrong password as it does a lost login: 401
      error.textContent = err.status === 401 ? 'Wrong user or password.' : errorText(err) || 'Could not log in';
      button.disabled = false;
    }
  } },
    el('h1', {}, 'rmfog'),
    el('div', { class: 'field' }, el('label', { for: 'username' }, 'User'), name),
    el('div', { class: 'field' }, el('label', { for: 'password' }, 'Password'), password),
    error, button);
  show(root, el('div', { class: 'login' }, form));
  name.focus();
}

async function logout() {
  await fetch('/ui/api/logout').catch(() => {});
  forgetUser();
  navigate('/login');
}

// --- the small pages -----------------------------------------------------------------

function showConnect(container) {
  const code = el('div', { class: 'code' }, '…');
  const newCode = () => {
    code.textContent = '…';
    getJSON('/newcode').then((c) => { code.textContent = c; })
      .catch((e) => { code.textContent = ''; notice(errorText(e), 'error'); });
  };
  show(container,
    el('h1', {}, 'Connect a device'),
    el('p', { class: 'lead' }, 'Enter this one-time code on the tablet or the reMarkable app to pair it with this cloud.'),
    el('div', { class: 'card' }, code,
      el('button', { class: 'btn', onclick: newCode }, icon('refresh'), 'New code')));
  newCode();
  return null;
}

function showProfile(container) {
  const current = el('input', { type: 'password', autocomplete: 'current-password' });
  const fresh = el('input', { type: 'password', autocomplete: 'new-password' });
  const again = el('input', { type: 'password', autocomplete: 'new-password' });
  const error = el('div', { class: 'form-error' });
  const field = (label, input) => el('div', { class: 'field' }, el('label', {}, label), input);
  const form = el('form', { class: 'card', onsubmit: async (e) => {
    e.preventDefault();
    error.textContent = '';
    if (!current.value || !fresh.value) {
      error.textContent = 'Fill in the current and the new password.';
      return;
    }
    if (fresh.value !== again.value) {
      error.textContent = 'The new password and its repeat differ.';
      return;
    }
    try {
      const now = current.value;
      const next = fresh.value;
      await request('POST', '/profile', { json: { userid: user.UserID, currentPassword: now, newPassword: next } });
      notice('Password changed: log in with the new one');
      logout();
    } catch (err) {
      error.textContent = errorText(err);
    }
  } },
    field('Current password', current), field('New password', fresh), field('New password again', again),
    error, el('button', { class: 'btn primary', type: 'submit' }, 'Change password'));
  show(container,
    el('h1', {}, 'Profile'),
    el('p', { class: 'lead' }, user.UserID, user.Email ? ' · ' + user.Email : ''),
    el('h2', {}, 'Password'), form);
  return null;
}

function showMissing(container) {
  show(container, el('h1', {}, 'Nothing here'),
    el('p', { class: 'lead' }, el('a', { href: '/documents' }, 'Back to the documents')));
  return null;
}

render();
