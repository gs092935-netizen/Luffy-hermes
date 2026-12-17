/* Luffy Control — approvals, vault and personal API keys.
 * Plain DOM, no build step. The dashboard key travels in the URL, exactly like
 * /app, so every call carries it and the page works from a phone bookmark.
 */
(function () {
  'use strict';

  var params = new URLSearchParams(location.search);
  var STORE_KEY = 'luffy-dashboard-key';
  var KEY = params.get('key') || '';
  if (KEY) {
    try { localStorage.setItem(STORE_KEY, KEY); } catch (e) {}
  } else {
    try { KEY = localStorage.getItem(STORE_KEY) || ''; } catch (e) { KEY = ''; }
  }
  var Q = KEY ? '?key=' + encodeURIComponent(KEY) : '';
  var SEP = KEY ? '&key=' + encodeURIComponent(KEY) : '';

  var STATE = { overview: null, approvals: null, vault: null, keys: null };

  var MODE_COPY = {
    ask: 'Ask mode: risky actions (sending, spending, deleting) wait for your tap.',
    auto: 'Auto mode: bots run on their own. Block list and spending limits still apply.',
    never: 'Never mode: risky actions are blocked. Only read-only work runs.'
  };

  var FIELD_LABELS = {
    value: 'Secret value',
    username: 'Username or email',
    password: 'Password',
    url: 'Website URL',
    totp: 'TOTP seed (optional)',
    env: 'Environment variable name',
    name: 'Name on card',
    number: 'Card number',
    exp: 'Expiry (MM/YY)',
    cvv: 'CVV',
    email: 'Email',
    phone: 'Phone',
    address: 'Address',
    issuer: 'Issuer (Google, GitHub…)',
    account: 'Account email',
    secret: 'TOTP secret (base32)'
  };

  var SECRET_FIELDS = { value: 1, password: 1, cvv: 1, secret: 1, totp: 1 };
  var WIDE_FIELDS = { address: 1 };

  /* ---------------------------------------------------------------- utils */
  function $(id) { return document.getElementById(id); }

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function api(path, opts) {
    opts = opts || {};
    var init = {
      method: opts.method || 'GET',
      headers: { 'Content-Type': 'application/json' },
      cache: 'no-store'
    };
    if (opts.body !== undefined) { init.body = JSON.stringify(opts.body); }
    var url = path + (path.indexOf('?') === -1 ? Q : SEP);
    return fetch(url, init)
      .then(function (r) { return r.json().catch(function () { return {}; }); })
      .catch(function (e) { return { ok: false, error: 'Network: ' + e.message }; });
  }

  var toastTimer = null;
  function toast(message) {
    var el = $('toast');
    el.textContent = message;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove('show'); }, 2600);
  }

  function openSheet(html) {
    var sheet = $('sheetBody');
    sheet.innerHTML = html;
    $('sheetBackdrop').classList.add('open');
    return sheet;
  }

  function closeSheet() {
    $('sheetBackdrop').classList.remove('open');
    $('sheetBody').innerHTML = '';
  }

  function timeAgo(iso) {
    if (!iso) { return ''; }
    return String(iso).replace(' IST', '');
  }

  /* ---------------------------------------------------------------- tabs */
  function showView(view) {
    document.querySelectorAll('.tabs button').forEach(function (b) {
      b.setAttribute('aria-selected', String(b.getAttribute('data-view') === view));
    });
    document.querySelectorAll('.view').forEach(function (v) {
      v.classList.toggle('active', v.id === 'view-' + view);
    });
    if (view === 'vault') { loadVault(); }
    if (view === 'keys') { loadKeys(); }
  }

  function wireTabs() {
    document.querySelectorAll('.tabs button').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var view = btn.getAttribute('data-view');
        showView(view);
        if (history.replaceState) { history.replaceState(null, '', '#' + view); }
        window.scrollTo({ top: 0, behavior: 'smooth' });
      });
    });
    $('sheetBackdrop').addEventListener('click', function (e) {
      if (e.target === $('sheetBackdrop')) { closeSheet(); }
    });
    $('refreshBtn').addEventListener('click', function () { refresh(true); });
  }

  /* ----------------------------------------------------------- approvals */
  function renderApprovals() {
    var data = STATE.approvals || {};
    var policy = data.policy || {};

    document.querySelectorAll('.mode').forEach(function (btn) {
      btn.setAttribute('aria-pressed', String(btn.getAttribute('data-mode') === policy.mode));
    });
    $('modeNote').textContent = MODE_COPY[policy.mode] || MODE_COPY.ask;
    $('spendLimit').value = policy.spend_limit || '';
    $('dailyLimit').value = policy.daily_limit || '';
    $('currency').value = policy.currency || 'INR';
    $('spentToday').textContent = (data.spent_today || 0) + ' ' + (policy.currency || 'INR');

    renderChips('allowChips', policy.allow || [], 'allow', false);
    renderChips('blockChips', policy.block || [], 'block', true);

    var pending = data.pending || [];
    var wrap = $('pendingList');
    if (!pending.length) {
      wrap.innerHTML = '<div class="empty">Nothing pending.</div>';
    } else {
      wrap.innerHTML = pending.map(function (item) {
        var amount = item.amount > 0
          ? '<span class="badge ask">' + esc(item.amount + ' ' + (item.currency || 'INR')) + '</span>'
          : '';
        return '' +
          '<div class="item pending">' +
            '<div class="item-head">' +
              '<div class="grow">' +
                '<div class="item-title">' + esc(item.reason || item.tool) + '</div>' +
                '<div class="item-sub">' + esc(item.agent_id) + ' · ' + esc(item.tool) + ' · ' + esc(timeAgo(item.created_at)) + '</div>' +
              '</div>' + amount +
            '</div>' +
            (item.args_preview ? '<pre class="args">' + esc(item.args_preview) + '</pre>' : '') +
            '<div class="pending-actions">' +
              '<button class="primary small" data-allow="' + esc(item.id) + '">Allow once</button>' +
              '<button class="danger small" data-deny="' + esc(item.id) + '">Deny</button>' +
              '<button class="ghost small wide" data-always="' + esc(item.id) + '">Always allow ' + esc(item.tool) + '</button>' +
            '</div>' +
          '</div>';
      }).join('');
      wrap.querySelectorAll('[data-allow]').forEach(function (b) {
        b.addEventListener('click', function () { decide(b.getAttribute('data-allow'), 'allow_once', b); });
      });
      wrap.querySelectorAll('[data-always]').forEach(function (b) {
        b.addEventListener('click', function () { decide(b.getAttribute('data-always'), 'always', b); });
      });
      wrap.querySelectorAll('[data-deny]').forEach(function (b) {
        b.addEventListener('click', function () { decide(b.getAttribute('data-deny'), 'deny', b); });
      });
    }

    var history = data.history || [];
    var hist = $('historyList');
    if (!history.length) {
      hist.innerHTML = '<div class="empty">No decisions yet.</div>';
    } else {
      hist.innerHTML = history.slice(0, 8).map(function (item) {
        var cls = item.status === 'allowed' ? 'ok' : (item.status === 'denied' ? 'deny' : '');
        return '' +
          '<div class="item">' +
            '<div class="item-head">' +
              '<div class="grow">' +
                '<div class="item-title">' + esc(item.tool) + '</div>' +
                '<div class="item-sub">' + esc(item.reason || '') + ' · ' + esc(timeAgo(item.decided_at || item.created_at)) + '</div>' +
              '</div>' +
              '<span class="badge ' + cls + '">' + esc(item.status) + '</span>' +
            '</div>' +
          '</div>';
      }).join('');
    }
  }

  function renderChips(targetId, items, bucket, isBlock) {
    var wrap = $(targetId);
    if (!items.length) {
      wrap.innerHTML = '<span class="empty">' + (isBlock ? 'Nothing blocked.' : 'Nothing on the allow list.') + '</span>';
      return;
    }
    wrap.innerHTML = items.map(function (pattern) {
      return '<span class="chip ' + (isBlock ? 'block-chip' : '') + '">' + esc(pattern) +
        '<button data-bucket="' + bucket + '" data-pattern="' + esc(pattern) + '" aria-label="Remove">×</button></span>';
    }).join('');
    wrap.querySelectorAll('button').forEach(function (b) {
      b.addEventListener('click', function () {
        api('/api/p3/policy', {
          method: 'POST',
          body: { remove_pattern: b.getAttribute('data-pattern'), bucket: b.getAttribute('data-bucket') }
        }).then(function (r) {
          if (r && r.ok) { loadApprovals(); toast('Removed'); } else { toast((r && r.error) || 'Failed'); }
        });
      });
    });
  }

  function decide(id, decision, button) {
    if (button) { button.disabled = true; }
    api('/api/p3/approvals/decide', { method: 'POST', body: { id: id, decision: decision } })
      .then(function (r) {
        if (r && r.ok) {
          toast(decision === 'deny' ? 'Denied' : 'Approved');
        } else {
          toast((r && r.error) || 'Failed');
        }
        loadApprovals();
      });
  }

  function wireApprovals() {
    document.querySelectorAll('.mode').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var mode = btn.getAttribute('data-mode');
        api('/api/p3/policy', { method: 'POST', body: { mode: mode } }).then(function (r) {
          if (r && r.ok) { toast('Mode: ' + mode); loadApprovals(); } else { toast((r && r.error) || 'Failed'); }
        });
      });
    });
    $('saveLimits').addEventListener('click', function () {
      api('/api/p3/policy', {
        method: 'POST',
        body: {
          spend_limit: Number($('spendLimit').value || 0),
          daily_limit: Number($('dailyLimit').value || 0),
          currency: ($('currency').value || 'INR').toUpperCase()
        }
      }).then(function (r) {
        if (r && r.ok) { toast('Limits saved'); loadApprovals(); } else { toast((r && r.error) || 'Failed'); }
      });
    });
    $('addAllow').addEventListener('click', function () { addPattern('allow', $('allowInput')); });
    $('addBlock').addEventListener('click', function () { addPattern('block', $('blockInput')); });
    $('allowInput').addEventListener('keydown', function (e) { if (e.key === 'Enter') { addPattern('allow', $('allowInput')); } });
    $('blockInput').addEventListener('keydown', function (e) { if (e.key === 'Enter') { addPattern('block', $('blockInput')); } });
  }

  function addPattern(bucket, input) {
    var pattern = (input.value || '').trim();
    if (!pattern) { return; }
    api('/api/p3/policy', { method: 'POST', body: { add_pattern: pattern, bucket: bucket } }).then(function (r) {
      if (r && r.ok) { input.value = ''; toast('Added'); loadApprovals(); } else { toast((r && r.error) || 'Failed'); }
    });
  }

  function loadApprovals() {
    return api('/api/p3/approvals').then(function (data) {
      if (data && data.ok) { STATE.approvals = data; renderApprovals(); }
    });
  }

  /* --------------------------------------------------------------- vault */
  function kindMeta(kind) {
    var kinds = (STATE.vault && STATE.vault.kinds) || {};
    return kinds[kind] || { label: kind, fields: ['value'] };
  }

  function renderVault() {
    var data = STATE.vault || {};
    var entries = data.entries || [];
    var requests = data.requests || [];

    var reqWrap = $('secretRequestsWrap');
    if (requests.length) {
      reqWrap.style.display = '';
      $('secretRequests').innerHTML = requests.map(function (req) {
        var meta = kindMeta(req.kind);
        var fields = (req.fields && req.fields.length ? req.fields : meta.fields || ['value']).map(function (field) {
          var type = SECRET_FIELDS[field] ? 'password' : 'text';
          return '<label class="field"><span>' + esc(FIELD_LABELS[field] || field) + '</span>' +
            '<input type="' + type + '" data-req-field="' + esc(field) + '" data-req="' + esc(req.id) + '" autocomplete="off"></label>';
        }).join('');
        return '' +
          '<div class="item pending">' +
            '<div class="item-head">' +
              '<div class="grow">' +
                '<div class="item-title">' + esc(req.name) + '</div>' +
                '<div class="item-sub">' + esc(req.agent_id) + ' needs this · ' + esc(meta.label || req.kind) + '</div>' +
              '</div><span class="badge ask">request</span>' +
            '</div>' +
            (req.why ? '<div class="note">' + esc(req.why) + '</div>' : '') +
            fields +
            '<div class="pending-actions">' +
              '<button class="primary small" data-req-save="' + esc(req.id) + '">Save to vault</button>' +
              '<button class="ghost small" data-req-cancel="' + esc(req.id) + '">Ignore</button>' +
            '</div>' +
            '<div class="note">' + esc(req.agent_id) + ' never sees the value. It only learns that the secret is saved.</div>' +
          '</div>';
      }).join('');

      $('secretRequests').querySelectorAll('[data-req-save]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          var id = btn.getAttribute('data-req-save');
          var values = {};
          $('secretRequests').querySelectorAll('[data-req="' + id + '"]').forEach(function (input) {
            values[input.getAttribute('data-req-field')] = input.value;
          });
          btn.disabled = true;
          api('/api/p3/secret-requests/resolve', { method: 'POST', body: { id: id, values: values } }).then(function (r) {
            if (r && r.ok) { toast('Saved to vault'); loadVault(); } else { btn.disabled = false; toast((r && r.error) || 'Failed'); }
          });
        });
      });
      $('secretRequests').querySelectorAll('[data-req-cancel]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          api('/api/p3/secret-requests/cancel', { method: 'POST', body: { id: btn.getAttribute('data-req-cancel') } })
            .then(function () { loadVault(); });
        });
      });
    } else {
      reqWrap.style.display = 'none';
      $('secretRequests').innerHTML = '';
    }

    var stats = data.stats || {};
    var counts = stats.by_kind || {};
    var parts = Object.keys(counts).map(function (k) { return counts[k] + ' ' + (kindMeta(k).label || k); });
    $('vaultSummary').textContent = entries.length
      ? entries.length + ' saved' + (parts.length ? ' · ' + parts.join(' · ') : '')
      : 'Nothing saved yet';

    var list = $('vaultList');
    if (!entries.length) {
      list.innerHTML = '<div class="empty">No secrets yet. Tap + Add to save an API key, login, card or contact.</div>';
      return;
    }
    list.innerHTML = entries.map(function (entry) {
      var preview = entry.preview || {};
      var previewText = Object.keys(preview).map(function (field) {
        return preview[field];
      }).filter(Boolean).slice(0, 2).join(' · ');
      var bots = (entry.allowed_bots || []).indexOf('*') !== -1
        ? 'all bots'
        : (entry.allowed_bots || []).join(', ');
      var totp = entry.kind === 'otp'
        ? '<button class="subtle small" data-totp="' + esc(entry.id) + '">Show code</button>'
        : '';
      return '' +
        '<div class="item">' +
          '<div class="item-head">' +
            '<div class="grow">' +
              '<div class="item-title">' + esc(entry.name) + '</div>' +
              '<div class="item-sub"><span class="item-mono">' + esc(previewText || '••••') + '</span></div>' +
              '<div class="item-sub">' + esc(entry.kind_label) + ' · ' + esc(bots) + '</div>' +
            '</div>' +
            '<span class="badge">' + esc(entry.kind_label) + '</span>' +
          '</div>' +
          '<div class="row actions" style="margin-top:12px">' +
            '<button class="subtle small" data-edit="' + esc(entry.id) + '">Edit</button>' +
            '<button class="subtle small" data-access="' + esc(entry.id) + '">Bot access</button>' +
            totp +
            '<button class="danger small" data-delete="' + esc(entry.id) + '">Delete</button>' +
          '</div>' +
          '<div class="totp-wrap" id="totp-' + esc(entry.id) + '"></div>' +
        '</div>';
    }).join('');

    list.querySelectorAll('[data-edit]').forEach(function (btn) {
      btn.addEventListener('click', function () { entrySheet(findEntry(btn.getAttribute('data-edit'))); });
    });
    list.querySelectorAll('[data-access]').forEach(function (btn) {
      btn.addEventListener('click', function () { accessSheet(findEntry(btn.getAttribute('data-access'))); });
    });
    list.querySelectorAll('[data-delete]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var entry = findEntry(btn.getAttribute('data-delete'));
        if (!entry) { return; }
        if (!window.confirm('Delete "' + entry.name + '" from the vault? This cannot be undone.')) { return; }
        api('/api/p3/vault/delete', { method: 'POST', body: { id: entry.id } }).then(function (r) {
          if (r && r.ok) { toast('Deleted'); loadVault(); } else { toast((r && r.error) || 'Failed'); }
        });
      });
    });
    list.querySelectorAll('[data-totp]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var id = btn.getAttribute('data-totp');
        api('/api/p3/vault/totp', { method: 'POST', body: { id: id } }).then(function (r) {
          var wrap = $('totp-' + id);
          if (!wrap) { return; }
          if (r && r.ok) {
            wrap.innerHTML = '<div class="row" style="margin-top:12px"><span class="totp">' + esc(r.code) + '</span>' +
              '<span class="item-sub">' + esc(r.seconds_left) + 's left</span></div>';
          } else {
            wrap.innerHTML = '<div class="note">' + esc((r && r.error) || 'No code') + '</div>';
          }
        });
      });
    });
  }

  function findEntry(id) {
    var entries = (STATE.vault && STATE.vault.entries) || [];
    for (var i = 0; i < entries.length; i++) {
      if (entries[i].id === id) { return entries[i]; }
    }
    return null;
  }

  function entrySheet(entry) {
    var kinds = (STATE.vault && STATE.vault.kinds) || {};
    var editing = !!entry;
    var currentKind = entry ? entry.kind : 'api_key';
    var kindOptions = Object.keys(kinds).map(function (kind) {
      return '<option value="' + esc(kind) + '"' + (kind === currentKind ? ' selected' : '') + '>' +
        esc(kinds[kind].label || kind) + '</option>';
    }).join('');

    var sheet = openSheet(
      '<div class="sheet-head"><h2>' + (editing ? 'Edit secret' : 'New secret') + '</h2>' +
        '<div class="spacer"></div><button class="icon-btn" data-close="1">×</button></div>' +
      '<label class="field"><span>Name</span><input type="text" id="entryName" value="' + esc(entry ? entry.name : '') + '" placeholder="GROQ_API_KEY"></label>' +
      '<label class="field"><span>Kind</span><select id="entryKind">' + kindOptions + '</select></label>' +
      '<div id="entryFields"></div>' +
      '<div class="note" id="kindHint"></div>' +
      '<div class="row" style="margin-top:16px">' +
        '<button class="ghost small" data-close="1">Cancel</button>' +
        '<div class="spacer grow"></div>' +
        '<button class="primary small" id="entrySave">' + (editing ? 'Update' : 'Save to vault') + '</button>' +
      '</div>'
    );

    function drawFields() {
      var kind = $('entryKind').value;
      var meta = kinds[kind] || { fields: ['value'], hint: '' };
      $('kindHint').textContent = meta.hint || '';
      $('entryFields').innerHTML = (meta.fields || ['value']).map(function (field) {
        var type = SECRET_FIELDS[field] ? 'password' : 'text';
        var placeholder = editing && field in (entry.preview || {}) ? 'Leave blank to keep ' + (entry.preview[field] || '') : '';
        return '<label class="field"><span>' + esc(FIELD_LABELS[field] || field) + '</span>' +
          '<input type="' + type + '" data-field="' + esc(field) + '" placeholder="' + esc(placeholder) + '" autocomplete="off"></label>';
      }).join('');
    }

    drawFields();
    $('entryKind').addEventListener('change', drawFields);
    sheet.querySelectorAll('[data-close]').forEach(function (b) { b.addEventListener('click', closeSheet); });
    $('entrySave').addEventListener('click', function () {
      var values = {};
      $('entryFields').querySelectorAll('[data-field]').forEach(function (input) {
        if (input.value) { values[input.getAttribute('data-field')] = input.value; }
      });
      var body = {
        name: $('entryName').value.trim(),
        kind: $('entryKind').value,
        values: values
      };
      if (editing) { body.id = entry.id; }
      if (!body.name) { toast('Name is required'); return; }
      if (!editing && !Object.keys(values).length) { toast('Enter at least one value'); return; }
      api('/api/p3/vault/save', { method: 'POST', body: body }).then(function (r) {
        if (r && r.ok) { closeSheet(); toast(editing ? 'Updated' : 'Saved'); loadVault(); }
        else { toast((r && r.error) || 'Failed'); }
      });
    });
  }

  function accessSheet(entry) {
    if (!entry) { return; }
    var agents = (STATE.overview && STATE.overview.agents) || [{ id: 'luffy', name: 'Luffy' }];
    var allowed = entry.allowed_bots || ['*'];
    var rows = agents.map(function (agent) {
      var on = allowed.indexOf('*') !== -1 || allowed.indexOf(agent.id) !== -1;
      return '<div class="bot-row"><div class="grow"><div class="item-title">' + esc(agent.name || agent.id) + '</div>' +
        '<div class="item-sub">' + esc(agent.id) + '</div></div>' +
        '<div class="switch" role="switch" aria-checked="' + on + '" data-bot="' + esc(agent.id) + '"></div></div>';
    }).join('');

    var sheet = openSheet(
      '<div class="sheet-head"><h2>Bot access</h2><div class="spacer"></div><button class="icon-btn" data-close="1">×</button></div>' +
      '<div class="note" style="margin-top:0">' + esc(entry.name) + ' · ' + esc(entry.kind_label) + '</div>' +
      '<div style="margin-top:12px">' + rows + '</div>' +
      '<div class="note">A bot that is switched off cannot use this secret, and its model never receives the value either way.</div>' +
      '<div class="row" style="margin-top:16px"><button class="ghost small" data-close="1">Cancel</button>' +
      '<div class="spacer grow"></div><button class="primary small" id="accessSave">Save access</button></div>'
    );

    sheet.querySelectorAll('[data-close]').forEach(function (b) { b.addEventListener('click', closeSheet); });
    sheet.querySelectorAll('.switch').forEach(function (sw) {
      sw.addEventListener('click', function () {
        sw.setAttribute('aria-checked', sw.getAttribute('aria-checked') === 'true' ? 'false' : 'true');
      });
    });
    $('accessSave').addEventListener('click', function () {
      var picked = [];
      sheet.querySelectorAll('.switch').forEach(function (sw) {
        if (sw.getAttribute('aria-checked') === 'true') { picked.push(sw.getAttribute('data-bot')); }
      });
      if (picked.length === agents.length) { picked = ['*']; }
      api('/api/p3/vault/save', {
        method: 'POST',
        body: { id: entry.id, name: entry.name, kind: entry.kind, values: {}, allowed_bots: picked }
      }).then(function (r) {
        if (r && r.ok) { closeSheet(); toast('Access updated'); loadVault(); }
        else { toast((r && r.error) || 'Failed'); }
      });
    });
  }

  function wireVault() {
    $('addSecret').addEventListener('click', function () { entrySheet(null); });
  }

  function loadVault() {
    return api('/api/p3/vault').then(function (data) {
      if (data && data.ok) { STATE.vault = data; renderVault(); }
    });
  }

  /* ------------------------------------------------------------ api keys */
  function renderKeys() {
    var data = STATE.keys || {};
    var keys = data.keys || [];
    var list = $('keyList');
    if (!keys.length) {
      list.innerHTML = '<div class="empty">No keys yet. Create one to call the API from any OpenAI client.</div>';
      return;
    }
    list.innerHTML = keys.map(function (key) {
      var badge = key.revoked ? '<span class="badge deny">revoked</span>' : '<span class="badge ok">active</span>';
      return '' +
        '<div class="item">' +
          '<div class="item-head">' +
            '<div class="grow">' +
              '<div class="item-title">' + esc(key.name) + '</div>' +
              '<div class="item-sub item-mono">' + esc(key.masked) + '</div>' +
              '<div class="item-sub">Created ' + esc(timeAgo(key.created_at)) +
                (key.last_used_at ? ' · last used ' + esc(timeAgo(key.last_used_at)) : ' · never used') +
                ' · ' + esc(key.requests) + ' calls</div>' +
            '</div>' + badge +
          '</div>' +
          (key.revoked ? '' : '<div class="row" style="margin-top:12px"><button class="danger small" data-revoke="' + esc(key.id) + '">Revoke</button></div>') +
        '</div>';
    }).join('');

    list.querySelectorAll('[data-revoke]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        if (!window.confirm('Revoke this key? Any app using it stops working immediately.')) { return; }
        api('/api/p3/keys/revoke', { method: 'POST', body: { id: btn.getAttribute('data-revoke') } }).then(function (r) {
          if (r && r.ok) { toast('Revoked'); loadKeys(); } else { toast((r && r.error) || 'Failed'); }
        });
      });
    });
  }

  function wireKeys() {
    $('createKey').addEventListener('click', function () {
      var sheet = openSheet(
        '<div class="sheet-head"><h2>New API key</h2><div class="spacer"></div><button class="icon-btn" data-close="1">×</button></div>' +
        '<label class="field"><span>Label</span><input type="text" id="keyName" placeholder="My laptop" autocomplete="off"></label>' +
        '<div class="row" style="margin-top:8px"><button class="ghost small" data-close="1">Cancel</button>' +
        '<div class="spacer grow"></div><button class="primary small" id="keyCreate">Create key</button></div>'
      );
      sheet.querySelectorAll('[data-close]').forEach(function (b) { b.addEventListener('click', closeSheet); });
      $('keyCreate').addEventListener('click', function () {
        api('/api/p3/keys/create', { method: 'POST', body: { name: ($('keyName').value || 'Key').trim() } }).then(function (r) {
          if (!r || !r.ok) { toast((r && r.error) || 'Failed'); return; }
          var token = r.created.key;
          openSheet(
            '<div class="sheet-head"><h2>Copy this key now</h2><div class="spacer"></div><button class="icon-btn" data-close="1">×</button></div>' +
            '<div class="code-box" id="newKeyValue">' + esc(token) + '</div>' +
            '<div class="note">It is stored hashed, so this is the only time it is shown. Point an OpenAI client at <strong>' +
              esc(location.origin + '/api/v1') + '</strong>.</div>' +
            '<div class="row" style="margin-top:14px"><button class="primary small" id="copyKey">Copy</button>' +
            '<div class="spacer grow"></div><button class="ghost small" data-close="1">Done</button></div>'
          );
          $('sheetBody').querySelectorAll('[data-close]').forEach(function (b) { b.addEventListener('click', closeSheet); });
          $('copyKey').addEventListener('click', function () {
            var text = $('newKeyValue').textContent;
            if (navigator.clipboard) {
              navigator.clipboard.writeText(text).then(function () { toast('Copied'); }, function () { toast('Select and copy'); });
            } else {
              toast('Select and copy the key');
            }
          });
          loadKeys();
        });
      });
    });
    $('baseUrl').textContent = location.origin + '/api/v1';
  }

  function loadKeys() {
    return api('/api/p3/keys').then(function (data) {
      if (data && data.ok) { STATE.keys = data; renderKeys(); }
    });
  }

  /* ---------------------------------------------------------------- boot */
  function refresh(showToast) {
    return api('/api/p3/overview').then(function (overview) {
      if (!overview || !overview.ok) {
        toast((overview && overview.error) || 'Could not load');
        return null;
      }
      STATE.overview = overview;
      var storage = (overview.vault && overview.vault.storage) || '';
      $('storageNote').textContent = storage ? '· ' + storage : '';
      return Promise.all([loadApprovals(), loadVault(), loadKeys()]);
    }).then(function () {
      if (showToast) { toast('Refreshed'); }
    });
  }

  function showGate() {
    document.querySelectorAll('.tabs button').forEach(function (b) { b.setAttribute('aria-selected', 'false'); });
    document.querySelectorAll('.view').forEach(function (v) { v.classList.remove('active'); });
    $('view-gate').classList.add('active');
    $('mainTabs').style.display = 'none';
    var input = $('gateKey');
    if (input) { input.focus(); }
    $('gateUnlock').addEventListener('click', function () {
      var value = ($('gateKey').value || '').trim();
      if (!value) { return; }
      apiWith(value, '/api/p3/overview').then(function (r) {
        if (r && r.ok) {
          try { localStorage.setItem(STORE_KEY, value); } catch (e) {}
          location.href = '/control?key=' + encodeURIComponent(value);
        } else {
          $('gateError').style.display = '';
        }
      });
    });
    $('gateKey').addEventListener('keydown', function (e) { if (e.key === 'Enter') { $('gateUnlock').click(); } });
  }

  function apiWith(key, path) {
    var suffix = key ? '?key=' + encodeURIComponent(key) : '';
    return fetch(path + suffix, { cache: 'no-store' })
      .then(function (r) { return r.json().catch(function () { return {}; }); })
      .catch(function (e) { return { ok: false, error: 'Network: ' + e.message }; });
  }

  function boot() {
    if (!KEY) { showGate(); return; }
    wireTabs();
    wireApprovals();
    wireVault();
    wireKeys();
    var start = (location.hash || '').replace('#', '');
    if (start === 'vault' || start === 'keys' || start === 'approvals') { showView(start); }
    if (start === 'new') { showView('vault'); }
    refresh(false).then(function () {
      if (start === 'new') { entrySheet(null); }
    });
    setInterval(function () {
      if (document.getElementById('view-approvals').classList.contains('active')) { loadApprovals(); }
    }, 20000);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
