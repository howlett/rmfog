// The admin page: the users of this cloud (add one, change an email or password, delete
// one) and the page templates the exports draw under the writing (add, remove).
import { el, show, request, getJSON, notice, errorText, formatDate } from './lib.js';

export function render(container, { user, isAdmin }) {
  if (!isAdmin) {
    show(container, el('h1', {}, 'Admin'), el('p', { class: 'lead' }, 'Only an admin can see this page.'));
    return null;
  }
  const users = el('section');
  const templates = el('section');
  show(container,
    el('h1', {}, 'Admin'),
    el('p', { class: 'lead' }, 'The users of this cloud, and the page templates the exports draw.'),
    users, templates);
  showUsers(users, user);
  showTemplates(templates);
  return null;
}

function field(label, input, hint) {
  return el('div', { class: 'field' }, el('label', {}, label), input, hint && el('small', { class: 'hint' }, hint));
}

function buttons(...children) {
  return el('div', { class: 'buttons' }, children);
}

// A date from the server, or nothing for Go's zero time.
function dateOf(value) {
  const d = new Date(value);
  return isNaN(d) || d.getFullYear() < 1990 ? '' : formatDate(d);
}

// --- users ---------------------------------------------------------------------------

function showUsers(box, me) {
  const form = el('div');       // the new or edit form, when one is open
  const list = el('div', {}, el('p', { class: 'empty' }, 'Loading…'));
  let users = [];

  const load = async () => {
    try {
      users = (await getJSON('/users')) || [];
    } catch (e) {
      show(list, el('p', { class: 'form-error' }, 'Could not load the users: ' + errorText(e)));
      return;
    }
    show(list, table());
  };

  const table = () => {
    // most users have no name: the column shows only when one has
    const named = users.some((u) => u.name);
    return el('div', { class: 'table-wrap' }, el('table', { class: 'grid' },
      el('thead', {}, el('tr', {},
        el('th', {}, 'User'), el('th', {}, 'Email'), named && el('th', {}, 'Name'),
        el('th', {}, 'Role'), el('th', {}, 'Created'), el('th'))),
      el('tbody', {}, users.map((u) => el('tr', {},
        el('td', {}, u.userid), el('td', {}, u.email), named && el('td', {}, u.name),
        el('td', {}, u.isAdmin ? 'Admin' : 'User'), el('td', {}, dateOf(u.CreatedAt)),
        el('td', {}, el('div', { class: 'row-actions' },
          el('button', { class: 'btn', type: 'button', onclick: () => editUser(u) }, 'Edit'),
          // the server refuses to delete the user logged in
          el('button', { class: 'btn danger', type: 'button', disabled: u.userid === me.UserID,
            title: u.userid === me.UserID ? 'You cannot delete yourself' : null,
            onclick: () => remove(u) }, 'Delete'))))))));
  };

  const newUser = () => {
    const id = el('input', { type: 'text', autocomplete: 'off', required: true });
    const email = el('input', { type: 'email', autocomplete: 'off', required: true });
    const pw = el('input', { type: 'password', autocomplete: 'new-password', required: true });
    const error = el('div', { class: 'form-error' });
    const submit = async (e) => {
      e.preventDefault();
      error.textContent = '';
      const name = id.value.trim();
      // adding a user the server has already would replace them, admin rights and all
      if (users.some((u) => u.userid === name)) {
        error.textContent = 'There is a user “' + name + '” already: edit them instead.';
        return;
      }
      try {
        const word = pw.value;
        await request('POST', '/users', { json: { userid: name, email: email.value.trim(), newpassword: word } });
        notice('Added ' + name);
        show(form);
        load();
      } catch (err) {
        error.textContent = errorText(err);
      }
    };
    show(form, el('form', { class: 'card', onsubmit: submit },
      el('h3', {}, 'New user'),
      field('User', id), field('Email', email), field('Password', pw), error,
      buttons(el('button', { class: 'btn primary', type: 'submit' }, 'Add user'),
        el('button', { class: 'btn', type: 'button', onclick: () => show(form) }, 'Cancel'))));
    id.focus();
  };

  const editUser = (u) => {
    // text, not email: users made on the command line have their id as their email
    const email = el('input', { type: 'text', autocomplete: 'off', value: u.email || '' });
    const pw = el('input', { type: 'password', autocomplete: 'new-password' });
    const error = el('div', { class: 'form-error' });
    const submit = async (e) => {
      e.preventDefault();
      error.textContent = '';
      if (!email.value.trim()) {
        error.textContent = 'Fill in the email.';
        return;
      }
      try {
        const word = pw.value;
        await request('PUT', '/users', { json: { userid: u.userid, email: email.value.trim(), newpassword: word } });
        notice('Changed ' + u.userid + (word ? ', with a new password' : ''));
        show(form);
        load();
      } catch (err) {
        error.textContent = errorText(err);
      }
    };
    show(form, el('form', { class: 'card', onsubmit: submit },
      el('h3', {}, 'Change ' + u.userid),
      field('Email', email), field('New password', pw, 'Leave it empty to keep the password.'), error,
      buttons(el('button', { class: 'btn primary', type: 'submit' }, 'Save'),
        el('button', { class: 'btn', type: 'button', onclick: () => show(form) }, 'Cancel'))));
    email.focus();
  };

  const remove = async (u) => {
    if (!confirm('Delete the user “' + u.userid + '” and all their documents?')) {
      return;
    }
    try {
      await request('DELETE', '/users/' + encodeURIComponent(u.userid));
      notice('Deleted ' + u.userid);
      show(form);
      load();
    } catch (e) {
      notice('Could not delete ' + u.userid + ': ' + errorText(e), 'error');
    }
  };

  show(box,
    el('div', { class: 'section-head' }, el('h2', {}, 'Users'),
      el('button', { class: 'btn primary', type: 'button', onclick: newUser }, '+ New user')),
    form, list);
  load();
}

// --- page templates ------------------------------------------------------------------

function showTemplates(box) {
  const where = el('p', { class: 'muted' });
  const list = el('div', {}, el('p', { class: 'empty' }, 'Loading…'));
  const picker = el('input', { type: 'file', accept: '.template', multiple: true, hidden: true,
    onchange: (e) => { upload([...e.target.files]); e.target.value = ''; } });
  const add = el('button', { class: 'btn primary', type: 'button', onclick: () => picker.click() }, '+ Add templates');

  const load = async () => {
    let data;
    try {
      data = await getJSON('/templates');
    } catch (e) {
      if (e.status === 404) {
        // a server without the template routes (ddvk's own has none): nothing to manage here
        add.hidden = true;
        show(list, el('p', { class: 'empty' }, 'This server keeps no page templates.'));
        return;
      }
      show(list, el('p', { class: 'form-error' }, 'Could not load the templates: ' + errorText(e)));
      return;
    }
    show(where, data.directory ? ['Kept in ', el('code', {}, data.directory), '.'] : []);
    const names = data.templates || [];
    if (!names.length) {
      show(list, el('p', { class: 'empty' }, 'No templates yet: pages export without one, as they always have. ',
        'Copy them from a tablet, where they are in ', el('code', {}, '/usr/share/remarkable/templates'), '.'));
      return;
    }
    show(list, el('table', { class: 'grid' },
      el('thead', {}, el('tr', {}, el('th', {}, 'Name'), el('th'))),
      el('tbody', {}, names.map((name) => el('tr', {},
        el('td', {}, name),
        el('td', {}, el('div', { class: 'row-actions' },
          el('button', { class: 'btn danger', type: 'button', onclick: () => remove(name) }, 'Remove'))))))));
  };

  const upload = async (files) => {
    if (!files.length) {
      return;
    }
    const form = new FormData();
    for (const f of files) {
      form.append('file', f);
    }
    add.disabled = true;
    try {
      const r = await request('POST', '/templates', { form });
      const { stored } = await r.json();
      notice('Added ' + stored.join(', '));
    } catch (e) {
      notice('Could not add the templates: ' + errorText(e), 'error');
    }
    add.disabled = false;
    load();
  };

  const remove = async (name) => {
    if (!confirm('Remove the template “' + name + '”? Pages drawn on it export plain.')) {
      return;
    }
    try {
      await request('DELETE', '/templates/' + encodeURIComponent(name));
      notice('Removed ' + name);
    } catch (e) {
      notice('Could not remove ' + name + ': ' + errorText(e), 'error');
    }
    load();
  };

  show(box,
    el('div', { class: 'section-head' }, el('h2', {}, 'Page templates'), add, picker),
    el('p', { class: 'muted' }, 'Templates are what the tablet draws under the writing. They never travel ',
      'over sync, so a copy has to live here for exports to show them. A template added here has to be ',
      'installed on the tablet as well, or the tablet will not offer it for a new page.'),
    where, list);
  load();
}
