/* Rakazo phase 2 - the bot fleet sheet.
 *
 * One bottom sheet for everything a single bot needs: its model, its thinking
 * level, its fallback models, its tool groups, its instruction versions with
 * undo, and its Open Work scratchpad. Plus templates for a one-tap new bot and
 * a live list of background subagent runs.
 *
 * The design screens stay untouched: this file builds its own DOM, mounts one
 * round button, and styles everything from the app's own tokens.
 */
(function () {
  'use strict';

  var params = new URLSearchParams(location.search);
  var KEY = params.get('key') || '';
  var Q = KEY ? '?key=' + encodeURIComponent(KEY) : '';
  var ACCENT = '#F59E0B';

  var state = {
    bots: [],
    templates: [],
    groups: [],
    models: [],
    levels: ['off', 'low', 'medium', 'high'],
    selected: (params.get('agent') || localStorage.getItem('lumis-agent') || 'luffy'),
    tab: 'model',
    mode: 'bot',
    runs: [],
    open: false,
    poll: null
  };

  /* ------------------------------------------------------------- helpers */
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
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
    var sep = path.indexOf('?') === -1 ? Q : (KEY ? '&key=' + encodeURIComponent(KEY) : '');
    return fetch(path + sep, init)
      .then(function (r) { return r.json().catch(function () { return {}; }); })
      .catch(function (e) { return { ok: false, error: 'Network: ' + e.message }; });
  }

  function toast(text) {
    var el = document.createElement('div');
    el.className = 'p2-toast';
    el.textContent = text;
    document.body.appendChild(el);
    setTimeout(function () { el.classList.add('out'); }, 2200);
    setTimeout(function () { el.parentNode && el.parentNode.removeChild(el); }, 2600);
  }

  function currentBot() {
    for (var i = 0; i < state.bots.length; i++) {
      if (state.bots[i].id === state.selected) { return state.bots[i]; }
    }
    return state.bots[0] || null;
  }

  /* --------------------------------------------------------------- styles */
  function injectStyles() {
    if (document.getElementById('p2-styles')) { return; }
    var css = [
      '.p2-fab{position:fixed;right:14px;bottom:calc(env(safe-area-inset-bottom) + 84px);z-index:9000;',
      '  display:flex;align-items:center;gap:6px;height:38px;padding:0 14px;border-radius:999px;',
      '  background:rgba(24,24,27,.92);color:#F4F4F6;border:1px solid rgba(245,158,11,.45);',
      '  font:600 13px/1 -apple-system,BlinkMacSystemFont,"Inter",system-ui,sans-serif;',
      '  box-shadow:0 10px 28px rgba(0,0,0,.45);backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px)}',
      '.p2-fab:active{transform:scale(.96)}',
      '.p2-fab .dot{width:7px;height:7px;border-radius:50%;background:' + ACCENT + '}',
      '.p2-scrim{position:fixed;inset:0;z-index:9400;background:rgba(0,0,0,.55);opacity:0;transition:opacity .18s ease}',
      '.p2-scrim.in{opacity:1}',
      '.p2-sheet{position:fixed;left:0;right:0;bottom:0;z-index:9500;max-height:92vh;display:flex;flex-direction:column;',
      '  background:var(--card,#18181B);color:var(--text,#F4F4F6);',
      '  border-radius:var(--radius-sheet,28px) var(--radius-sheet,28px) 0 0;',
      '  border-top:1px solid var(--line2,rgba(245,245,245,.14));',
      '  box-shadow:0 -18px 60px rgba(0,0,0,.55);transform:translateY(102%);transition:transform .22s ease;',
      '  font:400 14px/1.4 -apple-system,BlinkMacSystemFont,"Inter",system-ui,sans-serif}',
      '.p2-sheet.in{transform:translateY(0)}',
      '.p2-grab{width:38px;height:4px;border-radius:99px;background:rgba(245,245,245,.22);margin:8px auto 0}',
      '.p2-head{display:flex;align-items:center;gap:10px;padding:10px 16px 8px}',
      '.p2-head h2{margin:0;font-size:17px;font-weight:600;letter-spacing:-.01em;flex:1}',
      '.p2-x{width:30px;height:30px;border-radius:50%;display:grid;place-items:center;background:var(--card2,#232323);',
      '  border:1px solid var(--line,rgba(245,245,245,.10));font-size:15px;line-height:1}',
      '.p2-chips{display:flex;gap:8px;overflow-x:auto;padding:2px 16px 10px;scrollbar-width:none}',
      '.p2-chips::-webkit-scrollbar{display:none}',
      '.p2-chip{flex:0 0 auto;display:flex;align-items:center;gap:6px;padding:7px 12px;border-radius:999px;',
      '  background:var(--card2,#232323);border:1px solid var(--line,rgba(245,245,245,.10));font-size:13px;color:var(--muted,rgba(245,245,245,.66));white-space:nowrap}',
      '.p2-chip.on{background:rgba(245,158,11,.14);border-color:rgba(245,158,11,.55);color:var(--text,#F4F4F6);font-weight:600}',
      '.p2-chip .cdot{width:8px;height:8px;border-radius:50%}',
      '.p2-chip.add{border-style:dashed}',
      '.p2-tabs{display:flex;gap:4px;padding:0 16px 10px}',
      '.p2-tab{flex:1;text-align:center;padding:8px 4px;border-radius:10px;font-size:12px;color:var(--muted,rgba(245,245,245,.66));',
      '  background:transparent;border:1px solid transparent}',
      '.p2-tab.on{background:var(--card2,#232323);border-color:var(--line2,rgba(245,245,245,.14));color:var(--text,#F4F4F6);font-weight:600}',
      '.p2-body{overflow-y:auto;padding:0 16px 20px;-webkit-overflow-scrolling:touch}',
      '.p2-label{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted2,rgba(245,245,245,.54));margin:14px 0 6px}',
      '.p2-hint{font-size:12px;color:var(--muted2,rgba(245,245,245,.54));margin:4px 0 0}',
      '.p2-select,.p2-input,.p2-text{width:100%;background:var(--card2,#232323);color:var(--text,#F4F4F6);',
      '  border:1px solid var(--line2,rgba(245,245,245,.14));border-radius:12px;padding:11px 12px;font:inherit;font-size:14px}',
      '.p2-text{min-height:110px;resize:vertical;line-height:1.45}',
      '.p2-seg{display:flex;gap:6px;background:var(--card2,#232323);border:1px solid var(--line,rgba(245,245,245,.10));border-radius:12px;padding:4px}',
      '.p2-seg button{flex:1;padding:9px 4px;border-radius:9px;font-size:13px;color:var(--muted,rgba(245,245,245,.66))}',
      '.p2-seg button.on{background:rgba(245,158,11,.18);color:var(--text,#F4F4F6);font-weight:600;box-shadow:inset 0 0 0 1px rgba(245,158,11,.45)}',
      '.p2-row{display:flex;align-items:center;gap:10px;padding:12px 0;border-bottom:1px solid var(--line,rgba(245,245,245,.10))}',
      '.p2-row:last-child{border-bottom:0}',
      '.p2-row .grow{flex:1;min-width:0}',
      '.p2-row .title{font-size:14px;font-weight:600}',
      '.p2-row .sub{font-size:12px;color:var(--muted2,rgba(245,245,245,.54));margin-top:2px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
      '.p2-sw{width:44px;height:26px;border-radius:999px;background:rgba(245,245,245,.16);position:relative;flex:0 0 auto;transition:background .15s ease}',
      '.p2-sw:after{content:"";position:absolute;top:3px;left:3px;width:20px;height:20px;border-radius:50%;background:#fff;transition:left .15s ease}',
      '.p2-sw.on{background:' + ACCENT + '}',
      '.p2-sw.on:after{left:21px}',
      '.p2-btn{display:flex;align-items:center;justify-content:center;gap:8px;width:100%;padding:12px;border-radius:12px;',
      '  background:' + ACCENT + ';color:#1B1206;font-weight:700;font-size:14px;margin-top:14px}',
      '.p2-btn:active{transform:scale(.99)}',
      '.p2-btn.ghost{background:var(--card2,#232323);color:var(--text,#F4F4F6);border:1px solid var(--line2,rgba(245,245,245,.14));font-weight:600}',
      '.p2-btn.sm{width:auto;padding:7px 12px;margin:0;font-size:12px;border-radius:9px}',
      '.p2-fb{display:flex;flex-wrap:wrap;gap:6px}',
      '.p2-fb button{padding:6px 10px;border-radius:999px;font-size:12px;background:var(--card2,#232323);',
      '  border:1px solid var(--line,rgba(245,245,245,.10));color:var(--muted,rgba(245,245,245,.66))}',
      '.p2-fb button.on{background:rgba(245,158,11,.16);border-color:rgba(245,158,11,.5);color:var(--text,#F4F4F6);font-weight:600}',
      '.p2-ver{display:flex;align-items:flex-start;gap:10px;padding:10px 0;border-bottom:1px solid var(--line,rgba(245,245,245,.10))}',
      '.p2-ver .badge{flex:0 0 auto;min-width:34px;text-align:center;font-size:11px;font-weight:700;padding:3px 6px;border-radius:7px;',
      '  background:var(--card2,#232323);border:1px solid var(--line2,rgba(245,245,245,.14));color:var(--muted,rgba(245,245,245,.66))}',
      '.p2-ver .badge.cur{background:rgba(245,158,11,.18);border-color:rgba(245,158,11,.5);color:#F4F4F6}',
      '.p2-ver .txt{flex:1;min-width:0;font-size:12px;color:var(--muted,rgba(245,245,245,.66));',
      '  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}',
      '.p2-ver .when{font-size:11px;color:var(--muted2,rgba(245,245,245,.54));margin-top:2px}',
      '.p2-tpl{display:flex;align-items:center;gap:12px;padding:12px;border-radius:14px;background:var(--card2,#232323);',
      '  border:1px solid var(--line,rgba(245,245,245,.10));margin-bottom:8px}',
      '.p2-tpl .em{width:34px;height:34px;border-radius:10px;display:grid;place-items:center;background:rgba(245,158,11,.14);font-size:16px}',
      '.p2-pill{display:inline-block;font-size:11px;padding:2px 8px;border-radius:999px;background:var(--card2,#232323);',
      '  border:1px solid var(--line2,rgba(245,245,245,.14));color:var(--muted,rgba(245,245,245,.66))}',
      '.p2-pill.run{background:rgba(245,158,11,.16);border-color:rgba(245,158,11,.45);color:#F4F4F6}',
      '.p2-pill.done{background:rgba(34,197,94,.16);border-color:rgba(34,197,94,.45);color:#EAF7EE}',
      '.p2-pill.fail{background:rgba(239,68,68,.16);border-color:rgba(239,68,68,.45);color:#FDECEC}',
      '.p2-toast{position:fixed;left:50%;transform:translateX(-50%);bottom:calc(env(safe-area-inset-bottom) + 150px);z-index:9700;',
      '  background:rgba(24,24,27,.96);color:#F4F4F6;padding:10px 16px;border-radius:999px;font:500 13px/1.3 system-ui,sans-serif;',
      '  box-shadow:0 10px 30px rgba(0,0,0,.45);max-width:86vw;text-align:center;transition:opacity .3s ease}',
      '.p2-toast.out{opacity:0}',
      '.p2-empty{padding:18px 0;text-align:center;color:var(--muted2,rgba(245,245,245,.54));font-size:13px}'
    ].join('\n');
    var tag = document.createElement('style');
    tag.id = 'p2-styles';
    tag.textContent = css;
    document.head.appendChild(tag);
  }

  /* ----------------------------------------------------------------- shell */
  function mount() {
    if (document.getElementById('p2-fab')) { return; }
    injectStyles();
    var fab = document.createElement('button');
    fab.id = 'p2-fab';
    fab.className = 'p2-fab';
    fab.setAttribute('aria-label', 'Open bot settings');
    fab.innerHTML = '<span class="dot"></span>Bots';
    fab.addEventListener('click', function () { open(); });
    document.body.appendChild(fab);
  }

  function ensureSheet() {
    if (document.getElementById('p2-sheet')) { return; }
    var scrim = document.createElement('div');
    scrim.className = 'p2-scrim';
    scrim.id = 'p2-scrim';
    scrim.addEventListener('click', close);
    var sheet = document.createElement('div');
    sheet.className = 'p2-sheet';
    sheet.id = 'p2-sheet';
    sheet.setAttribute('role', 'dialog');
    sheet.setAttribute('aria-label', 'Bot fleet');
    sheet.innerHTML = [
      '<div class="p2-grab"></div>',
      '<div class="p2-head"><h2 id="p2-title">Bots</h2>',
      '<button class="p2-x" id="p2-close" aria-label="Close">&#10005;</button></div>',
      '<div class="p2-chips" id="p2-chips"></div>',
      '<div class="p2-tabs" id="p2-tabs"></div>',
      '<div class="p2-body" id="p2-body"></div>'
    ].join('');
    document.body.appendChild(scrim);
    document.body.appendChild(sheet);
    sheet.querySelector('#p2-close').addEventListener('click', close);
  }

  function open() {
    ensureSheet();
    state.open = true;
    document.getElementById('p2-scrim').classList.add('in');
    var sheet = document.getElementById('p2-sheet');
    sheet.classList.add('in');
    state.mode = 'bot';
    load();
    state.poll = setInterval(function () {
      if (!state.open) { return; }
      if (state.tab === 'work') { loadRuns(); }
    }, 8000);
  }

  function close() {
    state.open = false;
    var scrim = document.getElementById('p2-scrim');
    var sheet = document.getElementById('p2-sheet');
    if (scrim) { scrim.classList.remove('in'); }
    if (sheet) { sheet.classList.remove('in'); }
    if (state.poll) { clearInterval(state.poll); state.poll = null; }
  }

  function load() {
    return api('/api/v2/bots').then(function (d) {
      if (!d || !d.ok) {
        renderError((d && d.error) || 'Could not load the fleet.');
        return;
      }
      state.bots = d.bots || [];
      state.templates = d.templates || [];
      state.groups = d.tool_groups || [];
      state.models = d.models || [];
      if (d.thinking_levels && d.thinking_levels.length) { state.levels = d.thinking_levels; }
      if (!currentBot() && state.bots.length) { state.selected = state.bots[0].id; }
      render();
    });
  }

  function loadRuns() {
    return api('/api/v2/runs').then(function (d) {
      state.runs = (d && d.runs) || [];
      if (!state.open || state.tab !== 'work') { return; }
      var wrap = document.getElementById('p2-runs');
      var bot = currentBot();
      if (wrap && bot) { renderRunsInto(wrap, bot); }
    });
  }

  /* Runs are painted on their own so a refresh never rebuilds the textarea
     the user may be typing in. */
  function renderRunsInto(wrap, bot) {
    wrap.innerHTML = '';
    var mine = (state.runs || []).filter(function (r) { return r.bot === bot.id; });
    if (!mine.length) {
      wrap.appendChild(hint('No background runs yet. Ask ' + bot.name + ' to run something in the background.'));
      return;
    }
    mine.slice().reverse().forEach(function (run) {
      var row = document.createElement('div');
      row.className = 'p2-row';
      var grow = document.createElement('div');
      grow.className = 'grow';
      var title = document.createElement('div');
      title.className = 'title';
      title.textContent = run.name || run.goal || run.id;
      var sub = document.createElement('div');
      sub.className = 'sub';
      sub.textContent = (run.result || run.error || run.goal || '').slice(0, 140);
      grow.appendChild(title);
      grow.appendChild(sub);
      var pill = document.createElement('span');
      var status = String(run.status || '');
      pill.className = 'p2-pill ' + (status === 'done' ? 'done' : (status === 'failed' ? 'fail' : 'run'));
      pill.textContent = status;
      row.appendChild(grow);
      row.appendChild(pill);
      wrap.appendChild(row);
    });
  }

  function renderError(message) {
    var body = document.getElementById('p2-body');
    if (body) { body.innerHTML = '<div class="p2-empty">' + esc(message) + '</div>'; }
  }

  function render() {
    renderChips();
    renderTabs();
    renderBody();
  }

  function renderChips() {
    var wrap = document.getElementById('p2-chips');
    if (!wrap) { return; }
    wrap.innerHTML = '';
    state.bots.forEach(function (bot) {
      var chip = document.createElement('button');
      chip.className = 'p2-chip' + (state.mode === 'bot' && bot.id === state.selected ? ' on' : '');
      chip.innerHTML = '<span class="cdot" style="background:' + esc(bot.color || ACCENT) + '"></span>' + esc(bot.name);
      chip.addEventListener('click', function () {
        state.mode = 'bot';
        state.selected = bot.id;
        state.tab = 'model';
        render();
      });
      wrap.appendChild(chip);
    });
    var add = document.createElement('button');
    add.className = 'p2-chip add';
    add.innerHTML = '+ New bot';
    add.addEventListener('click', function () {
      state.mode = 'templates';
      render();
    });
    wrap.appendChild(add);
  }

  var TABS = [['model', 'Model'], ['tools', 'Tools'], ['instr', 'Instructions'], ['work', 'Open Work']];

  function renderTabs() {
    var wrap = document.getElementById('p2-tabs');
    if (!wrap) { return; }
    if (state.mode === 'templates') { wrap.innerHTML = ''; return; }
    wrap.innerHTML = '';
    TABS.forEach(function (pair) {
      var btn = document.createElement('button');
      btn.className = 'p2-tab' + (state.tab === pair[0] ? ' on' : '');
      btn.textContent = pair[1];
      btn.addEventListener('click', function () {
        state.tab = pair[0];
        render();
        if (pair[0] === 'work') { loadRuns(); }
      });
      wrap.appendChild(btn);
    });
  }

  function renderBody() {
    var body = document.getElementById('p2-body');
    if (!body) { return; }
    if (state.mode === 'templates') { renderTemplates(body); return; }
    var bot = currentBot();
    if (!bot) { body.innerHTML = '<div class="p2-empty">No bots yet.</div>'; return; }
    if (state.tab === 'model') { renderModel(body, bot); }
    else if (state.tab === 'tools') { renderTools(body, bot); }
    else if (state.tab === 'instr') { renderInstructions(body, bot); }
    else { renderWork(body, bot); }
  }

  /* ------------------------------------------------------------ model tab */
  function renderModel(body, bot) {
    var s = bot.settings || {};
    body.innerHTML = '';

    var l1 = document.createElement('div');
    l1.className = 'p2-label';
    l1.textContent = 'Model for ' + bot.name;
    body.appendChild(l1);

    var select = document.createElement('select');
    select.className = 'p2-select';
    select.id = 'p2-model';
    var opt0 = document.createElement('option');
    opt0.value = '';
    opt0.textContent = 'Default (the app routing chain)';
    select.appendChild(opt0);
    state.models.forEach(function (m) {
      var opt = document.createElement('option');
      opt.value = m.id;
      opt.textContent = m.label;
      select.appendChild(opt);
    });
    if (s.model && !state.models.some(function (m) { return m.id === s.model; })) {
      var extra = document.createElement('option');
      extra.value = s.model;
      extra.textContent = s.model + ' (saved)';
      select.appendChild(extra);
    }
    select.value = s.model || '';
    body.appendChild(select);

    var custom = document.createElement('input');
    custom.className = 'p2-input';
    custom.id = 'p2-model-custom';
    custom.style.marginTop = '8px';
    custom.placeholder = 'Or type a model id, e.g. groq:openai/gpt-oss-120b';
    if (s.model && !state.models.some(function (m) { return m.id === s.model; })) {
      custom.value = s.model;
    }
    body.appendChild(custom);
    if (!state.models.length) {
      body.appendChild(hint('No model list came back from the app. Type a Groq model id to pin this bot to one model.'));
    } else {
      body.appendChild(hint('Default follows the app routing chain. A Groq model pins this bot to that model in chat too.'));
    }

    body.appendChild(label('Thinking level'));
    var seg = document.createElement('div');
    seg.className = 'p2-seg';
    seg.id = 'p2-thinking';
    state.levels.forEach(function (level) {
      var btn = document.createElement('button');
      btn.textContent = level.charAt(0).toUpperCase() + level.slice(1);
      btn.dataset.level = level;
      if ((s.thinking || 'medium') === level) { btn.className = 'on'; }
      btn.addEventListener('click', function () {
        seg.querySelectorAll('button').forEach(function (b) { b.classList.remove('on'); });
        btn.classList.add('on');
      });
      seg.appendChild(btn);
    });
    body.appendChild(seg);
    body.appendChild(hint('Off answers in one pass. High plans, checks each step and verifies before claiming done.'));

    body.appendChild(label('Fallback models'));
    var fbWrap = document.createElement('div');
    fbWrap.className = 'p2-fb';
    fbWrap.id = 'p2-fallbacks';
    var chosen = (s.fallback_models || []).slice();
    var candidates = state.models.map(function (m) { return m.id; }).filter(function (id) { return id !== (s.model || ''); });
    if (!candidates.length) { candidates = chosen.slice(); }
    candidates.forEach(function (id) {
      var b = document.createElement('button');
      b.textContent = id;
      b.dataset.model = id;
      if (chosen.indexOf(id) !== -1) { b.className = 'on'; }
      b.addEventListener('click', function () {
        var at = chosen.indexOf(id);
        if (at === -1) {
          if (chosen.length >= 4) { toast('Four fallbacks is the limit.'); return; }
          chosen.push(id);
          b.classList.add('on');
        } else {
          chosen.splice(at, 1);
          b.classList.remove('on');
        }
      });
      fbWrap.appendChild(b);
    });
    body.appendChild(fbWrap);
    body.appendChild(hint('Tried in order when the primary model fails or is rate-limited.'));

    var save = document.createElement('button');
    save.className = 'p2-btn';
    save.textContent = 'Save model settings';
    save.addEventListener('click', function () {
      var thinking = 'medium';
      seg.querySelectorAll('button').forEach(function (b) {
        if (b.classList.contains('on')) { thinking = b.dataset.level; }
      });
      save.disabled = true;
      api('/api/v2/bots/' + encodeURIComponent(bot.id) + '/settings', {
        method: 'POST',
        body: { model: (custom.value.trim() || select.value), thinking: thinking, fallback_models: chosen }
      }).then(function (d) {
        save.disabled = false;
        if (!d || !d.ok) { toast((d && d.error) || 'Save failed'); return; }
        state.bots = d.bots || state.bots;
        toast(bot.name + ' saved');
        render();
      });
    });
    body.appendChild(save);
  }

  /* ------------------------------------------------------------ tools tab */
  function renderTools(body, bot) {
    var s = bot.settings || {};
    var on = s.tool_groups || {};
    body.innerHTML = '';
    body.appendChild(label('Tool groups for ' + bot.name));
    var pending = {};
    state.groups.forEach(function (group) {
      var row = document.createElement('div');
      row.className = 'p2-row';
      var grow = document.createElement('div');
      grow.className = 'grow';
      var title = document.createElement('div');
      title.className = 'title';
      title.textContent = group.label;
      var sub = document.createElement('div');
      sub.className = 'sub';
      sub.textContent = (group.tools || []).join(', ');
      grow.appendChild(title);
      grow.appendChild(sub);
      var sw = document.createElement('div');
      sw.className = 'p2-sw' + (on[group.id] !== false ? ' on' : '');
      sw.setAttribute('role', 'switch');
      sw.setAttribute('aria-checked', on[group.id] !== false ? 'true' : 'false');
      sw.addEventListener('click', function () {
        var next = !sw.classList.contains('on');
        sw.classList.toggle('on', next);
        sw.setAttribute('aria-checked', next ? 'true' : 'false');
        pending[group.id] = next;
      });
      row.appendChild(grow);
      row.appendChild(sw);
      body.appendChild(row);
    });
    body.appendChild(hint('A switched-off group is removed from this bot\'s tool list, so the model never sees it.'));

    var save = document.createElement('button');
    save.className = 'p2-btn';
    save.textContent = 'Save tools';
    save.addEventListener('click', function () {
      if (!Object.keys(pending).length) { toast('Nothing changed'); return; }
      save.disabled = true;
      api('/api/v2/bots/' + encodeURIComponent(bot.id) + '/settings', {
        method: 'POST',
        body: { tool_groups: pending }
      }).then(function (d) {
        save.disabled = false;
        if (!d || !d.ok) { toast((d && d.error) || 'Save failed'); return; }
        state.bots = d.bots || state.bots;
        toast('Tools saved');
        render();
      });
    });
    body.appendChild(save);
  }

  /* ----------------------------------------------------- instructions tab */
  function renderInstructions(body, bot) {
    body.innerHTML = '';
    body.appendChild(label('Instructions'));
    var area = document.createElement('textarea');
    area.className = 'p2-text';
    area.id = 'p2-persona';
    area.placeholder = 'What this bot is for, how it talks, what it must never do.';
    area.value = bot.persona || '';
    body.appendChild(area);

    var note = document.createElement('input');
    note.className = 'p2-input';
    note.id = 'p2-note';
    note.style.marginTop = '8px';
    note.placeholder = 'What changed (kept with this version)';
    body.appendChild(note);

    var save = document.createElement('button');
    save.className = 'p2-btn';
    save.textContent = 'Save as new version';
    save.addEventListener('click', function () {
      var text = area.value.trim();
      if (!text) { toast('Instructions cannot be empty'); return; }
      save.disabled = true;
      api('/api/v2/bots/' + encodeURIComponent(bot.id) + '/instructions', {
        method: 'POST',
        body: { persona: text, note: note.value || 'Edited from the bot sheet' }
      }).then(function (d) {
        save.disabled = false;
        if (!d || !d.ok) { toast((d && d.error) || 'Save failed'); return; }
        state.bots = d.bots || state.bots;
        toast('New version saved');
        render();
      });
    });
    body.appendChild(save);

    body.appendChild(label('Version history'));
    api('/api/v2/bots/' + encodeURIComponent(bot.id)).then(function (d) {
      var rows = (d && d.history) || [];
      var wrap = document.createElement('div');
      wrap.id = 'p2-versions';
      if (!rows.length) {
        wrap.appendChild(hint('No versions recorded yet.'));
      }
      rows.slice().reverse().forEach(function (row, index) {
        var item = document.createElement('div');
        item.className = 'p2-ver';
        var badge = document.createElement('span');
        badge.className = 'badge' + (index === 0 ? ' cur' : '');
        badge.textContent = 'v' + row.v;
        var txt = document.createElement('div');
        txt.className = 'txt';
        txt.textContent = row.note || (row.persona ? row.persona.slice(0, 120) : 'Empty');
        var when = document.createElement('div');
        when.className = 'when';
        when.textContent = (row.ts || '') + (row.by ? ' \u00b7 ' + row.by : '');
        txt.appendChild(when);
        item.appendChild(badge);
        item.appendChild(txt);
        if (index !== 0) {
          var undo = document.createElement('button');
          undo.className = 'p2-btn ghost sm';
          undo.textContent = 'Undo to this';
          undo.addEventListener('click', function () {
            undo.disabled = true;
            api('/api/v2/bots/' + encodeURIComponent(bot.id) + '/instructions/undo', {
              method: 'POST',
              body: { to_version: row.v }
            }).then(function (res) {
              undo.disabled = false;
              if (!res || !res.ok) { toast((res && res.error) || 'Undo failed'); return; }
              state.bots = res.bots || state.bots;
              toast('Restored v' + row.v);
              render();
            });
          });
          item.appendChild(undo);
        }
        wrap.appendChild(item);
      });
      body.appendChild(wrap);
    });
  }

  /* --------------------------------------------------------- open work tab */
  function renderWork(body, bot) {
    body.innerHTML = '';
    body.appendChild(label('Open Work'));
    body.appendChild(hint('This scratchpad is fed back into ' + bot.name + '\'s prompt every turn.'));
    var area = document.createElement('textarea');
    area.className = 'p2-text';
    area.id = 'p2-scratch';
    area.style.marginTop = '8px';
    area.placeholder = 'Current state of the work: what is done, what is next, open questions.';
    body.appendChild(area);

    var save = document.createElement('button');
    save.className = 'p2-btn';
    save.textContent = 'Save scratchpad';
    save.addEventListener('click', function () {
      save.disabled = true;
      api('/api/v2/bots/' + encodeURIComponent(bot.id) + '/scratch', {
        method: 'POST',
        body: { text: area.value }
      }).then(function (d) {
        save.disabled = false;
        if (!d || !d.ok) { toast((d && d.error) || 'Save failed'); return; }
        toast('Open Work saved');
      });
    });
    body.appendChild(save);

    var runsTitle = label('Background runs');
    body.appendChild(runsTitle);
    var runsWrap = document.createElement('div');
    runsWrap.id = 'p2-runs';
    renderRunsInto(runsWrap, bot);
    body.appendChild(runsWrap);

    var refresh = document.createElement('button');
    refresh.className = 'p2-btn ghost';
    refresh.textContent = 'Refresh runs';
    refresh.addEventListener('click', function () { loadRuns(); });
    body.appendChild(refresh);

    var dirty = false;
    area.addEventListener('input', function () { dirty = true; });
    api('/api/v2/bots/' + encodeURIComponent(bot.id) + '/scratch').then(function (d) {
      if (d && d.work && !dirty) { area.value = d.work.text || ''; }
    });
    loadRuns();
  }

  /* ----------------------------------------------------------- templates */
  var EMOJI = { researcher: '\uD83D\uDD0D', outreach: '\u2709\uFE0F', coder: '\u2699\uFE0F', reviewer: '\uD83D\uDD0E', ops: '\uD83D\uDD01', chief: '\uD83E\uDDE0' };

  function renderTemplates(body) {
    body.innerHTML = '';
    body.appendChild(label('Start from a template'));
    state.templates.forEach(function (tpl) {
      var card = document.createElement('div');
      card.className = 'p2-tpl';
      var em = document.createElement('div');
      em.className = 'em';
      em.textContent = EMOJI[tpl.slug] || '\u2728';
      var grow = document.createElement('div');
      grow.className = 'grow';
      var title = document.createElement('div');
      title.className = 'title';
      title.textContent = tpl.name;
      var sub = document.createElement('div');
      sub.className = 'sub';
      sub.textContent = tpl.tagline;
      grow.appendChild(title);
      grow.appendChild(sub);
      var use = document.createElement('button');
      use.className = 'p2-btn sm';
      use.textContent = 'Create';
      use.addEventListener('click', function () {
        use.disabled = true;
        api('/api/v2/templates/' + encodeURIComponent(tpl.slug), { method: 'POST', body: {} })
          .then(function (d) {
            use.disabled = false;
            if (!d || !d.ok) { toast((d && d.error) || 'Could not create the bot'); return; }
            state.bots = d.bots || state.bots;
            if (d.created) { state.selected = d.created.id; }
            state.mode = 'bot';
            state.tab = 'model';
            toast((d.created ? d.created.name : tpl.name) + ' created');
            render();
          });
      });
      card.appendChild(em);
      card.appendChild(grow);
      card.appendChild(use);
      body.appendChild(card);
    });
    var back = document.createElement('button');
    back.className = 'p2-btn ghost';
    back.textContent = 'Back to bots';
    back.addEventListener('click', function () { state.mode = 'bot'; render(); });
    body.appendChild(back);
  }

  /* ------------------------------------------------------------- tiny bits */
  function label(text) {
    var el = document.createElement('div');
    el.className = 'p2-label';
    el.textContent = text;
    return el;
  }

  function hint(text) {
    var el = document.createElement('p');
    el.className = 'p2-hint';
    el.textContent = text;
    return el;
  }

  /* ------------------------------------------------------------------ boot */
  function boot() {
    if (!document.getElementById('chat-feed') && !document.querySelector('header')) { return; }
    mount();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
  window.__phase2 = { open: open, close: close, state: state };
})();
