// Integrations: the storage, messaging and calendar services the tablet reaches through
// this cloud.  Add, change and delete them; browse a storage one's files and download them.
import { el, show, request, getJSON, getBlob, notice, errorText, icon, formatBytes, formatDate, saveBlob } from './lib.js';

// The kinds the server knows, in the order the form offers them.
const KINDS = [
  ['webdav', 'WebDAV'],
  ['ftp', 'FTP'],
  ['dropbox', 'Dropbox'],
  ['localfs', 'Directory on the server'],
  ['webhook', 'Messaging webhook'],
  ['ics', 'ICS calendar'],
];

// The kinds whose files can be browsed.
const STORAGE = ['webdav', 'ftp', 'dropbox', 'localfs'];

// What each kind is set up with: [key, label, input type, placeholder].
const IGNORE_TLS = ['insecure', 'Ignore TLS certificate errors', 'checkbox'];
const SETTINGS = {
  webdav: [['address', 'Server address', 'text', 'https://example.com/dav'],
    ['username', 'User', 'text'], ['password', 'Password', 'password'], IGNORE_TLS],
  ftp: [['address', 'Server address', 'text', 'ftp://example.com'],
    ['username', 'User', 'text'], ['password', 'Password', 'password'],
    ['activetransfers', 'Use active transfers', 'checkbox']],
  dropbox: [['accesstoken', 'Access token', 'text']],
  localfs: [['path', 'Directory', 'text', '/srv/documents']],
  webhook: [['endpoint', 'Endpoint', 'text', 'https://automation.example.com/webhook/0123-456789-abc']],
  ics: [['address', 'Calendar address', 'text', 'https://example.com/calendar.ics'], IGNORE_TLS],
};

const kindName = (kind) => (KINDS.find(([k]) => k === kind) || [kind, kind])[1];

export function render(container) {
  const form = el('div');       // the new or edit form, when one is open
  const list = el('div', {}, el('p', { class: 'empty' }, 'Loading…'));
  const files = el('section');  // the file browser, when one is open
  let integrations = [];

  const load = async () => {
    try {
      integrations = (await getJSON('/integrations')) || [];
    } catch (e) {
      show(list, el('p', { class: 'form-error' }, 'Could not load the integrations: ' + errorText(e)));
      return;
    }
    if (!integrations.length) {
      show(list, el('p', { class: 'empty' }, 'No integrations yet.'));
      return;
    }
    show(list, el('div', { class: 'table-wrap' }, el('table', { class: 'grid' },
      el('thead', {}, el('tr', {}, el('th', {}, 'Name'), el('th', {}, 'Kind'), el('th', {}, 'Where'), el('th'))),
      el('tbody', {}, integrations.map((i) => el('tr', {},
        el('td', {}, i.Name),
        el('td', {}, kindName(i.Provider)),
        el('td', { class: 'where' }, i.Address || i.Path || i.Endpoint || ''),
        el('td', {}, el('div', { class: 'row-actions' },
          STORAGE.includes(i.Provider) &&
            el('button', { class: 'btn', type: 'button', onclick: () => browse(files, i) }, 'Browse'),
          el('button', { class: 'btn', type: 'button', onclick: () => edit(i) }, 'Edit'),
          el('button', { class: 'btn danger', type: 'button', onclick: () => remove(i) }, 'Delete')))))))));
  };

  const close = () => show(form);

  const add = () => {
    const values = { name: '', provider: 'webdav' };
    const error = el('div', { class: 'form-error' });
    const submit = async (e) => {
      e.preventDefault();
      error.textContent = '';
      if (!values.name.trim()) {
        error.textContent = 'Give it a name.';
        return;
      }
      try {
        await request('POST', '/integrations', { json: bodyOf(values) });
        notice('Added ' + values.name.trim());
        close();
        load();
      } catch (err) {
        showError(error, errorText(err));
      }
    };
    const name = nameInput(values);
    show(form, el('form', { class: 'card', autocomplete: 'off', onsubmit: submit },
      el('h3', {}, 'New integration'),
      field('Name', name), kindFields(values), error,
      el('div', { class: 'buttons' }, el('button', { class: 'btn primary', type: 'submit' }, 'Add'),
        el('button', { class: 'btn', type: 'button', onclick: close }, 'Cancel'))));
    name.focus();
  };

  const edit = (integration) => {
    const values = valuesOf(integration);
    const error = el('div', { class: 'form-error' });
    const submit = async (e) => {
      e.preventDefault();
      error.textContent = '';
      if (!values.name.trim()) {
        error.textContent = 'Give it a name.';
        return;
      }
      try {
        const body = bodyOf(values);
        body.id = integration.ID;
        await request('PUT', '/integrations/' + encodeURIComponent(integration.ID), { json: body });
        notice('Changed ' + body.name);
        close();
        load();
      } catch (err) {
        showError(error, errorText(err));
      }
    };
    const name = nameInput(values);
    show(form, el('form', { class: 'card', autocomplete: 'off', onsubmit: submit },
      el('h3', {}, 'Change ' + integration.Name),
      field('Id', el('input', { type: 'text', value: integration.ID, disabled: true })),
      field('Name', name), kindFields(values), error,
      el('div', { class: 'buttons' }, el('button', { class: 'btn primary', type: 'submit' }, 'Save'),
        el('button', { class: 'btn', type: 'button', onclick: close }, 'Cancel'))));
    name.focus();
  };

  const remove = async (integration) => {
    if (!confirm('Delete the integration “' + integration.Name + '”?')) {
      return;
    }
    try {
      await request('DELETE', '/integrations/' + encodeURIComponent(integration.ID));
      notice('Deleted ' + integration.Name);
      if (files.dataset.id === integration.ID) {
        show(files);
      }
      close();
      load();
    } catch (e) {
      notice('Could not delete ' + integration.Name + ': ' + errorText(e), 'error');
    }
  };

  show(container,
    el('h1', {}, 'Integrations'),
    el('p', { class: 'lead' }, 'Services the tablet reaches through this cloud: storage to open and save files, ',
      'webhooks to send pages to, calendars to show.'),
    el('div', { class: 'section-head' }, el('h2', {}, 'Your integrations'),
      el('button', { class: 'btn primary', type: 'button', onclick: add }, '+ New integration')),
    form, list, files);
  load();
  return null;
}

// --- the form ------------------------------------------------------------------------

function field(label, input) {
  return el('div', { class: 'field' }, el('label', {}, label), input);
}

// The server refuses a directory with a sentence, a blank line, then the lines to put
// in the profile file: those show as they are, to copy.
function showError(box, message) {
  const cut = message.indexOf('\n\n');
  show(box, cut < 0 ? message : [message.slice(0, cut), el('pre', { class: 'lines' }, message.slice(cut + 2).trim())]);
}

function nameInput(values) {
  return el('input', { type: 'text', name: 'name', value: values.name, placeholder: 'Integration name',
    oninput: (e) => { values.name = e.target.value; } });
}

// The server sends an integration with its settings capitalised (Name, Address); the
// form keeps them under the lower-case keys it sends back.
function valuesOf(integration) {
  const values = {};
  for (const [key, value] of Object.entries(integration)) {
    values[key.toLowerCase()] = value;
  }
  values.name = values.name || '';
  return values;
}

// What the server is sent: the name, the kind and that kind's settings.
function bodyOf(values) {
  const body = { name: values.name.trim(), provider: values.provider };
  for (const [key, , type] of SETTINGS[values.provider] || []) {
    body[key] = type === 'checkbox' ? !!values[key] : (values[key] || '').trim();
  }
  return body;
}

// The kind, and the settings of the kind picked; picking another keeps what was typed.
function kindFields(values) {
  const settings = el('div');
  const select = el('select', { name: 'provider', onchange: () => {
    values.provider = select.value;
    show(settings, settingFields(values));
  } }, KINDS.map(([value, label]) => el('option', { value }, label)));
  if (!SETTINGS[values.provider]) {
    // a kind set up by hand that the page has no form for
    select.append(el('option', { value: values.provider }, values.provider));
  }
  select.value = values.provider;
  show(settings, settingFields(values));
  return [field('Kind', select), settings];
}

function settingFields(values) {
  const rows = (SETTINGS[values.provider] || []).map(([key, label, type, placeholder]) => {
    if (type === 'checkbox') {
      return el('label', { class: 'check' },
        el('input', { type: 'checkbox', name: key, checked: !!values[key],
          onchange: (e) => { values[key] = e.target.checked; } }), label);
    }
    return field(label, el('input', { type, name: key, placeholder, value: values[key] || '',
      autocomplete: type === 'password' ? 'new-password' : 'off',
      oninput: (e) => { values[key] = e.target.value; } }));
  });
  if (values.provider === 'localfs') {
    rows.push(el('p', { class: 'hint' }, 'The server does not let this page add or change a directory: ',
      'it answers with the lines to put in your user profile file by hand.'));
  }
  return rows;
}

// --- browsing a storage integration --------------------------------------------------

function browse(box, integration) {
  const trail = [{ id: 'root', name: integration.Name }];
  const crumbs = el('div', { class: 'crumbs' });
  const list = el('div');
  let seq = 0;

  const open = async () => {
    const mine = ++seq;
    const folder = trail[trail.length - 1];
    show(crumbs, trail.map((f, i) => i === trail.length - 1 ? el('strong', {}, f.name) :
      [el('button', { class: 'link', type: 'button', onclick: () => { trail.length = i + 1; open(); } }, f.name), ' / ']));
    show(list, el('p', { class: 'empty' }, 'Loading…'));
    let data;
    try {
      data = await getJSON('/integrations/' + encodeURIComponent(integration.ID) + '/explore/' + encodeURIComponent(folder.id));
    } catch (e) {
      if (mine === seq) {
        show(list, el('p', { class: 'form-error' }, 'Could not list the files: ' + errorText(e)));
      }
      return;
    }
    if (mine !== seq) {
      return;
    }
    const byName = (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' });
    const folders = (data.subFolders || []).sort(byName);
    const docs = (data.files || []).sort(byName);
    if (!folders.length && !docs.length) {
      show(list, el('p', { class: 'empty' }, 'No folders, PDFs or EPUBs here.'));
      return;
    }
    show(list, el('div', { class: 'table-wrap' }, el('table', { class: 'grid files' },
      el('thead', {}, el('tr', {}, el('th', {}, 'Name'), el('th', {}, 'Size'), el('th', {}, 'Changed'), el('th'))),
      el('tbody', {},
        folders.map((f) => el('tr', {},
          el('td', {}, el('button', { class: 'link', type: 'button', onclick: () => { trail.push({ id: f.id, name: f.name }); open(); } },
            icon('folder'), f.name)),
          el('td'), el('td'), el('td'))),
        docs.map((f) => el('tr', {},
          el('td', {}, el('span', { class: 'file-name' }, icon(f.fileExtension === 'pdf' ? 'pdf' : 'file'), fileName(f))),
          el('td', {}, formatBytes(f.size)),
          el('td', {}, formatDate(f.dateChanged)),
          el('td', {}, el('div', { class: 'row-actions' },
            el('button', { class: 'btn', type: 'button', onclick: () => download(integration, f) }, 'Download')))))))));
  };

  box.dataset.id = integration.ID;
  show(box,
    el('div', { class: 'section-head' }, el('h2', {}, 'Files in ' + integration.Name),
      el('button', { class: 'btn', type: 'button', onclick: () => { delete box.dataset.id; show(box); } }, 'Close')),
    crumbs, list);
  box.scrollIntoView({ block: 'nearest' });
  open();
}

function fileName(f) {
  return f.fileExtension ? f.name + '.' + f.fileExtension : f.name;
}

async function download(integration, f) {
  try {
    const blob = await getBlob('/integrations/' + encodeURIComponent(integration.ID) + '/download/' + encodeURIComponent(f.id));
    saveBlob(blob, fileName(f));
  } catch (e) {
    notice('Download failed: ' + errorText(e), 'error');
  }
}
