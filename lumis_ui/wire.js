/* Lumis design wiring — behaviour layer for the Stitch screens.
 *
 * The six screens are static exports. This file adds real backend calls,
 * navigation and live state without touching their markup, classes or styling.
 * It is served at /app/wire.js and injected into every design screen.
 */
(function () {
  'use strict';

  var params = new URLSearchParams(location.search);
  var KEY = params.get('key') || '';
  var Q = KEY ? '?key=' + encodeURIComponent(KEY) : '';
  var path = (location.pathname || '/app').replace(/\/+$/, '') || '/app';
  var screen = path === '/app' ? 'chat' : (path.indexOf('/app/') === 0 ? path.slice(5) : 'chat');
  var AGENT = params.get('agent') || localStorage.getItem('lumis-agent') || 'luffy';
  var SETTINGS = {};
  window.__wireVersion = 4;

  /* ---------------------------------------------------------------- utils */
  function link(to, extra) {
    var u = to + (KEY ? '?key=' + encodeURIComponent(KEY) : '');
    if (extra) { u += (KEY ? '&' : '?') + extra; }
    return u;
  }
  function go(to, extra) { location.href = link(to, extra); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function api(url, opts) {
    opts = opts || {};
    var init = {
      method: opts.method || 'GET',
      headers: { 'Content-Type': 'application/json' },
      cache: 'no-store'
    };
    if (opts.body !== undefined) { init.body = JSON.stringify(opts.body); }
    var sep = url.indexOf('?') === -1 ? Q : (KEY ? '&key=' + encodeURIComponent(KEY) : '');
    return fetch(url + sep, init)
      .then(function (r) { return r.json().catch(function () { return {}; }); })
      .catch(function (e) { return { ok: false, error: 'Network: ' + e.message }; });
  }

  var style = document.createElement('style');
  style.textContent = [
    '.lumis-bubble{max-width:88%;border-radius:16px;padding:12px 14px;font-size:15px;line-height:1.45;white-space:pre-wrap;word-break:break-word}',
    '.lumis-bubble.me{align-self:flex-end;background:#4F7BFF;color:#fff}',
    '.lumis-bubble.bot{align-self:flex-start;background:rgba(127,127,127,.14);border:1px solid rgba(127,127,127,.22);color:inherit}',
    '.lumis-meta{font-size:11px;opacity:.6;margin-top:4px}',
    '.lumis-toast{position:fixed;left:50%;transform:translateX(-50%);bottom:96px;z-index:9999;background:rgba(20,22,28,.95);color:#fff;padding:10px 16px;border-radius:999px;font:500 13px/1.3 system-ui,sans-serif;box-shadow:0 8px 30px rgba(0,0,0,.35);max-width:88vw;text-align:center}',
    '.lumis-fab{position:fixed;right:16px;bottom:92px;z-index:9998;width:44px;height:44px;border-radius:999px;border:1px solid rgba(127,127,127,.35);background:rgba(20,22,28,.82);color:#fff;font:600 15px system-ui,sans-serif;backdrop-filter:blur(12px);display:flex;align-items:center;justify-content:center;cursor:pointer}',
    '.lumis-menu{position:fixed;right:16px;bottom:146px;z-index:9998;background:rgba(20,22,28,.95);border:1px solid rgba(127,127,127,.35);border-radius:16px;padding:6px;backdrop-filter:blur(14px);box-shadow:0 12px 40px rgba(0,0,0,.45);display:flex;flex-direction:column;gap:2px}',
    '.lumis-menu a{color:#fff;text-decoration:none;font:500 13px system-ui,sans-serif;padding:9px 14px;border-radius:10px;white-space:nowrap}',
    '.lumis-menu a:hover{background:rgba(255,255,255,.1)}',
    '.lumis-modal{position:fixed;inset:0;z-index:10000;background:rgba(0,0,0,.55);display:flex;align-items:flex-end;justify-content:center;padding:16px}',
    '.lumis-modal .card{width:100%;max-width:440px;background:#14161c;color:#fff;border-radius:18px;padding:16px;font:400 14px/1.4 system-ui,sans-serif;box-shadow:0 20px 60px rgba(0,0,0,.5)}',
    '.lumis-modal h3{margin:0 0 10px;font:600 16px system-ui,sans-serif}',
    '.lumis-modal label{display:block;margin:8px 0 4px;font-size:12px;opacity:.75}',
    '.lumis-modal input,.lumis-modal select{width:100%;box-sizing:border-box;background:rgba(255,255,255,.08);border:1px solid rgba(255,255,255,.18);border-radius:10px;padding:10px;color:#fff;font:400 14px system-ui,sans-serif}',
    '.lumis-modal .row{display:flex;gap:8px;margin-top:14px}',
    '.lumis-modal button{flex:1;padding:11px;border-radius:12px;border:1px solid rgba(255,255,255,.18);background:rgba(255,255,255,.08);color:#fff;font:600 14px system-ui,sans-serif;cursor:pointer}',
    '.lumis-modal button.primary{background:#4F7BFF;border-color:#4F7BFF}',
    '.lumis-keys{margin-top:12px;display:flex;flex-direction:column;gap:8px}',
    '.lumis-key{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:10px 12px;border-radius:12px;background:rgba(127,127,127,.12);border:1px solid rgba(127,127,127,.2);font:400 13px system-ui,sans-serif}',
    '.lumis-key b{font-weight:600}',
    '.lumis-key button{background:transparent;border:1px solid rgba(127,127,127,.35);color:inherit;border-radius:8px;padding:4px 10px;font:500 12px system-ui,sans-serif;cursor:pointer}'
  ].join('\n');
  document.head.appendChild(style);

  var toastTimer = null;
  function toast(msg) {
    var el = document.querySelector('.lumis-toast');
    if (!el) {
      el = document.createElement('div');
      el.className = 'lumis-toast';
      document.body.appendChild(el);
    }
    el.textContent = msg;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { if (el.parentNode) { el.parentNode.removeChild(el); } }, 3200);
  }

  function modal(title, fields, onSubmit) {
    var wrap = document.createElement('div');
    wrap.className = 'lumis-modal';
    var card = document.createElement('div');
    card.className = 'card';
    card.innerHTML = '<h3>' + esc(title) + '</h3>';
    fields.forEach(function (f) {
      var label = document.createElement('label');
      label.textContent = f.label;
      card.appendChild(label);
      var input;
      if (f.options) {
        input = document.createElement('select');
        f.options.forEach(function (o) {
          var opt = document.createElement('option');
          opt.value = o;
          opt.textContent = o;
          if (o === f.value) { opt.selected = true; }
          input.appendChild(opt);
        });
      } else {
        input = document.createElement('input');
        input.type = f.type || 'text';
        input.value = f.value || '';
        if (f.placeholder) { input.placeholder = f.placeholder; }
      }
      input.name = f.name;
      card.appendChild(input);
    });
    var row = document.createElement('div');
    row.className = 'row';
    var cancel = document.createElement('button');
    cancel.textContent = 'Cancel';
    cancel.onclick = function () { document.body.removeChild(wrap); };
    var ok = document.createElement('button');
    ok.className = 'primary';
    ok.textContent = 'Save';
    ok.onclick = function () {
      var values = {};
      card.querySelectorAll('input,select').forEach(function (el) { values[el.name] = el.value; });
      document.body.removeChild(wrap);
      onSubmit(values);
    };
    row.appendChild(cancel);
    row.appendChild(ok);
    card.appendChild(row);
    wrap.appendChild(card);
    wrap.addEventListener('click', function (e) { if (e.target === wrap) { document.body.removeChild(wrap); } });
    document.body.appendChild(wrap);
    var first = card.querySelector('input');
    if (first) { first.focus(); }
  }

  /* ------------------------------------------------------------ navigation */
  function mountNav() {
    var fab = document.createElement('button');
    fab.className = 'lumis-fab';
    fab.type = 'button';
    fab.setAttribute('aria-label', 'Navigate');
    fab.textContent = '≡';
    var menu = document.createElement('div');
    menu.className = 'lumis-menu';
    menu.style.display = 'none';
    [
      ['Chat', '/app'],
      ['Apps', '/app/apps'],
      ['Create', '/app/create'],
      ['Settings', '/app/settings'],
      ['Profile', '/app/profile'],
      ['Agents list', '/app/classic']
    ].forEach(function (item) {
      var a = document.createElement('a');
      a.href = link(item[1]);
      a.textContent = item[0];
      if (path === item[1]) { a.style.opacity = '.5'; }
      menu.appendChild(a);
    });
    fab.onclick = function () {
      menu.style.display = menu.style.display === 'none' ? 'flex' : 'none';
    };
    document.body.appendChild(menu);
    document.body.appendChild(fab);
  }

  function bindBack() {
    var map = {
      'Back to agents list': '/app/classic',
      'Go back': '/app',
      'Close Connect apps': '/app',
      'Close settings': '/app',
      'Close Create new Bot': '/app',
      'Cancel editing': '/app/profile'
    };
    document.querySelectorAll('[aria-label]').forEach(function (el) {
      var to = map[el.getAttribute('aria-label')];
      if (!to) { return; }
      if (el.tagName !== 'BUTTON' && el.tagName !== 'A') { return; }
      el.addEventListener('click', function (e) {
        e.preventDefault();
        go(to);
      });
    });
  }

  /* ------------------------------------------------------------------ chat */
  function renderMessages(feed, messages) {
    feed.innerHTML = '';
    if (!messages.length) {
      var empty = document.createElement('p');
      empty.style.opacity = '.55';
      empty.style.fontSize = '14px';
      empty.textContent = 'Abhi koi message nahi. Neeche likho — asli agent reply karega.';
      feed.appendChild(empty);
      return;
    }
    messages.forEach(function (m) {
      var bubble = document.createElement('div');
      bubble.className = 'lumis-bubble ' + (m.role === 'user' ? 'me' : 'bot');
      bubble.textContent = m.text;
      feed.appendChild(bubble);
    });
    feed.scrollTop = feed.scrollHeight;
  }

  function wireChat() {
    var feed = document.getElementById('chat-feed');
    var form = document.getElementById('chat-form');
    var input = document.getElementById('chat-input');
    if (!feed) { return; }

    api('/api/messages?agent_id=' + encodeURIComponent(AGENT)).then(function (d) {
      if (d && d.agent && d.agent.name) {
        var named = false;
        document.querySelectorAll('header h1, header h2, header .font-headline').forEach(function (el) {
          el.textContent = d.agent.name;
          named = true;
        });
        if (!named) {
          document.querySelectorAll('header *').forEach(function (el) {
            if (!named && el.children.length === 0 && (el.textContent || '').trim() === 'Lumis') {
              el.textContent = d.agent.name;
              named = true;
            }
          });
        }
        localStorage.setItem('lumis-agent', d.agent.id || AGENT);
      }
      renderMessages(feed, (d && d.messages) || []);
    });

    if (form && input) {
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        e.stopImmediatePropagation();
        var text = input.value.trim();
        if (!text) { return; }
        input.value = '';
        var mine = document.createElement('div');
        mine.className = 'lumis-bubble me';
        mine.textContent = text;
        var placeholder = feed.querySelector('p');
        if (placeholder && !feed.querySelector('.lumis-bubble')) { placeholder.remove(); }
        feed.appendChild(mine);
        feed.scrollTop = feed.scrollHeight;

        var thinking = document.createElement('div');
        thinking.className = 'lumis-bubble bot';
        thinking.textContent = '…';
        feed.appendChild(thinking);
        feed.scrollTop = feed.scrollHeight;

        api('/api/chat', { method: 'POST', body: { message: text, agent_id: AGENT } }).then(function (d) {
          thinking.textContent = (d && (d.reply || d.error)) || 'Koi reply nahi aaya.';
          feed.scrollTop = feed.scrollHeight;
        });
      }, true);
    }

    document.querySelectorAll('[aria-label="Voice dictation"], [aria-label="Start voice call with Lumis"]').forEach(function (el) {
      el.addEventListener('click', function (e) {
        e.preventDefault();
        toast('Voice abhi backend se connected nahi hai');
      });
    });
    var add = document.querySelector('[aria-label="Attach file or skill"]');
    if (add) { add.addEventListener('click', function (e) { e.preventDefault(); go('/app/create'); }); }
  }

  /* --------------------------------------------------------------- profile */
  function wireProfile() {
    api('/api/profile').then(function (d) {
      if (!d || !d.ok) { return; }
      var nameEl = document.querySelector('h1, .font-headline');
      if (nameEl && d.name) { nameEl.textContent = d.name; }
      document.querySelectorAll('p,span,div').forEach(function (el) {
        if (el.children.length === 0 && el.textContent.indexOf('@') > 0 && el.textContent.length < 60) {
          el.textContent = d.email || el.textContent;
        }
      });
    });
    document.querySelectorAll('[aria-label="Toggle Lumis notifications"]').forEach(function (el) {
      bindSwitch(el, 'notifications');
    });
    document.querySelectorAll('button').forEach(function (el) {
      if ((el.textContent || '').trim() === 'Edit') {
        el.addEventListener('click', function (e) { e.preventDefault(); go('/app/edit'); });
      }
    });
  }

  /* ------------------------------------------------------------------ edit */
  function wireEdit() {
    // The design puts the component id on the wrapping <label>, not the input.
    var nameInput = document.querySelector('#input-field-text input, [data-component-id="input-field-text"] input') || document.getElementById('input-field-text');
    function fillName(name) {
      if (!nameInput || !name) { return; }
      nameInput.value = name;
      nameInput.setAttribute('value', name);
    }
    api('/api/agents').then(function (d) {
      var agent = ((d && d.agents) || []).filter(function (a) { return a.id === AGENT; })[0];
      if (!agent) { return; }
      fillName(agent.name || '');
      // The screen's own script writes a placeholder name after load; re-apply ours.
      setTimeout(function () { fillName(agent.name || ''); }, 400);
      setTimeout(function () { fillName(agent.name || ''); }, 1200);
    });
    var done = null;
    document.querySelectorAll('button').forEach(function (el) {
      if ((el.textContent || '').trim() === 'Done') { done = el; }
    });
    if (done) {
      done.addEventListener('click', function (e) {
        e.preventDefault();
        var name = (nameInput && nameInput.value || '').trim();
        if (!name) { toast('Naam khali hai'); return; }
        api('/api/agents/' + encodeURIComponent(AGENT), { method: 'POST', body: { name: name } }).then(function (r) {
          toast(r && r.ok ? 'Naam save ho gaya' : ((r && r.error) || 'Save fail'));
          if (r && r.ok) { setTimeout(function () { go('/app/profile'); }, 600); }
        });
      });
    }
    // Voice / Speed / Language chips persist through /api/settings.
    document.querySelectorAll('button').forEach(function (el) {
      var text = (el.textContent || '').trim();
      if (/^Voice\b/.test(text)) {
        el.addEventListener('click', function (e) {
          e.preventDefault();
          modal('Voice', [{ name: 'voice', label: 'Voice replies', options: ['On', 'Off'], value: SETTINGS.voice === false ? 'Off' : 'On' }], function (v) {
            saveSetting('voice', v.voice === 'On');
          });
        });
      } else if (/^Speed\b/.test(text)) {
        el.addEventListener('click', function (e) {
          e.preventDefault();
          modal('Speed', [{ name: 'voice_speed', label: 'Speaking speed', options: ['0.8x', '1x', '1.2x', '1.5x'], value: SETTINGS.voice_speed || '1x' }], function (v) {
            saveSetting('voice_speed', v.voice_speed);
          });
        });
      } else if (/^Language\b/.test(text)) {
        el.addEventListener('click', function (e) {
          e.preventDefault();
          modal('Language', [{ name: 'voice_language', label: 'Reply language', options: ['Auto', 'Hindi', 'English'], value: SETTINGS.voice_language || 'Auto' }], function (v) {
            saveSetting('voice_language', v.voice_language);
          });
        });
      }
    });
  }

  /* -------------------------------------------------------------- settings */
  function switchVisual(el, on) {
    el.setAttribute('aria-checked', on ? 'true' : 'false');
    var thumb = el.querySelector('.toggle-thumb');
    if (thumb) {
      thumb.classList.toggle('translate-x-5', on);
      thumb.classList.toggle('translate-x-0', !on);
    }
    el.style.opacity = on ? '1' : '.6';
  }

  var KEY_FOR_LABEL = {
    'Haptics': 'haptics',
    'Notifications': 'notifications',
    'Toggle Lumis notifications': 'notifications'
  };

  function syncSwitch(el, key) {
    var value = SETTINGS[key];
    var on = value === undefined ? el.getAttribute('aria-checked') === 'true' : !!value;
    switchVisual(el, on);
  }

  function bindSwitch(el, key) {
    syncSwitch(el, key);
  }

  function saveSetting(key, value) {
    var body = {};
    body[key] = value;
    api('/api/settings', { method: 'POST', body: body }).then(function (d) {
      if (d && d.ok) {
        SETTINGS[key] = value;
        toast('Saved');
      } else {
        toast((d && d.error) || 'Save fail');
      }
    });
  }

  // Rows with no backend at all are hidden; rows that will get one get a "Soon" chip.
  var HIDE_ROWS = ['Lumis Pro Subscription', 'Manage devices', 'Billing', 'Invoices', 'Payment methods', 'Usage'];
  var SOON_ROWS = ['Appearance', 'Language', 'Data sharing', 'Permissions', 'Time zone'];

  function rowFor(label) {
    var found = [];
    document.querySelectorAll('main span, main p, main div, main h2, main h3').forEach(function (el) {
      if (el.children.length) { return; }
      if ((el.textContent || '').trim() !== label) { return; }
      var row = el.closest('a, label, button') || el.parentElement;
      if (row && found.indexOf(row) === -1) { found.push(row); }
    });
    return found;
  }

  function tidyRows() {
    HIDE_ROWS.forEach(function (label) {
      rowFor(label).forEach(function (row) { row.style.display = 'none'; });
    });
    SOON_ROWS.forEach(function (label) {
      rowFor(label).forEach(function (row) {
        if (row.querySelector('.lumis-soon')) { return; }
        var badge = document.createElement('span');
        badge.className = 'lumis-soon';
        badge.textContent = 'Soon';
        badge.style.cssText = 'margin-left:8px;flex:0 0 auto;font:600 10px/1 system-ui,sans-serif;letter-spacing:.02em;padding:4px 7px;border-radius:999px;background:rgba(127,127,127,.25);border:1px solid rgba(127,127,127,.3)';
        row.appendChild(badge);
        row.addEventListener('click', function (e) {
          e.preventDefault();
          e.stopPropagation();
          toast('Ye setting abhi backend se connected nahi hai — jaldi aa rahi hai');
        }, true);
      });
    });
  }

  function wireSettings() {
    document.querySelectorAll('[role="switch"]').forEach(function (el) {
      var key = KEY_FOR_LABEL[el.getAttribute('aria-label') || ''];
      if (key) { syncSwitch(el, key); }
    });
    tidyRows();
    mountVaultSection();
    wireVaultRow();
  }

  // One delegated handler for every switch: the design wraps each switch in a
  // <label>, and per-element listeners were unreliable there.
  var lastSwitchAt = 0;
  document.addEventListener('click', function (e) {
    var el = e.target && e.target.closest ? e.target.closest('[role="switch"]') : null;
    if (!el) { return; }
    e.preventDefault();
    e.stopPropagation();
    var now = Date.now();
    if (now - lastSwitchAt < 400) { return; }
    lastSwitchAt = now;
    var key = KEY_FOR_LABEL[el.getAttribute('aria-label') || ''];
    if (!key) {
      toast('Ye setting backend se connected nahi hai');
      return;
    }
    var next = el.getAttribute('aria-checked') !== 'true';
    switchVisual(el, next);
    SETTINGS[key] = next;
    saveSetting(key, next);
  }, true);

  function wireVaultRow() {
    rowFor('Vault').forEach(function (row) {
      if (row.querySelector('.lumis-soon')) { return; }
      row.addEventListener('click', function (e) {
        e.preventDefault();
        e.stopPropagation();
        var list = document.getElementById('lumis-vault-list');
        var box = list ? list.closest('section') : null;
        if (!box) { return; }
        box.scrollIntoView({ behavior: 'smooth', block: 'center' });
        box.style.transition = 'box-shadow .25s ease';
        box.style.boxShadow = '0 0 0 2px #4F7BFF';
        setTimeout(function () { box.style.boxShadow = 'none'; }, 1800);
      }, true);
    });
  }

  function mountVaultSection() {
    var host = document.querySelector('main') || document.body;
    var box = document.createElement('section');
    box.style.margin = '16px';
    box.style.padding = '14px';
    box.style.borderRadius = '16px';
    box.style.background = 'rgba(127,127,127,.12)';
    box.style.border = '1px solid rgba(127,127,127,.2)';
    box.style.font = '400 14px/1.4 system-ui,sans-serif';
    box.innerHTML = '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px">' +
      '<b style="font-size:15px">Saved keys (Vault)</b>' +
      '<button type="button" id="lumis-vault-add" style="border-radius:10px;padding:7px 12px;border:1px solid rgba(127,127,127,.35);background:transparent;color:inherit;font:600 13px system-ui">+ Add key</button>' +
      '</div><div class="lumis-keys" id="lumis-vault-list">Loading…</div>';
    host.appendChild(box);
    box.querySelector('#lumis-vault-add').onclick = function () {
      modal('Add key', [
        { name: 'key_name', label: 'Name (e.g. GROQ_API_KEY)', placeholder: 'MY_API_KEY' },
        { name: 'value', label: 'Value', type: 'password' },
        { name: 'category', label: 'Category', options: ['model', 'cloud', 'messaging', 'other'], value: 'model' }
      ], function (v) {
        if (!v.key_name || !v.value) { toast('Naam aur value chahiye'); return; }
        api('/api/vault', { method: 'POST', body: { key_name: v.key_name, value: v.value, category: v.category } }).then(function (r) {
          toast(r && r.ok ? 'Key save ho gayi — bina redeploy live' : ((r && r.error) || 'Save fail'));
          loadVault();
        });
      });
    };
    loadVault();
  }

  function loadVault() {
    var list = document.getElementById('lumis-vault-list');
    if (!list) { return; }
    api('/api/vault').then(function (d) {
      var keys = (d && d.keys) || [];
      if (!keys.length) {
        list.innerHTML = '<div style="opacity:.6">Abhi koi key saved nahi hai.</div>';
        return;
      }
      list.innerHTML = keys.map(function (k) {
        return '<div class="lumis-key"><span><b>' + esc(k.key_name) + '</b><br><span style="opacity:.7">' + esc(k.masked_value || '••••') + ' · ' + esc(k.category || 'other') + '</span></span>' +
          '<button type="button" data-del="' + esc(k.key_name) + '">Delete</button></div>';
      }).join('');
      list.querySelectorAll('[data-del]').forEach(function (btn) {
        btn.onclick = function () {
          var name = btn.getAttribute('data-del');
          api('/api/vault/' + encodeURIComponent(name), { method: 'DELETE' }).then(function (r) {
            toast(r && r.ok ? 'Key delete ho gayi' : 'Delete fail');
            loadVault();
          });
        };
      });
    });
  }

  /* ------------------------------------------------------------------ apps */
  function wireApps() {
    var countEl = document.getElementById('connected-count');
    api('/api/connectors/status').then(function (d) {
      var items = (d && d.connectors) || [];
      if (!items.length) { return; }
      if (countEl) {
        var connected = items.filter(function (i) { return i.connected; }).length;
        countEl.textContent = connected + ' connected';
      }
      var host = null;
      document.querySelectorAll('button').forEach(function (el) {
        var t = (el.textContent || '').trim();
        if (!host && (t === 'Connect' || t === 'Connected')) {
          host = el.closest('div[class]') && el.closest('div[class]').parentNode;
        }
      });
      if (!host) { return; }
      host.innerHTML = '';
      items.forEach(function (item) {
        var row = document.createElement('div');
        row.style.cssText = 'display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 16px;margin:8px 16px;border-radius:14px;background:rgba(127,127,127,.12);border:1px solid rgba(127,127,127,.2);font:400 14px system-ui,sans-serif';
        row.innerHTML = '<span><b style="font-weight:600">' + esc(item.label) + '</b><br><span style="opacity:.7;font-size:12px">' + (item.connected ? 'connected' : 'not connected') + '</span></span>';
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.textContent = item.connected ? 'Configure' : 'Connect';
        btn.style.cssText = 'border-radius:10px;padding:7px 12px;border:1px solid rgba(127,127,127,.35);background:transparent;color:inherit;font:600 13px system-ui';
        btn.onclick = function () {
          var suggested = (item.id || '').toUpperCase().replace(/[^A-Z0-9]+/g, '_') + '_API_KEY';
          modal(item.label, [
            { name: 'key_name', label: 'Vault key name', value: suggested },
            { name: 'value', label: item.connected ? 'New value (replace)' : 'Value', type: 'password' },
            { name: 'category', label: 'Category', options: ['model', 'cloud', 'messaging', 'other'], value: item.id === 'telegram' ? 'messaging' : (item.id === 'daytona' || item.id === 'steel' ? 'cloud' : 'model') }
          ], function (v) {
            if (!v.key_name || !v.value) { toast('Naam aur value chahiye'); return; }
            api('/api/vault', { method: 'POST', body: { key_name: v.key_name, value: v.value, category: v.category } }).then(function (r) {
              toast(r && r.ok ? 'Save ho gaya — runtime me live' : ((r && r.error) || 'Save fail'));
              setTimeout(function () { location.reload(); }, 800);
            });
          });
        };
        row.appendChild(btn);
        host.appendChild(row);
      });
    });
    document.querySelectorAll('[data-category]').forEach(function (chip) {
      chip.addEventListener('click', function () {
        document.querySelectorAll('[data-category]').forEach(function (c) {
          c.setAttribute('aria-pressed', c === chip ? 'true' : 'false');
        });
      });
    });
  }

  /* ---------------------------------------------------------------- create */
  function wireCreate() {
    var nameInput = document.getElementById('bot-name-input');
    var createBtn = document.getElementById('create-bot-btn');
    var preview = document.getElementById('mascot-preview-img');
    var chosen = 'mascot-01';
    api('/api/mascots').then(function (d) {
      var list = (d && d.mascots) || [];
      var buttons = Array.prototype.slice.call(document.querySelectorAll('[aria-label$="mascot"]'));
      buttons.forEach(function (btn, i) {
        btn.addEventListener('click', function () {
          var pick = list[i] || list[0];
          if (!pick) { return; }
          chosen = pick.id;
          if (preview) { preview.src = pick.thumb; }
          buttons.forEach(function (b) { b.style.outline = b === btn ? '2px solid #4F7BFF' : 'none'; });
        });
      });
      if (preview && list[0]) { preview.src = list[0].thumb; }
    });
    if (createBtn) {
      createBtn.addEventListener('click', function (e) {
        e.preventDefault();
        var name = (nameInput && nameInput.value || '').trim();
        if (!name) { toast('Bot ka naam chahiye'); return; }
        createBtn.disabled = true;
        api('/api/agents', { method: 'POST', body: { name: name, persona: '', mascot_id: chosen } }).then(function (r) {
          createBtn.disabled = false;
          if (r && r.ok && r.agent) {
            localStorage.setItem('lumis-agent', r.agent.id);
            toast('Bot ban gaya');
            setTimeout(function () { go('/app', 'agent=' + encodeURIComponent(r.agent.id)); }, 500);
          } else {
            toast((r && r.error) || 'Create fail');
          }
        });
      });
    }
  }

  /* ------------------------------------------------------------------ boot */
  function boot() {
    mountNav();
    bindBack();
    api('/api/settings').then(function (d) {
      SETTINGS = (d && d.settings) || {};
      if (screen === 'profile') { wireProfile(); }
      if (screen === 'settings') { wireSettings(); }
      if (screen === 'chat') { wireChat(); }
      if (screen === 'edit') { wireEdit(); }
      if (screen === 'apps') { wireApps(); }
      if (screen === 'create') { wireCreate(); }
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
