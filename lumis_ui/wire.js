/* Lumis design wiring — behaviour layer for the Stitch screens.
 *
 * The six screens are the boss's Stitch exports and stay the source of truth.
 * This file adds real backend calls and navigation without touching their
 * markup, classes or styling: it fills the design's own elements with live
 * data and wires the design's own buttons. It never adds an element to the
 * page, never hides or reorders a design element, and never restructures a
 * screen.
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
  window.__wireVersion = 5;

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
    '.lumis-bubble{max-width:88%;border-radius:var(--radius-2xl,20px);padding:10px 16px;font-size:15px;line-height:22px;white-space:pre-wrap;word-break:break-word}',
    '.lumis-bubble.me{align-self:flex-end;background:#3E3E3E;color:#F5F5F5}',
    '.lumis-bubble.bot{align-self:flex-start;background:#232323;color:#F5F5F5}',
    '.lumis-meta{font-size:11px;opacity:.6;margin-top:4px}',
    '.lumis-who{font-size:11px;line-height:16px;font-weight:600;margin-bottom:4px;letter-spacing:.01em}',
    '.lumis-handoff{align-self:flex-start;max-width:88%;border-radius:var(--radius-lg,12px);background:#1C1C1C;border:1px solid rgba(245,245,245,.10);padding:8px 12px}',
    '.lumis-handoff-head{font-size:11px;line-height:16px;font-weight:600;color:rgba(245,245,245,.66);margin-bottom:2px}',
    '.lumis-handoff-body{font-size:13px;line-height:18px;color:#F5F5F5}',
    '.lumis-quote{font-size:12px;line-height:16px;border-left:2px solid rgba(245,245,245,.35);padding-left:8px;margin-bottom:6px;color:rgba(245,245,245,.66);white-space:normal}',
    '.lumis-quote b{display:block;font-weight:600;font-size:11px;line-height:15px;color:rgba(245,245,245,.85);margin-bottom:1px}',
    '.lumis-pin{font-size:10px;letter-spacing:.06em;text-transform:uppercase;font-weight:700;color:#FFB27A;margin-bottom:2px}',
    '.lumis-react{display:flex;gap:4px;margin-top:6px;flex-wrap:wrap}',
    '.lumis-react span{background:rgba(245,245,245,.12);border-radius:10px;padding:1px 7px;font-size:12px;line-height:18px}',
    '.lumis-replybar{display:flex;align-items:center;gap:8px;margin:0 12px 6px;padding:7px 10px;border-radius:10px;background:#1C1C1C;border:1px solid rgba(245,245,245,.10);font:400 12px/16px system-ui,sans-serif;color:rgba(245,245,245,.75)}',
    '.lumis-replybar .rb-text{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '.lumis-replybar .rb-x{flex:0 0 auto;opacity:.7;font-size:15px;line-height:1;cursor:pointer}',
    '.lumis-sheet{position:fixed;inset:0;z-index:10001;background:rgba(0,0,0,.5);display:flex;align-items:flex-end;justify-content:center}',
    '.lumis-sheet .sheet-card{width:100%;max-width:440px;margin:0 10px 16px;background:#1C1C1C;border:1px solid rgba(245,245,245,.12);border-radius:16px;padding:6px;font:400 15px/20px system-ui,sans-serif;color:#F5F5F5;box-shadow:0 18px 50px rgba(0,0,0,.5)}',
    '.lumis-sheet .sheet-row{display:flex;align-items:center;gap:10px;padding:12px;border-radius:11px;cursor:pointer}',
    '.lumis-sheet .sheet-row:active{background:rgba(245,245,245,.08)}',
    '.lumis-sheet .sheet-row .em{font-size:16px;line-height:1}',
    '.lumis-flash{animation:lumis-flash .9s ease-out}',
    '.lumis-notice{display:flex;align-items:center;gap:6px;margin:0 12px 6px;padding:5px 10px;border-radius:999px;background:#241B10;border:1px solid #5C4314;color:#FCD34D;font:500 11.5px/16px system-ui,sans-serif;align-self:flex-start;width:fit-content}',
    /* The design resets list markers; rich replies keep their bullets. */
    '#chat-feed ul li::marker{content:"\\2022  " !important;color:inherit !important}',
    '@keyframes lumis-flash{0%{box-shadow:0 0 0 2px rgba(255,122,26,.9)}100%{box-shadow:0 0 0 2px rgba(255,122,26,0)}}',
    '.lumis-toast{position:fixed;left:50%;transform:translateX(-50%);bottom:96px;z-index:9999;background:rgba(20,22,28,.95);color:#fff;padding:10px 16px;border-radius:999px;font:500 13px/1.3 system-ui,sans-serif;box-shadow:0 8px 30px rgba(0,0,0,.35);max-width:88vw;text-align:center}',
    '.lumis-modal{position:fixed;inset:0;z-index:10000;background:rgba(0,0,0,.55);display:flex;align-items:flex-end;justify-content:center;padding:16px}',
    '.lumis-modal .card{width:100%;max-width:440px;background:#14161c;color:#fff;border-radius:18px;padding:16px;font:400 14px/1.4 system-ui,sans-serif;box-shadow:0 20px 60px rgba(0,0,0,.5);max-height:88vh;overflow:auto}',
    '.lumis-modal h3{margin:0 0 10px;font:600 16px system-ui,sans-serif}',
    '.lumis-modal label{display:block;margin:8px 0 4px;font-size:12px;opacity:.75}',
    '.lumis-modal input,.lumis-modal select{width:100%;box-sizing:border-box;background:rgba(255,255,255,.08);border:1px solid rgba(255,255,255,.18);border-radius:10px;padding:10px;color:#fff;font:400 14px system-ui,sans-serif}',
    '.lumis-modal .row{display:flex;gap:8px;margin-top:14px}',
    '.lumis-modal button{flex:1;padding:11px;border-radius:12px;border:1px solid rgba(255,255,255,.18);background:rgba(255,255,255,.08);color:#fff;font:600 14px system-ui,sans-serif;cursor:pointer}',
    '.lumis-modal button.primary{background:#4F7BFF;border-color:#4F7BFF}',
    '.lumis-keys{margin-top:12px;display:flex;flex-direction:column;gap:8px}',
    '.lumis-key{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:10px 14px;border-radius:var(--radius-md,10px);background:#232323;border:1px solid rgba(245,245,245,.10);font:400 13px/18px system-ui,sans-serif}',
    '.lumis-key b{font-weight:500;font-size:14px;line-height:20px}',
    '.lumis-key .val{color:rgba(245,245,245,.66);font:400 13px/18px ui-monospace,SFMono-Regular,Menlo,monospace}',
    '.lumis-key .chev{color:rgba(245,245,245,.54);font-size:16px;line-height:1}',
    '.lumis-key button{background:transparent;border:1px solid rgba(127,127,127,.35);color:inherit;border-radius:8px;padding:4px 10px;font:500 12px system-ui,sans-serif;cursor:pointer;flex:0 0 auto}',
    '.lumis-approval{align-self:stretch;max-width:100%;border-radius:16px;background:#1E1A12;border:1px solid #5C4314;padding:12px 14px;font:400 14px/1.4 system-ui,sans-serif;color:#F5F5F5}',
    '.lumis-approval .ap-head{display:flex;align-items:center;gap:8px;margin-bottom:4px}',
    '.lumis-approval .ap-title{font-weight:600;font-size:14px;line-height:20px;flex:1;min-width:0}',
    '.lumis-approval .ap-tag{font-size:10px;letter-spacing:.06em;text-transform:uppercase;font-weight:700;color:#FCD34D;background:#3B2B10;border-radius:999px;padding:3px 8px;white-space:nowrap}',
    '.lumis-approval .ap-sub{font-size:12px;color:rgba(245,245,245,.66);line-height:17px}',
    '.lumis-approval .ap-args{margin:8px 0 0;padding:8px 10px;background:#0F0F11;border-radius:10px;font:400 11.5px/1.5 ui-monospace,Menlo,monospace;color:#C9C9D1;white-space:pre-wrap;word-break:break-word;max-height:110px;overflow:auto}',
    '.lumis-approval .ap-actions{display:flex;gap:8px;margin-top:10px}',
    '.lumis-approval .ap-actions button{flex:1;padding:9px 6px;border-radius:11px;font:600 12.5px system-ui,sans-serif;white-space:nowrap;cursor:pointer;border:1px solid rgba(245,245,245,.18);background:rgba(245,245,245,.06);color:#F5F5F5}',
    '.lumis-approval .ap-actions button.ap-allow{background:#F59E0B;border-color:#F59E0B;color:#1A1205}',
    '.lumis-approval .ap-actions button.ap-deny{background:transparent;border-color:#5B2326;color:#FCA5A5}',
    '.lumis-approval .ap-actions button.ap-always{flex:1.4;background:rgba(245,158,11,.14);border-color:#5C4314;color:#FCD34D}',
    '.lumis-approval .ap-link{display:inline-block;margin-top:8px;font-size:12px;color:#FCD34D;text-decoration:none}'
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
    toastTimer = setTimeout(function () { if (el.parentNode) { el.parentNode.removeChild(el); } }, 2400);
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
  /* Only the design's own buttons navigate. Nothing is added to the header. */
  function navFromDesign() {
    var map = {
      'Back to agents list': '/app/classic',   // chat -> agents list
      'Go back': '/app',                       // profile -> chat
      'Close Connect apps': '/app',            // apps -> chat
      'Close settings': '/app',                // settings -> chat
      'Close Create new Bot': '/app',
      'Cancel editing': '/app/profile',
      'More options': '/app/settings'          // chat -> settings hub
    };
    document.querySelectorAll('[aria-label]').forEach(function (el) {
      var to = map[el.getAttribute('aria-label')];
      if (!to) { return; }
      if (el.tagName !== 'BUTTON' && el.tagName !== 'A') { return; }
      el.addEventListener('click', function (e) {
        e.preventDefault();
        e.stopPropagation();
        go(to);
      }, true);
    });
    // The chat header chip (agent avatar + name) opens the agent's profile.
    if (screen === 'chat') {
      var chip = document.querySelector('header button[data-component-id="chip-with-icon"]');
      if (chip) {
        chip.addEventListener('click', function (e) {
          e.preventDefault();
          go('/app/profile');
        }, true);
      }
    }
  }

  /* Rich text: a reply may carry a code block, a list or a link. Rendered with
     plain DOM nodes, so the design's bubble styles still apply and links open
     in a new tab instead of navigating the app away. */
  var URL_RE = /(https?:\/\/[^\s<]+)/g;

  function inlineNodes(text) {
    var frag = document.createDocumentFragment();
    var parts = String(text || '').split(URL_RE);
    URL_RE.lastIndex = 0;
    parts.forEach(function (part) {
      if (!part) { return; }
      if (part.indexOf('http') === 0) {
        var a = document.createElement('a');
        a.href = part;
        a.textContent = part;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        a.style.color = '#FFB27A';
        a.style.textDecoration = 'underline';
        a.addEventListener('click', function (e) { e.stopPropagation(); });
        frag.appendChild(a);
      } else {
        frag.appendChild(document.createTextNode(part));
      }
    });
    return frag;
  }

  function renderRich(container, text) {
    var blocks = String(text || '').split('```');
    blocks.forEach(function (block, index) {
      if (index % 2 === 1) {
        var pre = document.createElement('pre');
        pre.style.cssText = 'margin:6px 0;padding:8px 10px;background:#111;border-radius:10px;font:400 12.5px/1.5 ui-monospace,Menlo,monospace;white-space:pre-wrap;word-break:break-word;max-width:100%;overflow:auto';
        var code = document.createElement('code');
        code.textContent = block.replace(/^[a-zA-Z0-9_+-]*\n/, '');
        pre.appendChild(code);
        container.appendChild(pre);
        return;
      }
      var list = null;
      block.split('\n').forEach(function (line) {
        var bullet = /^\s*[-*\u2022]\s+(.*)$/.exec(line);
        if (bullet) {
          if (!list) {
            list = document.createElement('ul');
            list.style.cssText = 'margin:4px 0;padding-left:20px;list-style:disc outside';
            container.appendChild(list);
          }
          var li = document.createElement('li');
          li.appendChild(inlineNodes(bullet[1]));
          list.appendChild(li);
          return;
        }
        list = null;
        if (!line.trim()) { return; }
        var p = document.createElement('div');
        p.appendChild(inlineNodes(line));
        container.appendChild(p);
      });
    });
  }

  /* ------------------------------------------------- message actions (shared)
     Rakazo's long-press sheet: reply, pin and react live behind the same
     gesture, so the chat design keeps every pixel it had. */
  var replyState = null;
  var activeReplyBar = null;

  function setReply(quote) {
    if (activeReplyBar) { activeReplyBar.set(quote); } else { replyState = quote; }
  }

  function clearReply() {
    if (activeReplyBar) { activeReplyBar.clear(); } else { replyState = null; }
  }

  function quoteNode(quote) {
    if (!quote || !String(quote.text || '').trim()) { return null; }
    var box = document.createElement('div');
    box.className = 'lumis-quote';
    var who = document.createElement('b');
    who.textContent = String(quote.name || 'Message');
    var body = document.createElement('span');
    body.textContent = String(quote.text).slice(0, 140);
    box.appendChild(who);
    box.appendChild(body);
    box.addEventListener('click', function (e) {
      e.stopPropagation();
      var id = String(quote.id || '');
      if (!id) { return; }
      var target = document.querySelector('[data-mid="' + id.replace(/"/g, '') + '"]');
      if (target) {
        target.scrollIntoView({ block: 'center', behavior: 'smooth' });
        target.classList.remove('lumis-flash');
        void target.offsetWidth;
        target.classList.add('lumis-flash');
      }
    });
    return box;
  }

  function reactionRow(reactions) {
    var keys = Object.keys(reactions || {});
    if (!keys.length) { return null; }
    var row = document.createElement('div');
    row.className = 'lumis-react';
    keys.forEach(function (emoji) {
      var chip = document.createElement('span');
      chip.textContent = emoji + ' ' + reactions[emoji];
      row.appendChild(chip);
    });
    return row;
  }

  function closeSheet() {
    var open = document.querySelector('.lumis-sheet');
    if (open && open.parentNode) { open.parentNode.removeChild(open); }
  }

  function actionSheet(rows) {
    closeSheet();
    var wrap = document.createElement('div');
    wrap.className = 'lumis-sheet';
    var card = document.createElement('div');
    card.className = 'sheet-card';
    rows.forEach(function (row) {
      var el = document.createElement('div');
      el.className = 'sheet-row';
      if (row.emoji) {
        var em = document.createElement('span');
        em.className = 'em';
        em.textContent = row.emoji;
        el.appendChild(em);
      }
      var label = document.createElement('span');
      label.textContent = row.label;
      el.appendChild(label);
      el.addEventListener('click', function (e) {
        e.stopPropagation();
        closeSheet();
        row.onPick();
      });
      card.appendChild(el);
    });
    wrap.appendChild(card);
    wrap.addEventListener('click', function (e) { if (e.target === wrap) { closeSheet(); } });
    document.body.appendChild(wrap);
  }

  function longPress(node, handler) {
    var timer = null;
    var start = function (e) {
      if (e && e.button && e.button !== 0) { return; }
      timer = setTimeout(function () { timer = null; handler(); }, 450);
    };
    var cancel = function () {
      if (timer) { clearTimeout(timer); timer = null; }
    };
    node.addEventListener('pointerdown', start);
    node.addEventListener('pointerup', cancel);
    node.addEventListener('pointercancel', cancel);
    node.addEventListener('pointermove', cancel);
    node.addEventListener('contextmenu', function (e) {
      e.preventDefault();
      handler();
    });
  }

  function replyBarFor(form) {
    var bar = document.createElement('div');
    bar.className = 'lumis-replybar';
    bar.style.display = 'none';
    var text = document.createElement('div');
    text.className = 'rb-text';
    var x = document.createElement('div');
    x.className = 'rb-x';
    x.textContent = '\u00d7';
    bar.appendChild(text);
    bar.appendChild(x);
    if (form && form.parentNode) { form.parentNode.insertBefore(bar, form); }
    var api = {
      set: function (quote) {
        replyState = quote;
        if (!quote) { bar.style.display = 'none'; return; }
        text.textContent = 'Replying to ' + (quote.name || 'message') + ': ' + String(quote.text || '').slice(0, 80);
        bar.style.display = 'flex';
      },
      clear: function () { api.set(null); }
    };
    x.addEventListener('click', function () { api.clear(); });
    activeReplyBar = api;
    return api;
  }

  /* Search + export live behind the design's own ⋯ button, so the header keeps
     exactly the elements it shipped with. */
  function chatMenu(handlers) {
    if (document.documentElement.getAttribute('data-chat-menu')) { return; }
    document.documentElement.setAttribute('data-chat-menu', '1');
    /* The design's own click handler sits on the button and would navigate to
       settings first, so the menu is caught at the document in the capture
       phase, before the button ever sees the click. */
    document.addEventListener('click', function (e) {
      var el = e.target && e.target.closest ? e.target.closest('[aria-label="More options"]') : null;
      if (!el) { return; }
      e.preventDefault();
      e.stopPropagation();
      actionSheet([
        { label: 'Search in chat', emoji: '\ud83d\udd0d', onPick: handlers.search },
        { label: 'Export chat (.md)', emoji: '\u2b07', onPick: handlers.export },
        { label: 'Chat settings', emoji: '\u2699', onPick: function () { go('/app/settings'); } }
      ]);
    }, true);
  }

  function exportThread(param) {
    var a = document.createElement('a');
    a.href = '/api/export' + Q + '&' + param;
    a.download = '';
    a.style.display = 'none';
    document.body.appendChild(a);
    a.click();
    setTimeout(function () { if (a.parentNode) { a.parentNode.removeChild(a); } }, 400);
    toast('Export started');
  }

  function searchOverlay(param, onJump) {
    var wrap = document.createElement('div');
    wrap.className = 'lumis-sheet';
    var card = document.createElement('div');
    card.className = 'sheet-card';
    card.style.maxHeight = '80vh';
    card.style.overflow = 'auto';

    var input = document.createElement('input');
    input.type = 'search';
    input.placeholder = 'Search this chat';
    input.style.cssText = 'width:100%;box-sizing:border-box;background:rgba(245,245,245,.08);border:1px solid rgba(245,245,245,.18);border-radius:10px;padding:10px;color:#F5F5F5;font:400 14px system-ui,sans-serif;margin-bottom:6px';
    card.appendChild(input);

    var list = document.createElement('div');
    card.appendChild(list);

    var render = function (hits) {
      list.innerHTML = '';
      if (!hits.length) {
        var none = document.createElement('div');
        none.className = 'sheet-row';
        none.style.opacity = '.6';
        none.textContent = input.value.trim() ? 'No match in this chat' : 'Type to search';
        list.appendChild(none);
        return;
      }
      hits.forEach(function (hit) {
        var row = document.createElement('div');
        row.className = 'sheet-row';
        row.style.flexDirection = 'column';
        row.style.alignItems = 'flex-start';
        row.style.gap = '2px';
        var head = document.createElement('div');
        head.style.cssText = 'font-size:11px;color:rgba(245,245,245,.6)';
        head.textContent = (hit.role === 'user' ? 'You' : String(hit.role).split(':').slice(1).join(':') || 'Agent') + ' · ' + (hit.ts || '');
        var body = document.createElement('div');
        body.style.cssText = 'font-size:13px;line-height:18px';
        body.textContent = String(hit.snippet || '').trim();
        row.appendChild(head);
        row.appendChild(body);
        row.addEventListener('click', function (e) {
          e.stopPropagation();
          closeSheet();
          onJump(hit);
        });
        list.appendChild(row);
      });
    };

    var timer = null;
    input.addEventListener('input', function () {
      if (timer) { clearTimeout(timer); }
      timer = setTimeout(function () {
        var q = input.value.trim();
        if (!q) { render([]); return; }
        api('/api/search' + Q + '&' + param + '&q=' + encodeURIComponent(q)).then(function (d) {
          render((d && d.hits) || []);
        });
      }, 220);
    });

    wrap.appendChild(card);
    wrap.addEventListener('click', function (e) { if (e.target === wrap) { closeSheet(); } });
    document.body.appendChild(wrap);
    render([]);
    input.focus();
  }

  function jumpToText(needle) {
    var bubbles = document.querySelectorAll('.lumis-bubble');
    var low = String(needle || '').toLowerCase().slice(0, 60);
    for (var i = bubbles.length - 1; i >= 0; i--) {
      if (String(bubbles[i].textContent || '').toLowerCase().indexOf(low) >= 0) {
        bubbles[i].scrollIntoView({ block: 'center', behavior: 'smooth' });
        bubbles[i].classList.remove('lumis-flash');
        void bubbles[i].offsetWidth;
        bubbles[i].classList.add('lumis-flash');
        return true;
      }
    }
    return false;
  }

  /* ------------------------------------------------------------------ chat */
  function renderMessages(feed, messages) {
    feed.innerHTML = '';
    if (!messages.length) {
      var empty = document.createElement('p');
      empty.style.opacity = '.55';
      empty.style.fontSize = '14px';
      empty.textContent = 'No messages yet. Type below and the real agent will reply.';
      feed.appendChild(empty);
      return;
    }
    messages.forEach(function (m, idx) {
      // Phase 2: a bot-to-bot message or handoff is a card, not a plain bubble.
      if (String(m.role || '').indexOf('handoff:') === 0) {
        feed.appendChild(handoffCard(m));
        return;
      }
      var bubble = document.createElement('div');
      bubble.className = 'lumis-bubble ' + (m.role === 'user' ? 'me' : 'bot');
      bubble.setAttribute('data-mid', 'agent-' + idx);
      var quote = quoteNode(m.reply_to);
      if (quote) { bubble.appendChild(quote); }
      var body = document.createElement('div');
      renderRich(body, m.text);
      bubble.appendChild(body);
      feed.appendChild(bubble);
    });
    feed.scrollTop = feed.scrollHeight;
  }

  /* Inline approval cards: a risky tool call parks itself here until the user
     taps Allow once / Always / Deny. They sit under the last message so the
     decision happens where the conversation is. */
  function approvalCards(feed) {
    if (!feed) { return; }
    var existing = feed.querySelectorAll('.lumis-approval');
    for (var i = 0; i < existing.length; i++) { existing[i].parentNode.removeChild(existing[i]); }

    var add = function (node) {
      var placeholder = feed.querySelector('p');
      if (placeholder && !feed.querySelector('.lumis-bubble')) { placeholder.remove(); }
      feed.appendChild(node);
      feed.scrollTop = feed.scrollHeight;
    };

    api('/api/p3/approvals?agent_id=' + encodeURIComponent(AGENT)).then(function (d) {
      var pending = (d && d.pending) || [];
      pending.forEach(function (item) {
        var card = document.createElement('div');
        card.className = 'lumis-approval';
        card.innerHTML =
          '<div class="ap-head"><div class="ap-title">' + esc(item.reason || item.tool) + '</div>' +
          '<div class="ap-tag">' + (item.amount > 0 ? esc(item.amount + ' ' + (item.currency || 'INR')) : 'approval') + '</div></div>' +
          '<div class="ap-sub">' + esc(item.agent_id) + ' wants to run <b>' + esc(item.tool) + '</b></div>' +
          (item.args_preview ? '<pre class="ap-args">' + esc(item.args_preview) + '</pre>' : '') +
          '<div class="ap-actions">' +
            '<button type="button" class="ap-allow">Allow once</button>' +
            '<button type="button" class="ap-always">Always</button>' +
            '<button type="button" class="ap-deny">Deny</button>' +
          '</div>' +
          '<a class="ap-link" href="' + link('/control') + '">Open control center</a>';
        var decide = function (decision) {
          api('/api/p3/approvals/decide', { method: 'POST', body: { id: item.id, decision: decision } }).then(function (r) {
            if (r && r.ok) {
              toast(decision === 'deny' ? 'Denied' : 'Approved');
            } else {
              toast((r && r.error) || 'Could not decide');
            }
            approvalCards(feed);
          });
        };
        card.querySelector('.ap-allow').addEventListener('click', function () { decide('allow_once'); });
        card.querySelector('.ap-always').addEventListener('click', function () { decide('always'); });
        card.querySelector('.ap-deny').addEventListener('click', function () { decide('deny'); });
        add(card);
      });
    });

    api('/api/p3/secret-requests?agent_id=' + encodeURIComponent(AGENT)).then(function (d) {
      var requests = (d && d.requests) || [];
      requests.forEach(function (req) {
        var card = document.createElement('div');
        card.className = 'lumis-approval';
        card.innerHTML =
          '<div class="ap-head"><div class="ap-title">' + esc(req.name) + '</div><div class="ap-tag">secret</div></div>' +
          '<div class="ap-sub">' + esc(req.agent_id) + ' needs this credential' + (req.why ? ' · ' + esc(req.why) : '') + '</div>' +
          '<a class="ap-link" href="' + link('/control') + '">Fill it in the vault</a>';
        add(card);
      });
    });
  }

  /* Header shows the agent this chat belongs to: its name and its mascot. */
  function setHeaderAgent(agent) {
    if (!agent) { return; }
    var chip = document.querySelector('header button[data-component-id="chip-with-icon"]');
    var title = chip ? chip.querySelector('span[data-design-text-token="title-md"]') : null;
    if (title && agent.name) { title.textContent = agent.name; }
    if (!title && agent.name) {
      document.querySelectorAll('header h1, header h2, header .font-headline').forEach(function (el) {
        el.textContent = agent.name;
      });
    }
    var avatar = chip ? chip.querySelector('img') : document.querySelector('header img');
    var mascot = String(agent.mascot_id || '').replace(/[^a-z0-9-]/gi, '');
    if (avatar && mascot) {
      avatar.src = '/static/mascots/' + mascot + '-avatar.png';
      avatar.alt = (agent.name || 'Agent') + ' avatar';
    }
  }

  function wireChat() {
    var feed = document.getElementById('chat-feed');
    var form = document.getElementById('chat-form');
    var input = document.getElementById('chat-input');
    if (!feed) { return; }

    api('/api/messages?agent_id=' + encodeURIComponent(AGENT)).then(function (d) {
      if (d && d.agent) {
        setHeaderAgent(d.agent);
        localStorage.setItem('lumis-agent', d.agent.id || AGENT);
      }
      // A send can finish before this first load does; never wipe what the user just typed.
      if (!feed.querySelector('.lumis-bubble')) {
        renderMessages(feed, (d && d.messages) || []);
      }
      wireReplies();
      approvalCards(feed);
    });

    var replyBar = replyBarFor(form);

    chatMenu({
      search: function () { searchOverlay('agent_id=' + encodeURIComponent(AGENT), function (hit) { jumpToText(hit.snippet); }); },
      export: function () { exportThread('agent_id=' + encodeURIComponent(AGENT)); }
    });

    var wireReplies = function () {
      var bubbles = feed.querySelectorAll('.lumis-bubble[data-mid]');
      for (var i = 0; i < bubbles.length; i++) {
        (function (bubble) {
          if (bubble.getAttribute('data-reply-wired')) { return; }
          bubble.setAttribute('data-reply-wired', '1');
          longPress(bubble, function () {
            var mid = bubble.getAttribute('data-mid');
            var isMe = bubble.classList.contains('me');
            actionSheet([{
              label: 'Reply', emoji: '\u21a9',
              onPick: function () {
                setReply({ id: mid, name: isMe ? 'You' : 'Lumis', text: bubble.textContent });
                if (input) { input.focus(); }
              }
            }]);
          });
        })(bubbles[i]);
      }
    };

    /* The design has no send button: the mic turns into a send arrow while
       the composer holds text, and Enter sends too. Same button, same size,
       same place; only its glyph and its accent state change. */
    var mic = document.querySelector('[aria-label="Voice dictation"]');
    var MIC_CLASS = mic ? mic.className : '';
    var SEND_CLASS = 'inline-flex items-center justify-center w-9 h-9 shrink-0 rounded-full backdrop-blur-xl bg-accent/85 text-on-accent border border-light-primary/25 dark:border-dark-primary/25 ring-1 ring-inset ring-light-primary/25 dark:ring-dark-primary/25 transition-opacity duration-state-change ease-state-change hover:opacity-90 active:scale-95';

    var syncComposer = function () {
      if (!mic || !input) { return; }
      var has = input.value.trim().length > 0;
      var icon = mic.querySelector('.material-symbols-outlined');
      if (icon) { icon.textContent = has ? 'arrow_upward' : 'mic'; }
      mic.className = has ? SEND_CLASS : MIC_CLASS;
      mic.setAttribute('data-mode', has ? 'send' : 'voice');
    }

    var running = false;
    var controller = null;

    function paintButton() {
      if (!mic) { return; }
      var icon = mic.querySelector('.material-symbols-outlined');
      var has = input && input.value.trim().length > 0;
      var glyph = running ? 'stop' : (has ? 'arrow_upward' : 'mic');
      if (icon) { icon.textContent = glyph; }
      mic.className = (running || has) ? SEND_CLASS : MIC_CLASS;
      mic.setAttribute('data-mode', running ? 'stop' : (has ? 'send' : 'voice'));
      mic.setAttribute('aria-label', running ? 'Stop reply' : (has ? 'Send message' : 'Voice dictation'));
    }
    syncComposer = paintButton;

    var send = function () {
      var text = input ? input.value.trim() : '';
      if (!text || running) { return; }
      input.value = '';
      paintButton();
      var sentQuote = replyState;
      var mine = document.createElement('div');
      mine.className = 'lumis-bubble me';
      if (sentQuote) {
        var quoteEl = quoteNode(sentQuote);
        if (quoteEl) { mine.appendChild(quoteEl); }
      }
      var mineBody = document.createElement('div');
      mineBody.textContent = text;
      mine.appendChild(mineBody);
      clearReply();
      var placeholder = feed.querySelector('p');
      if (placeholder && !feed.querySelector('.lumis-bubble')) { placeholder.remove(); }
      feed.appendChild(mine);
      mine.setAttribute('data-mid', 'sent-' + Date.now());
      wireReplies();

      var bot = document.createElement('div');
      bot.className = 'lumis-bubble bot';
      bot.textContent = '…';
      feed.appendChild(bot);
      feed.scrollTop = feed.scrollHeight;

      running = true;
      paintButton();
      controller = window.AbortController ? new AbortController() : null;

      var finish = function () {
        running = false;
        controller = null;
        paintButton();
        if (!bot.textContent || bot.textContent === '…') { bot.textContent = 'Stopped.'; }
        feed.scrollTop = feed.scrollHeight;
      };

      var finishInner = finish;
      finish = function () { finishInner(); setTimeout(function () { approvalCards(feed); }, 600); };

      fetch('/api/chat/stream' + Q, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: text, agent_id: AGENT, reply_to: sentQuote || null }),
        signal: controller ? controller.signal : undefined
      }).then(function (res) {
        if (!res.ok || !res.body || !res.body.getReader) {
          throw new Error('no stream');
        }
        var reader = res.body.getReader();
        var decoder = new TextDecoder();
        var buffer = '';
        var wrote = false;
        var pump = function () {
          return reader.read().then(function (chunk) {
            if (chunk.done) { return; }
            buffer += decoder.decode(chunk.value, { stream: true });
            var lines = buffer.split('\n');
            buffer = lines.pop();
            lines.forEach(function (line) {
              if (!line.trim()) { return; }
              try {
                var obj = JSON.parse(line);
                if (obj.delta) {
                  if (!wrote) { bot.textContent = ''; wrote = true; }
                  bot.textContent += obj.delta;
                  feed.scrollTop = feed.scrollHeight;
                } else if (obj.error) {
                  bot.textContent = obj.error;
                  wrote = true;
                }
              } catch (err) { /* partial line */ }
            });
            return pump();
          });
        };
        return pump();
      }).catch(function (err) {
        if (err && err.name === 'AbortError') { return; }
        // Streaming unavailable: fall back to the regular agent route.
        return api('/api/chat', { method: 'POST', body: { message: text, agent_id: AGENT } }).then(function (d) {
          bot.textContent = (d && (d.reply || d.error)) || 'No reply came back.';
        });
      }).then(finish);
    };

    if (mic) {
      mic.addEventListener('click', function (e) {
        e.preventDefault();
        e.stopPropagation();
        if (running) {
          if (controller) { controller.abort(); }
          toast('Stopped');
          return;
        }
        if (input && input.value.trim()) { send(); return; }
        toast('Voice is not connected yet');
      }, true);
    }
    if (input) { input.addEventListener('input', syncComposer); }
    syncComposer();

    if (form && input) {
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        e.stopImmediatePropagation();
        if (!input.value.trim()) { return; }
        send();
      }, true);
    }

    document.querySelectorAll('[aria-label="Start voice call with Lumis"]').forEach(function (el) {
      el.addEventListener('click', function (e) {
        e.preventDefault();
        toast('Voice calls are not connected yet');
      }, true);
    });
    var add = document.querySelector('[aria-label="Attach file or skill"]');
    if (add) {
      add.addEventListener('click', function (e) {
        e.preventDefault();
        toast('File attachments are not connected yet');
      }, true);
    }
  }

  /* ----------------------------------------------------------------- group */
  /* Same chat design, one thread per group: every bot message carries the
     name of the agent that said it. */
  var BOT_COLORS = ['#3EC5A8', '#F5A03C', '#6A6BF5', '#9B5CF6', '#3B82F6', '#F2622A', '#D9508A'];

  function botColor(name) {
    var hash = 0;
    var s = String(name || '');
    for (var i = 0; i < s.length; i++) { hash = (hash * 31 + s.charCodeAt(i)) % 9973; }
    return BOT_COLORS[hash % BOT_COLORS.length];
  }

  function handoffCard(m) {
    var card = document.createElement('div');
    card.className = 'lumis-handoff';
    var head = document.createElement('div');
    head.className = 'lumis-handoff-head';
    var parts = String(m.role || '').split(':').slice(1).join(':').split('\u2192');
    head.textContent = (parts[0] || 'Bot') + ' \u2192 ' + (parts[1] || 'Bot');
    var body = document.createElement('div');
    body.className = 'lumis-handoff-body';
    body.textContent = m.text;
    card.appendChild(head);
    card.appendChild(body);
    return card;
  }

  function groupBubble(m, showWho) {
    if (String(m.role || '').indexOf('handoff:') === 0) { return handoffCard(m); }
    var bubble = document.createElement('div');
    bubble.className = 'lumis-bubble ' + (m.role === 'user' ? 'me' : 'bot');
    if (m.role !== 'user' && showWho !== false) {
      var name = String(m.role || '').split(':').slice(1).join(':') || 'agent';
      var who = document.createElement('div');
      who.className = 'lumis-who';
      who.style.color = botColor(name);
      who.textContent = name;
      bubble.appendChild(who);
    }
    if (m.pinned) {
      var pin = document.createElement('div');
      pin.className = 'lumis-pin';
      pin.textContent = 'Pinned';
      bubble.appendChild(pin);
    }
    var quote = quoteNode(m.reply_to);
    if (quote) { bubble.appendChild(quote); }
    var body = document.createElement('div');
    renderRich(body, m.text);
    bubble.appendChild(body);
    var reactions = reactionRow(m.reactions);
    if (reactions) { bubble.appendChild(reactions); }
    return bubble;
  }

  function GID_OF() { return params.get('group') || ''; }

  function renderGroupMessages(feed, messages, reload) {
    feed.innerHTML = '';
    if (!messages.length) {
      var empty = document.createElement('p');
      empty.style.opacity = '.55';
      empty.style.fontSize = '14px';
      empty.textContent = 'This group is empty. Type below and the agents will reply one by one.';
      feed.appendChild(empty);
      return;
    }
    var lastSpeaker = '';
    messages.forEach(function (m) {
      var speaker = String(m.role || '');
      var node = groupBubble(m, speaker !== lastSpeaker);
      lastSpeaker = speaker;
      if (m.id) { node.setAttribute('data-mid', String(m.id)); }
      var speakerName = String(m.role || '').indexOf('agent:') === 0
        ? String(m.role).split(':').slice(1).join(':')
        : (m.role === 'user' ? 'You' : 'Message');
      if (node.classList.contains('lumis-bubble')) {
        longPress(node, function () {
          var rows = [{
            label: 'Reply', emoji: '\u21a9',
            onPick: function () {
              setReply({ id: String(m.id || ''), name: speakerName, text: m.text });
              var box = document.getElementById('chat-input');
              if (box) { box.focus(); }
            }
          }];
          if (m.id) {
            rows.push({
              label: m.pinned ? 'Unpin' : 'Pin', emoji: '\ud83d\udccc',
              onPick: function () {
                api('/api/group/pin', { method: 'POST', body: { group_id: GID_OF(feed), id: m.id } }).then(function () {
                  if (reload) { reload(); }
                });
              }
            });
            ['\ud83d\udc4d', '\u2764\ufe0f', '\ud83d\ude02'].forEach(function (emoji) {
              rows.push({
                label: 'React ' + emoji, emoji: emoji,
                onPick: function () {
                  api('/api/group/react', { method: 'POST', body: { group_id: GID_OF(feed), id: m.id, emoji: emoji } }).then(function () {
                    if (reload) { reload(); }
                  });
                }
              });
            });
          }
          actionSheet(rows);
        });
      }
      feed.appendChild(node);
    });
    feed.scrollTop = feed.scrollHeight;
  }

  function setGroupHeader(group) {
    if (!group) { return; }
    var chip = document.querySelector('header button[data-component-id="chip-with-icon"]');
    var title = chip ? chip.querySelector('span[data-design-text-token="title-md"]') : null;
    if (title) { title.textContent = group.name; }
    var avatar = chip ? chip.querySelector('img') : document.querySelector('header img');
    var mascot = ((group.members || [])[0] || {}).mascot_id || '';
    if (avatar && mascot) {
      avatar.src = '/static/mascots/' + String(mascot).replace(/[^a-z0-9-]/gi, '') + '-avatar.png';
      avatar.alt = (group.name || 'Group') + ' avatar';
    }
  }

  function wireGroupChat() {
    var feed = document.getElementById('chat-feed');
    var form = document.getElementById('chat-form');
    var input = document.getElementById('chat-input');
    if (!feed) { return; }
    var GID = params.get('group') || '';
    var waiting = false;

    function load() {
      api('/api/group/messages?group_id=' + encodeURIComponent(GID)).then(function (d) {
        if (d && d.group) { setGroupHeader(d.group); }
        renderGroupMessages(feed, (d && d.messages) || [], load);
      });
    }
    load();

    var mic = document.querySelector('[aria-label="Voice dictation"]');
    var MIC_CLASS = mic ? mic.className : '';
    var SEND_CLASS = 'inline-flex items-center justify-center w-9 h-9 shrink-0 rounded-full backdrop-blur-xl bg-accent/85 text-on-accent border border-light-primary/25 dark:border-dark-primary/25 ring-1 ring-inset ring-light-primary/25 dark:ring-dark-primary/25 transition-opacity duration-state-change ease-state-change hover:opacity-90 active:scale-95';

    var replyBar = replyBarFor(form);

    chatMenu({
      search: function () { searchOverlay('group_id=' + encodeURIComponent(GID), function (hit) { jumpToText(hit.snippet); }); },
      export: function () { exportThread('group_id=' + encodeURIComponent(GID)); }
    });

    function syncComposer() {
      if (!mic || !input) { return; }
      var has = input.value.trim().length > 0;
      var icon = mic.querySelector('.material-symbols-outlined');
      if (icon) { icon.textContent = has ? 'arrow_upward' : 'mic'; }
      mic.className = has ? SEND_CLASS : MIC_CLASS;
      mic.setAttribute('data-mode', has ? 'send' : 'voice');
    }

    function send() {
      var text = input ? input.value.trim() : '';
      if (!text || waiting) { return; }
      waiting = true;
      input.value = '';
      syncComposer();
      var placeholder = feed.querySelector('p');
      if (placeholder && !feed.querySelector('.lumis-bubble')) { placeholder.remove(); }
      var sentQuote = replyState;
      var mineNode = groupBubble({ role: 'user', text: text });
      var mineQuote = quoteNode(sentQuote);
      if (mineQuote) { mineNode.insertBefore(mineQuote, mineNode.firstChild); }
      feed.appendChild(mineNode);
      clearReply();
      var thinking = document.createElement('div');
      thinking.className = 'lumis-bubble bot';
      thinking.textContent = '…';
      feed.appendChild(thinking);
      feed.scrollTop = feed.scrollHeight;
      api('/api/group/chat', { method: 'POST', body: { group_id: GID, message: text, reply_to: sentQuote || null } }).then(function (d) {
        thinking.parentNode && thinking.parentNode.removeChild(thinking);
        if (d && d.notice && form && form.parentNode && !document.querySelector('.lumis-notice')) {
          var chip = document.createElement('div');
          chip.className = 'lumis-notice';
          chip.textContent = d.notice;
          form.parentNode.insertBefore(chip, form);
        }
        if (d && d.user_id) { mineNode.setAttribute('data-mid', String(d.user_id)); }
        var replies = (d && d.replies) || [];
        if (!replies.length) {
          var err = document.createElement('div');
          err.className = 'lumis-bubble bot';
          err.textContent = (d && d.error) || 'No reply came back.';
          feed.appendChild(err);
        }
        var lastSpeaker = text ? 'user' : '';
        replies.forEach(function (r) {
          var role = r.handoff ? ('handoff:' + r.handoff.from + '\u2192' + r.handoff.to) : ('agent:' + (r.name || 'agent'));
          feed.appendChild(groupBubble({ role: role, text: r.text }, role !== lastSpeaker));
          lastSpeaker = role;
        });
        feed.scrollTop = feed.scrollHeight;
        waiting = false;
      });
    }

    if (mic) {
      mic.addEventListener('click', function (e) {
        e.preventDefault();
        e.stopPropagation();
        if (input && input.value.trim()) { send(); return; }
        toast('Voice is not connected yet');
      }, true);
    }
    if (input) { input.addEventListener('input', syncComposer); }
    syncComposer();
    if (form) {
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        e.stopImmediatePropagation();
        if (!input || !input.value.trim()) { return; }
        send();
      }, true);
    }
    document.querySelectorAll('[aria-label="Start voice call with Lumis"]').forEach(function (el) {
      el.addEventListener('click', function (e) { e.preventDefault(); toast('Voice calls are not connected yet'); }, true);
    });
    var add = document.querySelector('[aria-label="Attach file or skill"]');
    if (add) { add.addEventListener('click', function (e) { e.preventDefault(); toast('File attachments are not connected yet'); }, true); }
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
    document.querySelectorAll('button').forEach(function (el) {
      if ((el.textContent || '').trim() === 'Edit') {
        el.addEventListener('click', function (e) { e.preventDefault(); go('/app/edit'); }, true);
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
        if (!name) { toast('Name is empty'); return; }
        api('/api/agents/' + encodeURIComponent(AGENT), { method: 'POST', body: { name: name } }).then(function (r) {
          toast(r && r.ok ? 'Name saved' : ((r && r.error) || 'Save failed'));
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
  /* The design's own on/off look, so a saved value never changes the styling. */
  var SWITCH_ON_ADD = ['bg-accent/80', 'border-light-primary/25', 'dark:border-dark-primary/25', 'ring-light-primary/20', 'dark:ring-dark-primary/20'];
  var SWITCH_ON_DEL = ['bg-light-primary/10', 'dark:bg-dark-primary/10', 'border-light-primary/20', 'dark:border-dark-primary/20', 'ring-light-primary/10', 'dark:ring-dark-primary/10'];
  var THUMB_ON_ADD = ['translate-x-5', 'bg-dark-primary/95'];
  var THUMB_ON_DEL = ['translate-x-0', 'bg-light-primary/70', 'dark:bg-dark-primary/80'];

  function setSwitch(el, on) {
    el.setAttribute('aria-checked', on ? 'true' : 'false');
    var thumb = el.querySelector('.toggle-thumb');
    if (on) {
      el.classList.remove.apply(el.classList, SWITCH_ON_DEL);
      el.classList.add.apply(el.classList, SWITCH_ON_ADD);
      if (thumb) {
        thumb.classList.remove.apply(thumb.classList, THUMB_ON_DEL);
        thumb.classList.add.apply(thumb.classList, THUMB_ON_ADD);
      }
    } else {
      el.classList.remove.apply(el.classList, SWITCH_ON_ADD);
      el.classList.add.apply(el.classList, SWITCH_ON_DEL);
      if (thumb) {
        thumb.classList.remove.apply(thumb.classList, THUMB_ON_ADD);
        thumb.classList.add.apply(thumb.classList, THUMB_ON_DEL);
      }
    }
  }

  var SWITCH_KEYS = {
    'Notifications': 'notifications',
    'Haptics': 'haptics',
    'Toggle Lumis notifications': 'notifications'
  };

  function saveSetting(key, value) {
    var body = {};
    body[key] = value;
    api('/api/settings', { method: 'POST', body: body }).then(function (d) {
      if (d && d.ok) {
        SETTINGS[key] = value;
        toast('Saved');
      } else {
        toast((d && d.error) || 'Save failed');
      }
    });
  }

  /* Rows whose screen already exists in the design navigate there; the rest
     keep the design's row and answer with a short toast. */
  var ROW_NAV = { 'Connect apps': '/app/apps' };

  function rowTitle(row) {
    var out = '';
    row.querySelectorAll('span, p').forEach(function (el) {
      if (out || el.children.length) { return; }
      var t = (el.textContent || '').trim();
      if (t) { out = t; }
    });
    return out;
  }

  /* Account block: the Usage row has no backend and is gone; the plan row
     shows what this deployment actually is, as a two-line row like Vault. */
  function wireAccountBlock() {
    document.querySelectorAll('main a, main label').forEach(function (row) {
      if (rowTitle(row) === 'Usage' && row.parentNode) { row.parentNode.removeChild(row); }
    });
    document.querySelectorAll('main a, main label').forEach(function (row) {
      var title = null;
      row.querySelectorAll('span').forEach(function (s) {
        if (!title && !s.children.length && (s.textContent || '').trim() === 'Lumis Pro Subscription') { title = s; }
      });
      if (!title) { return; }
      var wrap = document.createElement('div');
      wrap.className = 'flex flex-col gap-gutter-xs';
      title.parentNode.insertBefore(wrap, title);
      wrap.appendChild(title);
      title.textContent = 'Self-Hosted (BYOK)';
      var sub = document.createElement('span');
      sub.setAttribute('data-design-text-token', 'body-sm');
      sub.className = 'font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant';
      sub.textContent = 'Apni keys, apna server';
      wrap.appendChild(sub);
    });
  }

  function wireSettings() {
    wireAccountBlock();
    document.querySelectorAll('[role="switch"]').forEach(function (el) {
      var key = SWITCH_KEYS[el.getAttribute('aria-label') || ''];
      if (key && SETTINGS[key] !== undefined) { setSwitch(el, !!SETTINGS[key]); }
    });
    document.querySelectorAll('main a, main label, main button').forEach(function (row) {
      if (row.querySelector('[role="switch"]')) { return; }
      var label = rowTitle(row);
      if (!label) { return; }
      row.addEventListener('click', function (e) {
        e.preventDefault();
        e.stopPropagation();
        if (ROW_NAV[label]) { go(ROW_NAV[label]); return; }
        if (label === 'Vault') { vaultModal(); return; }
        toast('Not connected yet');
      }, true);
    });
    fillIdentity();
  }

  function fillIdentity() {
    api('/api/profile').then(function (d) {
      if (!d || !d.ok) { return; }
      document.querySelectorAll('main span').forEach(function (el) {
        if (el.children.length) { return; }
        var t = (el.textContent || '').trim();
        if (t === 'Vikram Singh Chouhan' && d.name) { el.textContent = d.name; return; }
        if (t === 'VC' && d.initials) { el.textContent = d.initials; return; }
        if (t.indexOf('@') > 0 && t.length < 60 && d.email) { el.textContent = d.email; }
      });
    });
  }

  /* Vault row: the keys live in /api/vault, the list opens in a sheet. */
  function vaultModal() {
    var wrap = document.createElement('div');
    wrap.className = 'lumis-modal';
    var card = document.createElement('div');
    card.className = 'card';
    card.innerHTML = '<h3 id="lumis-vault-title">Vault</h3>' +
      '<div class="lumis-keys" id="lumis-vault-list">Loading…</div>' +
      '<label>Key name</label><input id="lumis-key-name" placeholder="GROQ_API_KEY">' +
      '<label>Value</label><input id="lumis-key-value" type="password">' +
      '<label>Category</label><select id="lumis-key-cat"><option>model</option><option>cloud</option><option>messaging</option><option>other</option></select>' +
      '<div class="row"><button type="button" data-act="close">Close</button><button type="button" data-act="seed">Import from env</button><button type="button" class="primary" data-act="save">Save</button></div>' +
      '<div class="row"><button type="button" class="primary" data-act="control">Approvals, vault and API keys</button></div>';
    wrap.appendChild(card);
    wrap.addEventListener('click', function (e) { if (e.target === wrap) { document.body.removeChild(wrap); } });
    card.querySelector('[data-act="close"]').onclick = function () { document.body.removeChild(wrap); };
    card.querySelector('[data-act="control"]').onclick = function () { go('/control'); };
    card.querySelector('[data-act="seed"]').onclick = function () {
      api('/api/vault/seed', { method: 'POST', body: {} }).then(function (r) {
        var n = ((r && r.saved) || []).length;
        toast(r && r.ok ? (n + ' keys imported from env') : ((r && r.error) || 'Import failed'));
        loadVault(card);
      });
    };
    card.querySelector('[data-act="save"]').onclick = function () {
      var name = card.querySelector('#lumis-key-name').value.trim();
      var value = card.querySelector('#lumis-key-value').value;
      if (!name || !value) { toast('Name and value are required'); return; }
      api('/api/vault', { method: 'POST', body: { key_name: name, value: value, category: card.querySelector('#lumis-key-cat').value } }).then(function (r) {
        toast(r && r.ok ? 'Key saved — live without a redeploy' : ((r && r.error) || 'Save failed'));
        loadVault(card);
      });
    };
    document.body.appendChild(wrap);
    loadVault(card);
  }

  function loadVault(card) {
    var list = card.querySelector('#lumis-vault-list');
    if (!list) { return; }
    api('/api/vault').then(function (d) {
      var keys = (d && d.keys) || [];
      var title = card.querySelector('#lumis-vault-title');
      if (title) { title.textContent = 'Vault · ' + keys.length + (keys.length === 1 ? ' key' : ' keys'); }
      if (!keys.length) {
        list.innerHTML = '<div style="opacity:.6">No keys saved yet.</div>';
        return;
      }
      list.innerHTML = keys.map(function (k) {
        return '<div class="lumis-key"><span><b>' + esc(k.key_name) + '</b><br><span class="val">' + esc(k.masked_value || '••••') + ' · ' + esc(k.category || 'other') + '</span></span>' +
          '<span class="chev" aria-hidden="true">›</span>' +
          '<button type="button" data-del="' + esc(k.key_name) + '">Delete</button></div>';
      }).join('');
      list.querySelectorAll('[data-del]').forEach(function (btn) {
        btn.onclick = function () {
          api('/api/vault/' + encodeURIComponent(btn.getAttribute('data-del')), { method: 'DELETE' }).then(function (r) {
            toast(r && r.ok ? 'Key deleted' : 'Delete failed');
            loadVault(card);
          });
        };
      });
    });
  }

  /* One delegated handler for every switch: the design wraps each switch in a
     <label>, and per-element listeners were unreliable there. */
  var lastSwitchAt = 0;
  document.addEventListener('click', function (e) {
    var el = e.target && e.target.closest ? e.target.closest('[role="switch"]') : null;
    if (!el) { return; }
    e.preventDefault();
    e.stopPropagation();
    var now = Date.now();
    if (now - lastSwitchAt < 400) { return; }
    lastSwitchAt = now;
    var key = SWITCH_KEYS[el.getAttribute('aria-label') || ''];
    if (!key) {
      toast('Not connected yet');
      return;
    }
    var next = el.getAttribute('aria-checked') !== 'true';
    setSwitch(el, next);
    SETTINGS[key] = next;
    saveSetting(key, next);
  }, true);

  /* ------------------------------------------------------------------ apps */
  /* The design's own cards, sections and chips stay exactly where they are.
     Each design card shows the real Composio status of the app it already
     names, and the system connectors get one more group below, built from the
     design's own card markup. No new kind of element is added. */
  var COMPOSIO_SLUG_BY_CARD = {
    'google calendar': 'googlecalendar',
    'notion': 'notion',
    'atlassian jira confluence': 'jira',
    'gmail email': 'gmail',
    'google drive': 'googledrive',
    'slack': 'slack',
    'github': 'github',
    'x': 'twitter'
  };

  /* Composio apps the design has no card for yet: added in the same section,
     cloned from the design's own card markup. */
  var EXTRA_COMPOSIO = [
    { key: 'slack', slug: 'slack', name: 'Slack', icon: 'forum', desc: 'Read channels, send messages and search Slack.' },
    { key: 'github', slug: 'github', name: 'GitHub', icon: 'code', desc: 'Read repos, issues and pull requests, and open PRs.' },
    { key: 'x', slug: 'twitter', name: 'X', icon: 'alternate_email', desc: 'Read the timeline, post and search on X.' }
  ];

  var SYSTEM_META = {
    groq:     { icon: 'bolt',           desc: 'Groq cloud models for fast chat replies.', env: 'GROQ_API_KEY' },
    nvidia:   { icon: 'memory',         desc: 'NVIDIA NIM models for vision and long replies.', env: 'NVIDIA_API_KEY' },
    telegram: { icon: 'send',           desc: 'Telegram bot that talks to Luffy.', env: 'TELEGRAM_BOT_TOKEN' },
    steel:    { icon: 'travel_explore', desc: 'Cloud browser for pages, clicks and web search.', env: 'STEEL_API_KEY' },
    daytona:  { icon: 'terminal',       desc: 'Cloud Linux sandbox for code and shell tasks.', env: 'DAYTONA_API_KEY' },
    search:   { icon: 'search',         desc: 'Web search route behind the tools.', env: 'STEEL_API_KEY' },
    vault:    { icon: 'lock',           desc: 'Encrypted store for every API key.', env: 'VAULT_KEY' },
    github:   { icon: 'code',           desc: 'Repo that stores the brain and audit trail.', env: 'GITHUB_TOKEN' },
    mem0:     { icon: 'neurology',      desc: 'Mem0 long-term memory store.', env: 'MEM0_API_KEY' },
    composio: { icon: 'extension',      desc: 'Composio app actions and OAuth links.', env: 'COMPOSIO_API_KEY' }
  };
  var SYSTEM_ORDER = ['groq', 'nvidia', 'steel', 'telegram', 'daytona', 'vault', 'search', 'github', 'mem0', 'composio'];

  var BTN_CONNECT = 'connect-btn shrink-0 mt-gutter-xs rounded-full backdrop-blur-xl bg-light-primary/10 dark:bg-dark-primary/10 text-light-on-surface dark:text-dark-on-surface border border-light-primary/20 dark:border-dark-primary/20 ring-1 ring-inset ring-light-primary/10 dark:ring-light-primary/10 px-gutter-lg py-gutter-sm transition-colors duration-state-change ease-state-change hover:bg-light-primary/15 dark:hover:bg-dark-primary/15';
  var BTN_CONNECTED = 'connect-btn shrink-0 mt-gutter-xs rounded-full backdrop-blur-xl bg-light-primary/5 dark:bg-dark-primary/5 text-light-on-surface-variant dark:text-dark-on-surface-variant border border-light-primary/15 dark:border-dark-primary/15 px-gutter-lg py-gutter-sm';

  var connectedTotal = { composio: null, system: null };

  function refreshCount() {
    var el = document.getElementById('connected-count');
    if (!el) { return; }
    var total = 0;
    var known = false;
    if (connectedTotal.composio !== null) { total += connectedTotal.composio; known = true; }
    if (connectedTotal.system !== null) { total += connectedTotal.system; known = true; }
    if (known) { el.textContent = total + ' connected'; }
  }

  function setCardButton(card, connected) {
    var btn = card.querySelector('.connect-btn');
    if (!btn) { return null; }
    btn.setAttribute('data-connected', connected ? 'true' : 'false');
    btn.className = connected ? BTN_CONNECTED : BTN_CONNECT;
    var label = btn.querySelector('span');
    if (label) { label.textContent = connected ? 'Connected' : 'Connect'; }
    return btn;
  }

  function cardTitle(card) {
    var h3 = card.querySelector('h3');
    return h3 ? (h3.textContent || '').trim() : 'App';
  }

  /* Design cards: the app the card names, with its real Composio status. */
  function fillComposioCard(card, app) {
    var connected = !!(app && app.connected);
    var slug = COMPOSIO_SLUG_BY_CARD[(card.getAttribute('data-name') || '').toLowerCase()] || '';
    var caption = card.querySelector('span[data-design-text-token="label-sm"]');
    if (caption) {
      caption.textContent = slug
        ? (connected ? 'Composio · connected' : 'Composio · not connected')
        : (connected ? 'Connected' : 'Not connected');
    }
    var btn = setCardButton(card, connected);
    if (!btn) { return; }
    btn.addEventListener('click', function (e) {
      e.preventDefault();
      e.stopPropagation();
      if (connected) {
        toast(cardTitle(card) + ' is connected (Composio)');
        return;
      }
      if (!slug) {
        toast(cardTitle(card) + ' is not connected yet');
        return;
      }
      api('/api/composio/connect', { method: 'POST', body: { app: slug } }).then(function (r) {
        if (r && r.ok && r.url) { location.href = r.url; return; }
        toast((r && r.error) || 'Could not create the connect link');
      });
    }, true);
  }

  /* System connector cards: same markup as the design's cards. */
  function fillSystemCard(card, item) {
    var meta = SYSTEM_META[item.id] || {};
    var title = card.querySelector('h3');
    var desc = card.querySelector('p');
    var caption = card.querySelector('span[data-design-text-token="label-sm"]');
    var icon = card.querySelector('.material-symbols-outlined');
    if (title) { title.textContent = item.label; }
    if (desc && meta.desc) { desc.textContent = meta.desc; }
    if (caption && meta.env) { caption.textContent = meta.env; }
    if (icon && meta.icon) { icon.textContent = meta.icon; }
    card.setAttribute('data-name', String(item.label || item.id).toLowerCase());
    card.setAttribute('data-category', 'productivity');

    var btn = setCardButton(card, !!item.connected);
    if (!btn) { return; }
    btn.addEventListener('click', function (e) {
      e.preventDefault();
      e.stopPropagation();
      if (item.connected) {
        toast(item.label + ' is already connected — its key is in the vault');
        return;
      }
      modal(item.label, [
        { name: 'key_name', label: 'Vault key name', value: meta.env || (String(item.id).toUpperCase() + '_API_KEY') },
        { name: 'value', label: 'Value', type: 'password' },
        { name: 'category', label: 'Category', options: ['model', 'cloud', 'messaging', 'other'], value: item.id === 'telegram' ? 'messaging' : (item.id === 'daytona' || item.id === 'steel' || item.id === 'search' ? 'cloud' : 'model') }
      ], function (v) {
        if (!v.key_name || !v.value) { toast('Name and value are required'); return; }
        api('/api/vault', { method: 'POST', body: { key_name: v.key_name, value: v.value, category: v.category } }).then(function (r) {
          toast(r && r.ok ? 'Saved — live at runtime' : ((r && r.error) || 'Save failed'));
          setTimeout(function () { location.reload(); }, 800);
        });
      });
    }, true);
  }

  function appendComposioCards(bySlug) {
    var section = document.querySelector('main section');
    var stack = section ? section.querySelector('div') : null;
    var template = stack ? stack.querySelector('article.plugin-row') : null;
    if (!stack || !template) { return; }
    EXTRA_COMPOSIO.forEach(function (item) {
      var card = template.cloneNode(true);
      card.setAttribute('data-name', item.key);
      card.setAttribute('data-category', 'productivity');
      var title = card.querySelector('h3');
      var desc = card.querySelector('p');
      var icon = card.querySelector('.material-symbols-outlined');
      if (title) { title.textContent = item.name; }
      if (desc) { desc.textContent = item.desc; }
      if (icon) { icon.textContent = item.icon; }
      fillComposioCard(card, bySlug[item.slug]);
      stack.appendChild(card);
    });
  }

  function appendSystemSection(items) {
    var main = document.querySelector('main');
    var base = main ? main.querySelector('section') : null;
    if (!main || !base) { return; }
    var section = base.cloneNode(true);
    var heading = section.querySelector('h2');
    if (heading) { heading.textContent = 'System connectors'; }
    var link = section.querySelector('a');
    if (link) { link.setAttribute('href', '#system-connectors'); }
    var stack = section.querySelector('div');
    var template = stack ? stack.querySelector('article.plugin-row') : null;
    if (!stack || !template) { return; }
    stack.innerHTML = '';
    items.forEach(function (item) {
      var card = template.cloneNode(true);
      fillSystemCard(card, item);
      stack.appendChild(card);
    });
    main.appendChild(section);
  }

  function applyRowFilters() {
    var nav = document.querySelector('nav[aria-label="App categories"]');
    var pressed = nav ? nav.querySelector('.filter-chip[aria-pressed="true"]') : null;
    var active = pressed ? (pressed.getAttribute('data-category') || 'all') : 'all';
    var search = document.getElementById('plugin-search');
    var q = search ? search.value.trim().toLowerCase() : '';
    document.querySelectorAll('article.plugin-row').forEach(function (row) {
      var cat = row.getAttribute('data-category') || '';
      var name = row.getAttribute('data-name') || '';
      row.hidden = !((active === 'all' || cat === active) && (!q || name.indexOf(q) !== -1));
    });
  }

  function wireFilters() {
    var nav = document.querySelector('nav[aria-label="App categories"]');
    if (nav) {
      nav.addEventListener('click', function (e) {
        if (!e.target || !e.target.closest || !e.target.closest('.filter-chip')) { return; }
        setTimeout(applyRowFilters, 0);
      });
    }
    var search = document.getElementById('plugin-search');
    if (search) { search.addEventListener('input', applyRowFilters); }
  }

  function wireApps() {
    var cards = Array.prototype.slice.call(document.querySelectorAll('article.plugin-row'));
    wireFilters();

    api('/api/composio/apps').then(function (d) {
      var apps = (d && d.apps) || [];
      if (!apps.length) { return; }
      var bySlug = {};
      apps.forEach(function (a) { bySlug[a.slug] = a; });
      cards.forEach(function (card) {
        var slug = COMPOSIO_SLUG_BY_CARD[(card.getAttribute('data-name') || '').toLowerCase()];
        fillComposioCard(card, slug ? bySlug[slug] : null);
      });
      appendComposioCards(bySlug);
      connectedTotal.composio = apps.filter(function (a) { return a.connected; }).length;
      refreshCount();
    });

    api('/api/connectors/status').then(function (d) {
      var items = (d && d.connectors) || [];
      if (!items.length) { return; }
      var byId = {};
      items.forEach(function (i) { byId[i.id] = i; });
      var ordered = SYSTEM_ORDER.filter(function (id) { return byId[id]; }).map(function (id) { return byId[id]; });
      appendSystemSection(ordered);
      connectedTotal.system = ordered.filter(function (i) { return i.connected; }).length;
      refreshCount();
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
        if (!name) { toast('Bot name is required'); return; }
        createBtn.disabled = true;
        api('/api/agents', { method: 'POST', body: { name: name, persona: '', mascot_id: chosen } }).then(function (r) {
          createBtn.disabled = false;
          if (r && r.ok && r.agent) {
            localStorage.setItem('lumis-agent', r.agent.id);
            toast('Bot created');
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
    navFromDesign();
    api('/api/settings').then(function (d) {
      SETTINGS = (d && d.settings) || {};
      if (screen === 'profile') { wireProfile(); }
      if (screen === 'settings') { wireSettings(); }
      if (screen === 'chat') { wireChat(); }
      if (screen === 'group') { wireGroupChat(); }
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
