/* FLUCHTFIEBER – Browser-Client
   Der Server rechnet alles; hier werden nur Tasten verschickt ("input" mit je einem Wert pro lokalem Spieler)
   und die Snapshots gezeichnet. Event-Namen: siehe config.protocol aus "welcome". */
(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const TICK_MS = 1000 / 60;
  const INTERP = 2.2;
  const lsGet = (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } };
  const lsSet = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* egal */ } };
  const clamp = (v, a, b) => (v < a ? a : v > b ? b : v);
  const lerp = (a, b, t) => a + (b - a) * t;

  const S = {
    cfg: null, sid: null, ids: [], names: [], profiles: [], lobby: null, screen: 'join',
    roster: {}, order: [], spectator: false, snaps: [], round: 0, lastCd: -1, lastPhase: '',
    sound: lsGet('ff_sound') !== '0', results: null, resultsUntil: 0,
  };

  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    if (attrs) for (const k in attrs) {
      const v = attrs[k];
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') e.className = Array.isArray(v) ? v.filter(Boolean).join(' ') : v;
      else if (k === 'style') Object.assign(e.style, v);
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v);
    }
    for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) e.append(kid.nodeType ? kid : String(kid));
    return e;
  }
  function toast(msg, err) {
    const box = $('toasts');
    const d = el('div', { class: err ? 'err' : null }, msg);
    box.append(d);
    while (box.children.length > 4) box.firstChild.remove();
    setTimeout(() => d.remove(), 3500);
  }
  function show(name) {
    S.screen = name;
    for (const s of ['join', 'lobby', 'game']) $('screen-' + s).classList.toggle('active', s === name);
    if (name === 'game') resize();
  }
  function tokens() { try { return JSON.parse(lsGet('ff_tokens') || '{}') || {}; } catch (e) { return {}; } }

  /* ------------------------------------------------------------ Ton */
  let AC = null, noiseBuf = null;
  function ac() {
    if (!S.sound) return null;
    if (!AC) { try { AC = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { return null; } }
    if (AC.state === 'suspended') AC.resume();
    return AC;
  }
  function noise(dur, vol, freq, q) {
    const a = ac(); if (!a) return;
    if (!noiseBuf) { noiseBuf = a.createBuffer(1, a.sampleRate * 0.6, a.sampleRate); const d = noiseBuf.getChannelData(0); for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1; }
    const s = a.createBufferSource(); s.buffer = noiseBuf;
    const f = a.createBiquadFilter(); f.type = 'bandpass'; f.frequency.value = freq; f.Q.value = q || 1;
    const g = a.createGain(); g.gain.setValueAtTime(vol, a.currentTime); g.gain.exponentialRampToValueAtTime(0.001, a.currentTime + dur);
    s.connect(f); f.connect(g); g.connect(a.destination); s.start(); s.stop(a.currentTime + dur);
  }
  function tone(f0, f1, dur, type, vol, delay) {
    const a = ac(); if (!a) return;
    const t = a.currentTime + (delay || 0), o = a.createOscillator(), g = a.createGain();
    o.type = type; o.frequency.setValueAtTime(f0, t); o.frequency.exponentialRampToValueAtTime(Math.max(20, f1), t + dur);
    g.gain.setValueAtTime(vol, t); g.gain.exponentialRampToValueAtTime(0.001, t + dur);
    o.connect(g); g.connect(a.destination); o.start(t); o.stop(t + dur + 0.02);
  }
  const sfx = {
    jump(c) { tone(260 + c * 200, 520 + c * 300, 0.12, 'triangle', 0.08); },
    shot(item) {
      if (item === 'shotgun') { noise(0.25, 0.4, 700, 0.6); tone(140, 50, 0.2, 'sine', 0.3); }
      else if (item === 'sniper') { noise(0.3, 0.5, 1800, 1); tone(300, 60, 0.3, 'sawtooth', 0.12); }
      else if (item === 'rocket' || item === 'bomb') { noise(0.3, 0.25, 400, 0.7); }
      else if (item === 'minigun') tone(900, 300, 0.05, 'square', 0.04);
      else { noise(0.1, 0.25, 1500, 1); tone(500, 120, 0.08, 'square', 0.08); }
    },
    hit(f) { const k = clamp(f / 15, 0.2, 1.3); tone(220, 60, 0.12 + 0.1 * k, 'sine', 0.3 * k); noise(0.1, 0.2 * k, 900, 1); },
    boom() { noise(0.8, 0.7, 140, 0.5); tone(120, 30, 0.6, 'sine', 0.5); },
    fall() { tone(700, 120, 0.6, 'sine', 0.12); },
    pickup() { tone(660, 990, 0.08, 'square', 0.1); tone(990, 1320, 0.1, 'square', 0.08, 0.07); },
    beep(hi) { tone(hi ? 880 : 440, hi ? 880 : 440, hi ? 0.35 : 0.15, 'square', 0.12); },
    win() { [523, 659, 784, 1047].forEach((f, i) => tone(f, f, 0.2, 'square', 0.1, i * 0.12)); },
    power() { tone(300, 1200, 0.3, 'sine', 0.12); },
  };

  /* ------------------------------------------------------------ Eingabe: 2 Spieler an einer Tastatur */
  const KEYMAP_ONE = { KeyW: [0, 'left'], KeyA: [0, 'left'], ArrowLeft: [0, 'left'], KeyE: [0, 'right'], KeyD: [0, 'right'], ArrowRight: [0, 'right'],
    KeyR: [0, 'action'], Space: [0, 'action'], ArrowUp: [0, 'action'] };
  const KEYMAP_TWO = { KeyW: [0, 'left'], KeyA: [0, 'left'], KeyE: [0, 'right'], KeyD: [0, 'right'], KeyR: [0, 'action'], Space: [0, 'action'],
    KeyI: [1, 'left'], ArrowLeft: [1, 'left'], KeyO: [1, 'right'], ArrowRight: [1, 'right'], KeyP: [1, 'action'], ArrowUp: [1, 'action'] };
  const keymap = () => (S.ids.length > 1 ? KEYMAP_TWO : KEYMAP_ONE);
  const held = new Set();
  let pressed = [0, 0], lastH = '', lastSent = 0, padPrev = [{}, {}];
  const bit = (a) => (S.cfg ? S.cfg.bits[a] : 0);
  const typing = (e) => e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT');

  function padBits() {
    const out = [0, 0];
    const pads = Array.from((navigator.getGamepads && navigator.getGamepads()) || []).filter((p) => p && p.connected);
    pads.slice(0, 2).forEach((pad, slot) => {
      if (slot >= S.ids.length) return;
      const b = (i) => !!(pad.buttons[i] && pad.buttons[i].pressed);
      const ax = pad.axes[0] || 0;
      const st = { left: b(4) || b(6) || b(14) || ax < -0.6, right: b(5) || b(7) || b(15) || ax > 0.6, action: b(0) || b(2) };
      for (const a in st) {
        if (st[a]) { out[slot] |= bit(a); if (!padPrev[slot][a]) pressed[slot] |= bit(a); }
      }
      padPrev[slot] = st;
    });
    return out;
  }
  function heldBits(pad) {
    const h = [pad[0] || 0, pad[1] || 0];
    const km = keymap();
    for (const code of held) { const m = km[code]; if (m) h[m[0]] |= bit(m[1]); }
    return h.slice(0, Math.max(1, S.ids.length));
  }
  let lastPad = [0, 0];
  function sendInput() {
    if (!S.socket || !S.socket.connected || S.screen !== 'game' || S.spectator) return;
    const h = heldBits(lastPad);
    const key = h.join(',');
    const now = performance.now();
    if (key !== lastH || pressed[0] || pressed[1] || now - lastSent > 100) {
      S.socket.emit('input', { h: h, p: pressed.slice(0, h.length) });
      pressed = [0, 0]; lastH = key; lastSent = now;
    }
  }
  document.addEventListener('keydown', (e) => {
    ac();
    if (S.screen !== 'game' || typing(e)) return;
    const m = keymap()[e.code];
    if (!m) return;
    e.preventDefault();
    if (held.has(e.code)) return;
    held.add(e.code);
    pressed[m[0]] |= bit(m[1]);
    sendInput();
  });
  document.addEventListener('keyup', (e) => { if (held.delete(e.code)) sendInput(); });
  window.addEventListener('blur', () => { held.clear(); sendInput(); });
  document.addEventListener('mousedown', () => ac());

  /* ------------------------------------------------------------ Netzwerk */
  function connect() {
    if (typeof io === 'undefined') { $('join-msg').textContent = 'Socket.IO fehlt (static/js/socket.io.min.js).'; return; }
    const sock = io({ transports: ['websocket', 'polling'] });
    S.socket = sock;
    sock.on('connect', () => { if (S.names.length) join(true); });
    sock.on('disconnect', () => { if (S.names.length) toast('Verbindung verloren – verbinde neu …', true); });
    const H = {
      welcome(d) {
        S.sid = d.sid; S.ids = d.ids; S.names = d.names; S.cfg = d.config;
        const t = tokens();
        for (const n in d.tokens) t[n.toLowerCase()] = d.tokens[n];
        lsSet('ff_tokens', JSON.stringify(t));
        fillSettings();
        if (S.screen === 'join') show('lobby');
      },
      profiles(d) { S.profiles = d; renderLocals(); },
      lobby(d) { S.lobby = d; renderLobby(); if (d.phase === 'lobby' && S.screen === 'game') { $('results').classList.add('hidden'); show('lobby'); } },
      start: onStart,
      snap: onSnap,
      results: onResults,
      error_msg(d) { toast(d.message, true); $('join-msg').textContent = d.message; },
    };
    for (const ev in H) sock.on(ev, (d) => { try { H[ev](d || {}); } catch (e) { console.error(ev, e); } });
  }
  function join(rejoin) {
    const t = tokens();
    const names = rejoin ? S.names : [$('name1').value.trim()].concat($('two').checked ? [$('name2').value.trim()] : []);
    if (names.some((n) => n.length < 2)) { $('join-msg').textContent = 'Bitte Namen mit mindestens 2 Zeichen.'; return; }
    if (!rejoin) { lsSet('ff_name1', names[0]); if (names[1]) lsSet('ff_name2', names[1]); lsSet('ff_two', names.length > 1 ? '1' : '0'); }
    S.names = names;
    S.socket.emit('join', { players: names.map((n) => ({ name: n, token: t[n.toLowerCase()] })) });
  }

  /* ------------------------------------------------------------ Lobby */
  function avatar(char, size) {
    const c = document.createElement('canvas');
    c.width = c.height = size * 2;
    const g = c.getContext('2d');
    g.translate(size, size * 1.25);
    g.scale(size / 34, size / 34);
    drawRunnerBody(g, char, 0, 1, 0, null, 0, 0, 0, null);
    return c;
  }
  function fillSettings() {
    const sel = $('set-maps');
    sel.textContent = '';
    sel.append(el('option', { value: 'mix' }, 'Alle Strecken (Zufall)'));
    for (const id in S.cfg.maps) sel.append(el('option', { value: id }, S.cfg.maps[id].name));
  }
  function renderLocals() {
    const box = $('locals');
    if (!S.cfg) return;
    box.textContent = '';
    S.profiles.forEach((p, slot) => {
      if (!p) return;
      const keysTxt = S.ids.length > 1 ? (slot === 0 ? 'W / E / R' : 'I / O / P') : 'W / E / R';
      box.append(el('div', { class: 'local' },
        el('div', { class: 'local-head' }, avatar(p.char, 26), el('b', null, p.name), el('span', { class: 'tag-s' }, keysTxt),
          el('span', { class: 'coins' }, '🪙 ' + p.coins)),
        el('div', { class: 'chars' }, Object.keys(S.cfg.characters).map((cid) => {
          const c = S.cfg.characters[cid], own = p.unlocked.includes(cid);
          const item = S.cfg.items[c.start];
          return el('div', { class: ['char', p.char === cid && 'sel', !own && 'locked'], onclick: () => {
            if (own) S.socket.emit('pick', { slot, char: cid });
            else if (p.coins >= c.price) { if (confirm(c.name + ' für ' + c.price + ' Münzen freischalten?')) S.socket.emit('buy', { slot, char: cid }); }
            else toast('Dafür fehlen dir ' + (c.price - p.coins) + ' Münzen.', true);
          } }, avatar(cid, 40), el('b', null, c.name), el('small', null, '' + item.name),
          own ? null : el('div', { class: 'price' }, '🪙 ' + c.price));
        }))));
    });
  }
  function renderLobby() {
    const d = S.lobby;
    if (!d || !S.cfg) return;
    const isHost = d.host === S.sid;
    const all = d.players.map((p) => Object.assign({ bot: false }, p)).concat(d.bots.map((b) => Object.assign({ bot: true }, b)));
    $('count').textContent = all.length + ' / ' + d.max;
    const ul = $('runner-list');
    ul.textContent = '';
    for (const p of all) {
      ul.append(el('li', { class: S.ids.includes(p.id) ? 'me' : null }, avatar(p.char, 15), el('span', { class: 'nm' }, p.name),
        p.sid === d.host && p.slot === 0 && el('span', { class: 'tag-s' }, 'Host'),
        p.bot && el('span', { class: 'tag-s' }, { easy: 'leicht', normal: 'normal', hard: 'schwer' }[p.level]),
        p.bot && isHost && el('button', { class: 'btn btn-tiny', onclick: () => S.socket.emit('remove_bot', { id: p.id }) }, '✕')));
    }
    $('set-maps').value = d.settings.maps;
    $('set-wins').value = String(d.settings.wins);
    $('host-box').classList.toggle('readonly', !isHost);
    $('host-note').textContent = isHost ? '(du bist Host)' : '– nur der Host ändert das';
    $('start-btn').classList.toggle('hidden', !isHost);
    $('start-btn').disabled = d.phase !== 'lobby';
    $('lobby-status').textContent = d.phase === 'game' ? '🏁 Ein Rennen läuft – du schaust zu.' :
      isHost ? 'Hol dir Bots dazu oder warte auf Freunde, dann starte das Rennen.' : 'Warte auf den Host …';
    const b = $('board');
    b.textContent = '';
    if (!d.board.length) b.append(el('li', null, el('span', null, 'Noch keine Rennen.')));
    for (const r of d.board) b.append(el('li', null, r.name + ' ', el('span', null, r.wins + ' Siege · ' + r.rounds + ' Runden')));
  }
  function bindUi() {
    $('two').checked = lsGet('ff_two') === '1';
    $('p2-row').classList.toggle('hidden', !$('two').checked);
    $('two').onchange = () => $('p2-row').classList.toggle('hidden', !$('two').checked);
    $('name1').value = lsGet('ff_name1') || '';
    $('name2').value = lsGet('ff_name2') || '';
    $('join-btn').onclick = () => { ac(); $('join-msg').textContent = ''; join(false); };
    ['name1', 'name2'].forEach((id) => $(id).addEventListener('keydown', (e) => { if (e.key === 'Enter') $('join-btn').click(); }));
    const send = () => S.socket.emit('settings', { maps: $('set-maps').value, wins: parseInt($('set-wins').value, 10) });
    $('set-maps').onchange = send;
    $('set-wins').onchange = send;
    $('add-bot').onclick = () => S.socket.emit('add_bot', { level: $('bot-level').value });
    $('start-btn').onclick = () => { ac(); S.socket.emit('start'); };
    $('res-lobby').onclick = () => S.socket.emit('to_lobby');
    $('btn-sound').textContent = S.sound ? '🔊' : '🔇';
    $('btn-sound').onclick = () => { S.sound = !S.sound; lsSet('ff_sound', S.sound ? '1' : '0'); $('btn-sound').textContent = S.sound ? '🔊' : '🔇'; };
  }

  /* ------------------------------------------------------------ Rennen */
  const hud = {};
  function onStart(d) {
    S.roster = {}; S.order = [];
    for (const r of d.roster) { S.roster[r.id] = r; S.order.push(r.id); }
    S.spectator = !S.ids.some((id) => S.roster[id]);
    S.snaps = []; S.round = 0; S.lastCd = -1; S.lastPhase = '';
    held.clear(); pressed = [0, 0]; lastH = '';
    FX.reset(); cam.init = false;
    $('spectator').classList.toggle('hidden', !S.spectator);
    $('results').classList.add('hidden');
    $('banner').classList.add('hidden');
    buildHud(d.wins);
    show('game');
  }
  function buildHud(wins) {
    const box = $('hud');
    box.textContent = '';
    for (const k in hud) delete hud[k];
    S.wins = wins;
    const prog = $('progress');
    prog.textContent = '';
    prog.append(el('span', { class: 'flag' }, '🏁'));
    for (const id of S.order) {
      const r = S.roster[id], col = S.cfg.characters[r.char].color;
      const dot = el('div', { class: ['dot', S.ids.includes(id) && 'me'], style: { background: col } });
      prog.append(dot);
      hud[id] = { dot };
      if (!S.ids.includes(id)) continue;
      const slot = S.ids.indexOf(id);
      const item = el('div', { class: 'item' });
      const winsEl = el('div', { class: 'wins' });
      const keys = S.ids.length > 1 ? (slot === 0 ? 'W/E springen · R Waffe' : 'I/O springen · P Waffe') : 'W/E springen · R Waffe';
      const av = avatar(r.char, 22); av.className = 'av';
      box.append(el('div', { class: 'card me' }, av, el('div', null, el('div', { class: 'nm' }, r.name), winsEl, item, el('div', { class: 'keys' }, keys))));
      Object.assign(hud[id], { item, winsEl, last: '' });
    }
  }
  function updateHud(snap) {
    const m = S.cfg.maps[snap.map];
    const sx = m.start[0][0], gx = m.goal.x + m.goal.w / 2;
    for (const p of snap.p) {
      const h = hud[p[0]];
      if (!h) continue;
      h.dot.style.left = clamp((p[1] - sx) / (gx - sx), 0, 1) * 100 + '%';
      if (!h.item) continue;
      const key = p[6] + '|' + p[7] + '|' + p[9];
      if (key === h.last) continue;
      h.last = key;
      h.winsEl.textContent = '★'.repeat(p[9]) + '☆'.repeat(Math.max(0, S.wins - p[9]));
      h.item.textContent = '';
      if (p[6]) {
        const it = S.cfg.items[p[6]];
        h.item.append(itemIcon(p[6]), it.name + (it.kind === 'power' ? '' : ' ×' + p[7]));
      } else h.item.append('— keine Waffe —');
    }
  }
  function itemIcon(kind) {
    const c = document.createElement('canvas');
    c.width = 92; c.height = 46;
    const g = c.getContext('2d');
    g.translate(40, 24); g.scale(1.3, 1.3);
    drawItem(g, kind, 0);
    return c;
  }

  const nameOf = (id) => (S.roster[id] ? S.roster[id].name : '?');
  function onSnap(s) {
    if (S.screen !== 'game') return;
    s.recv = performance.now();
    if (s.rd !== S.round) {                // neue Runde: Puffer leeren (Tick-Zähler startet neu)
      S.snaps = []; S.round = s.rd; cam.init = false; FX.reset();
      $('banner').classList.add('hidden');
    }
    const L = S.snaps;
    if (L.length && s.t <= L[L.length - 1].t) return;
    L.push(s);
    if (L.length > 40) L.splice(0, L.length - 40);
    for (const e of s.e) handleEvent(e, s);
    // Countdown / Phase
    const cd = s.ph === 'countdown' ? Math.ceil(s.pt / 60) : 0;
    if (cd !== S.lastCd) {
      const c = $('countdown');
      if (cd > 0) { c.textContent = cd; sfx.beep(false); }
      else if (S.lastCd > 0) { c.textContent = 'LOS!'; sfx.beep(true); setTimeout(() => { if (c.textContent === 'LOS!') c.textContent = ''; }, 700); }
      c.classList.remove('pop'); void c.offsetWidth; c.classList.add('pop');
      S.lastCd = cd;
    }
    const m = S.cfg.maps[s.map];
    $('round-info').textContent = 'Runde ' + s.rd + ' · ' + m.name;
    const secs = s.ph === 'race' ? Math.ceil(s.pt / 60) : 0;
    $('timer').textContent = s.ph === 'race' ? Math.floor(secs / 60) + ':' + String(secs % 60).padStart(2, '0') : '';
    updateHud(s);
  }
  function handleEvent(e, s) {
    switch (e.k) {
      case 'jump': if (S.ids.includes(e.id)) sfx.jump(e.c); FX.dust(posOf(e.id), 4); break;
      case 'shot': sfx.shot(e.item); break;
      case 'hit': FX.sparks(e.x, e.y, e.f, e.shield); sfx.hit(e.f); if (S.ids.includes(e.id)) cam.shake = Math.max(cam.shake, clamp(e.f, 3, 14)); break;
      case 'boom': FX.boom(e.x, e.y, e.r); sfx.boom(); cam.shake = Math.max(cam.shake, 14); break;
      case 'spark': FX.sparks(e.x, e.y, 2, false); break;
      case 'fall': if (S.ids.includes(e.id)) { sfx.fall(); toast('💨 ' + nameOf(e.id) + ' ist abgestürzt – zurück zum Checkpoint!'); } break;
      case 'pickup': if (S.ids.includes(e.id)) { sfx.pickup(); toast('📦 ' + nameOf(e.id) + ': ' + S.cfg.items[e.item].name); } break;
      case 'power': sfx.power(); break;
      case 'checkpoint': if (S.ids.includes(e.id)) toast('🚩 Checkpoint ' + e.n + ' erreicht'); break;
      case 'round_end': {
        const w = e.winner;
        const b = $('banner');
        b.textContent = '';
        b.append(w ? (S.ids.includes(w) ? '🎉 ' + nameOf(w) + ' entkommt!' : nameOf(w) + ' entkommt!') : 'Niemand entkommt …',
          el('small', null, e.reason === 'time' ? 'Zeit abgelaufen – am nächsten dran' : 'Runde ' + e.round));
        b.classList.remove('hidden');
        if (w && S.ids.includes(w)) sfx.win(); else sfx.beep(true);
        S.leaving = { id: w, t: performance.now() };
        break;
      }
      case 'round': S.leaving = null; break;
      case 'left': toast(nameOf(e.id) + ' hat das Spiel verlassen.'); break;
      default: break;
    }
  }
  function onResults(d) {
    S.results = d;
    const mine = d.rows.filter((r) => S.ids.includes(r.id));
    const won = mine.some((r) => r.won);
    $('res-title').textContent = won ? 'GESCHAFFT!' : 'RENNEN VORBEI';
    const w = d.rows.find((r) => r.won);
    $('res-sub').textContent = (w ? w.name + ' gewinnt' : 'Kein Sieger') + ' nach ' + d.rounds + ' Runden';
    const body = $('res-rows');
    body.textContent = '';
    d.rows.forEach((r, i) => body.append(el('tr', { class: r.won ? 'win' : null }, el('td', null, (i + 1) + '.'),
      el('td', null, el('div', { class: 'who' }, avatar(r.char, 14), r.name + (r.bot ? ' 🤖' : ''))), el('td', null, '★'.repeat(r.wins) || '–'))));
    $('res-coins').textContent = S.profiles.filter(Boolean).map((p) => p.name + ': 🪙 ' + p.coins).join(' · ');
    $('res-lobby').classList.toggle('hidden', !(S.lobby && S.lobby.host === S.sid));
    S.resultsUntil = performance.now() + 15000;
    $('results').classList.remove('hidden');
  }

  /* ------------------------------------------------------------ Effekte (festes Budget) */
  const FX = (() => {
    const BUDGET = Math.min(innerWidth, innerHeight) < 700 ? 90 : 170;
    let parts = [], rings = [], flashes = [];
    const add = (p) => { if (parts.length < BUDGET) parts.push(p); };
    return {
      reset() { parts = []; rings = []; flashes = []; },
      dust(pos, n) { if (!pos) return; for (let i = 0; i < n; i++) add({ x: pos[0] + (Math.random() - 0.5) * 30, y: pos[1] + 20, vx: (Math.random() - 0.5) * 3, vy: -Math.random() * 1.5, life: 24, max: 24, s: 7 + Math.random() * 6, c: '#d8d0c0', k: 'puff' }); },
      sparks(x, y, f, shield) {
        const n = clamp(Math.round(3 + f * 0.5), 3, 12);
        for (let i = 0; i < n; i++) { const a = Math.random() * Math.PI * 2, sp = 3 + Math.random() * (3 + f * 0.3); add({ x, y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, life: 16, max: 16, s: 4, c: shield ? '#7fd8ff' : '#ffe27a', k: 'spark' }); }
        rings.push({ x, y, r: 6, max: 20 + f * 2.5, life: 12, c: shield ? '#7fd8ff' : '#ffffff' });
        if (rings.length > 12) rings.shift();
      },
      boom(x, y, r) {
        flashes.push({ x, y, r, life: 16 });
        rings.push({ x, y, r: 10, max: r * 1.25, life: 20, c: '#ffb21e' });
        for (let i = 0; i < 12; i++) { const a = Math.random() * Math.PI * 2, sp = 1.5 + Math.random() * 3; add({ x, y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp - 1, life: 45, max: 45, s: 16 + Math.random() * 14, c: '#57505e', k: 'puff' }); }
        for (let i = 0; i < 10; i++) { const a = Math.random() * Math.PI * 2, sp = 6 + Math.random() * 8; add({ x, y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, life: 22, max: 22, s: 5, c: '#ffd23f', k: 'spark' }); }
      },
      trail(x, y, c) { if (parts.length < BUDGET * 0.6) add({ x, y, vx: 0, vy: -0.4, life: 22, max: 22, s: 8, c, k: 'puff' }); },
      step() {
        parts = parts.filter((p) => --p.life > 0);
        for (const p of parts) { p.x += p.vx; p.y += p.vy; if (p.k === 'spark') { p.vx *= 0.9; p.vy = p.vy * 0.9 + 0.2; } else { p.vx *= 0.95; } }
        rings = rings.filter((r) => --r.life > 0);
        flashes = flashes.filter((f) => --f.life > 0);
      },
      draw(g) {
        for (const f of flashes) { g.globalAlpha = f.life / 16 * 0.8; g.fillStyle = f.life > 10 ? '#fff6d0' : '#ff9a3a'; g.beginPath(); g.arc(f.x, f.y, f.r * (1.1 - f.life / 32), 0, Math.PI * 2); g.fill(); }
        for (const r of rings) { g.globalAlpha = clamp(r.life / 12, 0, 1); g.strokeStyle = r.c; g.lineWidth = 4; g.beginPath(); g.arc(r.x, r.y, lerp(r.max, r.r, r.life / 20), 0, Math.PI * 2); g.stroke(); }
        for (const p of parts) {
          g.globalAlpha = p.life / p.max; g.fillStyle = p.c;
          if (p.k === 'spark') g.fillRect(p.x - p.s / 2, p.y - p.s / 2, p.s, p.s);
          else { g.beginPath(); g.arc(p.x, p.y, p.s * (1.4 - 0.4 * p.life / p.max), 0, Math.PI * 2); g.fill(); }
        }
        g.globalAlpha = 1;
      },
    };
  })();

  /* ------------------------------------------------------------ Zeichnen: Figuren */
  function shade(hex, f) {
    const n = parseInt(hex.slice(1), 16);
    let r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    if (f < 0) { r *= 1 + f; g *= 1 + f; b *= 1 + f; } else { r += (255 - r) * f; g += (255 - g) * f; b += (255 - b) * f; }
    return 'rgb(' + Math.round(r) + ',' + Math.round(g) + ',' + Math.round(b) + ')';
  }
  function rr(g, x, y, w, h, r) {
    g.beginPath(); g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + h, r); g.arcTo(x + w, y + h, x, y + h, r); g.arcTo(x, y + h, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath();
  }

  /* Figur in lokalen Koordinaten (Mitte = Körpermitte, Blick nach +x). limbs: Schlenker-Winkel der Arme/Beine */
  function drawRunnerBody(g, charId, t, facing, charge, item, limbA, limbB, squash, flags) {
    const ch = (S.cfg && S.cfg.characters[charId]) || { color: '#888', accent: '#fff', hat: '' };
    const col = ch.color, acc = ch.accent;
    g.save();
    g.scale(facing, 1);
    const sq = 1 - squash * 0.25;
    g.scale(1 + squash * 0.15, sq);
    // Beine
    g.strokeStyle = shade(col, -0.45); g.lineWidth = 8; g.lineCap = 'round';
    g.beginPath(); g.moveTo(-7, 14); g.lineTo(-7 + Math.sin(limbB) * 10, 30); g.moveTo(7, 14); g.lineTo(7 - Math.sin(limbB) * 10, 30); g.stroke();
    g.fillStyle = '#1d1a26';
    g.beginPath(); g.ellipse(-7 + Math.sin(limbB) * 10, 31, 6, 3.5, 0, 0, Math.PI * 2); g.ellipse(7 - Math.sin(limbB) * 10, 31, 6, 3.5, 0, 0, Math.PI * 2); g.fill();
    // hinterer Arm
    g.strokeStyle = shade(col, -0.3); g.lineWidth = 7;
    g.beginPath(); g.moveTo(-6, -6); g.lineTo(-6 - Math.cos(limbA) * 14, -6 + Math.sin(limbA) * 14 + 6); g.stroke();
    // Körper
    g.fillStyle = col;
    rr(g, -15, -18, 30, 34, 12); g.fill();
    g.fillStyle = acc; g.fillRect(-15, 4, 30, 5);
    g.fillStyle = 'rgba(255,255,255,0.18)'; rr(g, -11, -15, 9, 18, 5); g.fill();
    // Kopf
    g.fillStyle = charId === 'robo' ? '#9aa6b5' : '#f2d1b0';
    g.beginPath(); g.arc(2, -30, 14, 0, Math.PI * 2); g.fill();
    // Augen (Sterne bei Betäubung)
    g.fillStyle = '#1b1625';
    if (flags && flags.stun) { g.font = 'bold 11px sans-serif'; g.fillText('x', 4, -27); g.fillText('x', 10, -27); }
    else { g.beginPath(); g.arc(7, -31, 2.4, 0, Math.PI * 2); g.arc(13, -31, 2.4, 0, Math.PI * 2); g.fill(); }
    g.fillStyle = '#b5524a'; g.fillRect(6, -23, 7, 2);
    drawHat(g, ch.hat, acc, col);
    // vorderer Arm mit Waffe
    g.save();
    g.translate(8, -6);
    if (item) { g.rotate(0); g.strokeStyle = shade(col, -0.15); g.lineWidth = 7; g.beginPath(); g.moveTo(0, 0); g.lineTo(16, 2); g.stroke(); g.translate(18, 2); drawItem(g, item, t); }
    else { g.rotate(limbA * 0.8); g.strokeStyle = shade(col, -0.15); g.lineWidth = 7; g.beginPath(); g.moveTo(0, 0); g.lineTo(12, 12); g.stroke(); }
    g.restore();
    g.restore();
  }
  function drawHat(g, hat, acc, col) {
    switch (hat) {
      case 'beanie': g.fillStyle = acc; g.beginPath(); g.arc(2, -34, 14, Math.PI, 0); g.fill(); g.fillRect(-12, -36, 28, 5); break;
      case 'cap': g.fillStyle = '#1e3a8a'; g.beginPath(); g.arc(2, -35, 14, Math.PI, 0); g.fill(); g.fillRect(2, -37, 20, 4); g.fillStyle = acc; g.fillRect(-1, -45, 6, 5); break;
      case 'cowboy': g.fillStyle = '#7c4a1a'; g.fillRect(-18, -40, 40, 5); rr(g, -8, -56, 22, 18, 5); g.fill(); g.fillStyle = acc; g.fillRect(-8, -43, 22, 3); break;
      case 'helmet': g.strokeStyle = '#cbd5e1'; g.lineWidth = 3; g.fillStyle = 'rgba(147,197,253,0.35)'; g.beginPath(); g.arc(2, -30, 19, 0, Math.PI * 2); g.fill(); g.stroke(); break;
      case 'bun': g.fillStyle = '#d1d5db'; g.beginPath(); g.arc(2, -38, 13, Math.PI, 0); g.fill(); g.beginPath(); g.arc(-6, -48, 7, 0, Math.PI * 2); g.fill(); g.strokeStyle = '#1f2937'; g.lineWidth = 1.5; g.beginPath(); g.arc(8, -30, 4, 0, Math.PI * 2); g.arc(14, -30, 4, 0, Math.PI * 2); g.stroke(); break;
      case 'mask': g.fillStyle = col; g.beginPath(); g.arc(2, -30, 14.5, Math.PI * 0.9, Math.PI * 2.1); g.fill(); g.fillStyle = '#f2d1b0'; g.fillRect(4, -34, 13, 7); g.fillStyle = '#1b1625'; g.beginPath(); g.arc(8, -31, 2, 0, Math.PI * 2); g.arc(13, -31, 2, 0, Math.PI * 2); g.fill(); g.fillStyle = acc; g.fillRect(-13, -38, 28, 3); g.fillRect(-20, -38, 8, 2); break;
      case 'chef': g.fillStyle = '#fff'; g.fillRect(-9, -46, 22, 10); g.beginPath(); g.arc(-4, -48, 7, 0, Math.PI * 2); g.arc(4, -51, 8, 0, Math.PI * 2); g.arc(11, -48, 7, 0, Math.PI * 2); g.fill(); break;
      case 'antenna': g.strokeStyle = '#475569'; g.lineWidth = 2; g.beginPath(); g.moveTo(2, -44); g.lineTo(2, -56); g.stroke(); g.fillStyle = acc; g.beginPath(); g.arc(2, -57, 4, 0, Math.PI * 2); g.fill(); g.fillStyle = acc; g.fillRect(4, -34, 14, 6); break;
      case 'pirate': g.fillStyle = '#111'; g.beginPath(); g.moveTo(-16, -38); g.quadraticCurveTo(2, -60, 22, -38); g.closePath(); g.fill(); g.fillStyle = '#fff'; g.font = 'bold 8px sans-serif'; g.fillText('☠', -1, -44); g.fillStyle = '#111'; g.fillRect(9, -34, 8, 6); break;
      default: break;
    }
  }
  /* Waffen/Items: Ursprung = Griff, Lauf zeigt nach +x */
  function drawItem(g, kind, t) {
    switch (kind) {
      case 'pistol': g.fillStyle = '#374151'; rr(g, -2, -5, 20, 8, 2); g.fill(); g.fillRect(0, 2, 6, 9); break;
      case 'shotgun': g.fillStyle = '#7c4a1a'; g.fillRect(-10, -3, 14, 8); g.fillStyle = '#4b5563'; g.fillRect(2, -5, 30, 5); g.fillRect(2, 1, 28, 4); break;
      case 'sniper': g.fillStyle = '#1f2937'; g.fillRect(-10, -3, 48, 5); g.fillStyle = '#6b7280'; g.fillRect(4, -10, 14, 5); g.fillStyle = '#7c4a1a'; g.fillRect(-14, -2, 10, 8); break;
      case 'rocket': g.fillStyle = '#4d7c0f'; rr(g, -12, -7, 42, 13, 4); g.fill(); g.fillStyle = '#dc2626'; g.beginPath(); g.moveTo(30, -6); g.lineTo(38, -1); g.lineTo(30, 5); g.closePath(); g.fill(); break;
      case 'minigun': g.fillStyle = '#4b5563'; rr(g, -6, -8, 16, 16, 3); g.fill(); g.fillStyle = '#9ca3af'; for (let i = -1; i <= 1; i++) g.fillRect(10, i * 4 - 1, 24, 3); break;
      case 'bomb': g.fillStyle = '#111827'; g.beginPath(); g.arc(6, 0, 10, 0, Math.PI * 2); g.fill(); g.strokeStyle = '#a16207'; g.lineWidth = 2; g.beginPath(); g.moveTo(6, -10); g.quadraticCurveTo(10, -16, 14, -14); g.stroke(); g.fillStyle = '#fbbf24'; g.beginPath(); g.arc(14, -14, 2.5 + Math.sin(t * 0.03), 0, Math.PI * 2); g.fill(); break;
      case 'shield': g.fillStyle = '#38bdf8'; g.beginPath(); g.moveTo(0, -12); g.lineTo(14, -8); g.lineTo(12, 6); g.lineTo(0, 14); g.lineTo(-12, 6); g.lineTo(-14, -8); g.closePath(); g.fill(); g.fillStyle = '#e0f2fe'; g.fillRect(-2, -8, 4, 16); break;
      case 'boots': g.fillStyle = '#ef4444'; rr(g, -8, -6, 16, 14, 3); g.fill(); g.fillStyle = '#fbbf24'; g.beginPath(); g.moveTo(-6, 8); g.lineTo(0, 18); g.lineTo(6, 8); g.closePath(); g.fill(); break;
      default: break;
    }
  }

  /* Wackel-Zustand pro Figur (rein optisch): Arme/Beine schlenkern mit der Bewegung */
  const wob = {};
  function drawRunner(g, p, now) {
    const [id, x, y, ang, facing, charge, item, , flags, , vx, vy] = p;
    if (flags & 32) return;
    const info = S.roster[id];
    if (!info) return;
    const w = wob[id] || (wob[id] = { a: 0, av: 0, b: 0, bv: 0 });
    w.av += (-vy * 0.04 - w.a) * 0.12; w.av *= 0.82; w.a += w.av;
    w.bv += (vx * 0.06 - w.b) * 0.15; w.bv *= 0.8; w.b += w.bv;
    // Schatten auf dem Boden darunter
    const gy = groundBelow(x, y);
    if (gy < Infinity) {
      const k = clamp(1 - (gy - y) / 400, 0.2, 1);
      g.fillStyle = 'rgba(0,0,0,' + (0.28 * k).toFixed(3) + ')';
      g.beginPath(); g.ellipse(x, gy + 1, 22 * k, 5 * k, 0, 0, Math.PI * 2); g.fill();
    }
    g.save();
    g.translate(x, y);
    if (flags & 8) g.globalAlpha = 0.5 + 0.4 * Math.sin(now * 0.03);
    g.rotate(ang);
    const sq = charge ? Math.abs(charge) / S.cfg.charge_max : 0;
    drawRunnerBody(g, info.char, now, facing, charge, item, w.a + 0.6, w.b, sq, { stun: flags & 1 });
    g.restore();
    g.globalAlpha = 1;
    if (flags & 2) {          // Schild
      g.strokeStyle = 'rgba(125,211,252,0.9)'; g.lineWidth = 3; g.fillStyle = 'rgba(125,211,252,0.18)';
      g.beginPath(); g.arc(x, y - 6, 40 + Math.sin(now * 0.01) * 2, 0, Math.PI * 2); g.fill(); g.stroke();
    }
    if (flags & 4 && Math.random() < 0.6) FX.trail(x + (Math.random() - 0.5) * 12, y + 28, '#ff9a3a');
    if (flags & 1) {          // betäubt: Sterne kreisen
      g.fillStyle = '#ffe27a'; g.font = 'bold 14px sans-serif';
      for (let i = 0; i < 3; i++) { const a = now * 0.008 + i * 2.1; g.fillText('★', x + Math.cos(a) * 20 - 6, y - 56 + Math.sin(a) * 5); }
    }
    if (charge) {             // Sprung-Ladeanzeige
      const c = Math.abs(charge) / S.cfg.charge_max, d = Math.sign(charge);
      g.save(); g.translate(x, y - 62);
      g.fillStyle = 'rgba(0,0,0,0.55)'; rr(g, -26, -5, 52, 10, 5); g.fill();
      g.fillStyle = c > 0.85 ? '#ff5d73' : '#ffcf33'; rr(g, -24, -3, 48 * c, 6, 3); g.fill();
      g.fillStyle = '#fff'; g.beginPath(); g.moveTo(d * 36, 0); g.lineTo(d * 28, -7); g.lineTo(d * 28, 7); g.closePath(); g.fill();
      g.restore();
    }
    if (Math.hypot(vx, vy) > 16) FX.trail(x, y, '#ffffff');
  }

  /* ------------------------------------------------------------ Zeichnen: Welt */
  const cv = $('cv'), ctx = cv.getContext('2d');
  let W = 0, H = 0, DPR = 1, bg = null;
  const cam = { x: 0, y: 0, z: 1, shake: 0, init: false };
  function resize() {
    DPR = Math.min(1.5, window.devicePixelRatio || 1);
    W = window.innerWidth; H = window.innerHeight;
    cv.width = Math.round(W * DPR); cv.height = Math.round(H * DPR);
    if (bg) layoutParallax();
  }
  window.addEventListener('resize', resize);

  const THEMES = {
    city: { sky: ['#0f1033', '#3b2a6b', '#e0698a'], far: '#1b1640', near: '#120f2e', solid: ['#5b4d7a', '#2c2442'], top: '#c2b6e8', soft: '#8b6b4a' },
    desert: { sky: ['#4aa3e8', '#9fd3f5', '#ffe3a8'], far: '#e3b071', near: '#c98a4b', solid: ['#e0a85e', '#a8652e'], top: '#f6d19a', soft: '#8b5a2b' },
    construction: { sky: ['#5f9fd6', '#a9d1ef', '#f2e6c9'], far: '#8aa1b5', near: '#6b7f92', solid: ['#a3a3a3', '#5d5d5d'], top: '#f5c542', soft: '#f59e0b' },
    train: { sky: ['#f59e6b', '#f6c48f', '#fbe7c6'], far: '#9b6b8e', near: '#6b4f6e', solid: ['#b45309', '#6b2f08'], top: '#fde68a', soft: '#57534e' },
  };
  function buildBackground(mapId) {
    const m = S.cfg.maps[mapId], th = THEMES[m.theme] || THEMES.city;
    const c = document.createElement('canvas');
    c.width = 2400; c.height = 900;
    const g = c.getContext('2d');
    let seed = 11;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    if (m.theme === 'city') {
      g.fillStyle = '#fff'; for (let i = 0; i < 120; i++) { g.globalAlpha = 0.3 + rnd() * 0.6; g.fillRect(rnd() * 2400, rnd() * 400, 2, 2); }
      g.globalAlpha = 1;
      for (const [col, base, hmin, hmax] of [[th.far, 900, 250, 520], [th.near, 900, 150, 380]]) {
        let x = 0;
        while (x < 2400) {
          const w = 70 + rnd() * 110, h = hmin + rnd() * (hmax - hmin);
          g.fillStyle = col; g.fillRect(x, base - h, w, h);
          g.fillStyle = 'rgba(255,220,120,0.35)';
          for (let wy = base - h + 15; wy < base - 20; wy += 26) for (let wx = x + 10; wx < x + w - 12; wx += 18) if (rnd() < 0.35) g.fillRect(wx, wy, 8, 12);
          x += w + 6;
        }
      }
    } else if (m.theme === 'desert') {
      g.fillStyle = '#fff6d8'; g.beginPath(); g.arc(1800, 170, 80, 0, Math.PI * 2); g.fill();
      for (const [col, base, amp] of [[th.far, 620, 120], [th.near, 720, 90]]) {
        g.fillStyle = col; g.beginPath(); g.moveTo(0, 900);
        for (let x = 0; x <= 2400; x += 40) g.lineTo(x, base - Math.abs(Math.sin(x * 0.003 + base)) * amp);
        g.lineTo(2400, 900); g.fill();
      }
      g.fillStyle = '#2f6b3a';
      for (let i = 0; i < 9; i++) { const x = rnd() * 2400, y = 700 + rnd() * 80; g.fillRect(x, y - 60, 12, 60); g.fillRect(x - 14, y - 40, 14, 8); g.fillRect(x - 14, y - 56, 8, 20); g.fillRect(x + 12, y - 48, 12, 8); g.fillRect(x + 18, y - 64, 8, 22); }
    } else if (m.theme === 'construction') {
      for (let i = 0; i < 6; i++) {
        const x = 200 + i * 400 + rnd() * 120, h = 300 + rnd() * 300;
        g.fillStyle = th.far; g.fillRect(x, 900 - h, 140, h);
        g.strokeStyle = th.near; g.lineWidth = 3;
        for (let yy = 900 - h; yy < 900; yy += 40) { g.beginPath(); g.moveTo(x, yy); g.lineTo(x + 140, yy + 40); g.moveTo(x + 140, yy); g.lineTo(x, yy + 40); g.stroke(); }
      }
      g.strokeStyle = '#f5c542'; g.lineWidth = 8;
      g.beginPath(); g.moveTo(1500, 900); g.lineTo(1500, 200); g.lineTo(2100, 200); g.moveTo(1500, 240); g.lineTo(1300, 240); g.stroke();
      g.lineWidth = 2; g.beginPath(); g.moveTo(1950, 200); g.lineTo(1950, 420); g.stroke();
    } else {
      for (const [col, base, amp] of [[th.far, 600, 160], [th.near, 720, 110]]) {
        g.fillStyle = col; g.beginPath(); g.moveTo(0, 900);
        for (let x = 0; x <= 2400; x += 60) g.lineTo(x, base - Math.abs(Math.sin(x * 0.0025 + base * 2)) * amp - rnd() * 20);
        g.lineTo(2400, 900); g.fill();
      }
      g.fillStyle = '#5b3f5c';
      for (let x = 0; x < 2400; x += 160) { g.fillRect(x, 640, 8, 120); g.fillRect(x - 30, 640, 68, 4); }
    }
    bg = { c, th, theme: m.theme, map: mapId };
    $('sky').style.background = 'linear-gradient(180deg,' + th.sky[0] + ' 0%,' + th.sky[1] + ' 55%,' + th.sky[2] + ' 100%)';
    layoutParallax();
  }
  function layoutParallax() {
    const ps = Math.min(W / 1600, H / 900) * 0.95;
    const pc = $('para');
    pc.width = Math.round(2400 * ps); pc.height = Math.round(900 * ps);
    pc.getContext('2d').drawImage(bg.c, 0, 0, pc.width, pc.height);
    bg.ps = ps;
  }

  function moverPoly(m, off) { return m.poly.map(([x, y]) => [x + off[0], y + off[1]]); }
  function groundBelow(x, y) {
    if (!S.curMap) return Infinity;
    let best = Infinity;
    for (const poly of S.curMap.solid) {
      for (let i = 0; i < poly.length; i++) {
        const a = poly[i], b = poly[(i + 1) % poly.length];
        if ((x - a[0]) * (x - b[0]) > 0 || a[0] === b[0]) continue;
        const yy = a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]);
        if (yy >= y - 4 && yy < best) best = yy;
      }
    }
    for (const [x1, x2, yy] of S.curMap.soft) if (x >= x1 && x <= x2 && yy >= y - 4 && yy < best) best = yy;
    return best;
  }

  function polyPath(g, poly) {
    g.beginPath(); g.moveTo(poly[0][0], poly[0][1]);
    for (let i = 1; i < poly.length; i++) g.lineTo(poly[i][0], poly[i][1]);
    g.closePath();
  }
  function drawSolid(g, poly, th, theme) {
    let y1 = Infinity, y2 = -Infinity, x1 = Infinity, x2 = -Infinity;
    for (const [x, y] of poly) { y1 = Math.min(y1, y); y2 = Math.max(y2, y); x1 = Math.min(x1, x); x2 = Math.max(x2, x); }
    const grad = g.createLinearGradient(0, y1, 0, Math.min(y2, y1 + 500));
    grad.addColorStop(0, th.solid[0]); grad.addColorStop(1, th.solid[1]);
    polyPath(g, poly);
    g.fillStyle = grad; g.fill();
    g.save(); polyPath(g, poly); g.clip();
    if (theme === 'city') {
      g.fillStyle = 'rgba(255,220,120,0.28)';
      for (let yy = y1 + 40; yy < Math.min(y2, y1 + 700); yy += 46) for (let xx = x1 + 24; xx < x2 - 20; xx += 40) if (((xx * 13 + yy * 7) | 0) % 5 < 2) g.fillRect(xx, yy, 14, 20);
    } else if (theme === 'construction') {
      g.fillStyle = 'rgba(0,0,0,0.15)';
      for (let yy = y1 + 30; yy < Math.min(y2, y1 + 700); yy += 30) g.fillRect(x1, yy, x2 - x1, 2);
    } else if (theme === 'train' && y2 - y1 < 400) {
      g.fillStyle = 'rgba(0,0,0,0.18)';
      for (let xx = x1 + 20; xx < x2; xx += 26) g.fillRect(xx, y1, 6, y2 - y1);
      g.fillStyle = '#1f1b18';
      for (let xx = x1 + 60; xx < x2 - 40; xx += Math.max(200, (x2 - x1) - 120)) { g.beginPath(); g.arc(xx, y2 + 2, 22, Math.PI, 0); g.fill(); }
    } else if (theme === 'desert') {
      g.fillStyle = 'rgba(120,60,20,0.18)';
      for (let yy = y1 + 50; yy < Math.min(y2, y1 + 700); yy += 60) g.fillRect(x1, yy, x2 - x1, 6);
    }
    g.restore();
    // Oberkante hervorheben
    g.strokeStyle = th.top; g.lineWidth = 6; g.lineJoin = 'round';
    g.beginPath();
    for (let i = 0; i < poly.length; i++) {
      const a = poly[i], b = poly[(i + 1) % poly.length];
      const dx = b[0] - a[0], dy = b[1] - a[1];
      if (dx > 0 && Math.abs(dy) < dx * 1.5) { g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); }
    }
    g.stroke();
  }
  function drawWorld(g, snap, now) {
    const m = S.curMap, th = bg.th;
    if (m.theme === 'train') {      // Schienen
      g.fillStyle = '#3f3a36'; g.fillRect(m.bounds[0], 905, m.bounds[1] - m.bounds[0], 6);
      g.fillStyle = '#6b5d52'; for (let x = m.bounds[0]; x < m.bounds[1]; x += 40) g.fillRect(x, 910, 22, 8);
    }
    for (const poly of m.solid) drawSolid(g, poly, th, m.theme);
    for (const [x1, x2, y] of m.soft) {
      g.fillStyle = th.soft; rr(g, x1, y, x2 - x1, 12, 4); g.fill();
      g.fillStyle = 'rgba(0,0,0,0.25)'; for (let x = x1 + 24; x < x2; x += 30) g.fillRect(x, y, 2, 12);
      g.fillStyle = 'rgba(255,255,255,0.25)'; g.fillRect(x1 + 3, y, x2 - x1 - 6, 3);
    }
    (m.movers || []).forEach((mv, i) => {
      const off = (snap.m && snap.m[i]) || [0, 0];
      const poly = moverPoly(mv, off);
      g.fillStyle = '#facc15'; polyPath(g, poly); g.fill();
      g.strokeStyle = '#1f2937'; g.lineWidth = 3; g.stroke();
      g.fillStyle = '#1f2937';
      const xs = poly.map((q) => q[0]);
      for (let x = Math.min(...xs) + 6; x < Math.max(...xs) - 6; x += 22) g.fillRect(x, poly[0][1] + 4, 10, 8);
    });
    // Checkpoints
    m.checkpoints.forEach(([x, y], i) => {
      if (i === 0) return;
      const gy = groundBelow(x, y - 40);
      g.fillStyle = '#e5e7eb'; g.fillRect(x - 2, gy - 70, 4, 70);
      const wave = Math.sin(now * 0.006 + i) * 4;
      g.fillStyle = '#ef4444'; g.beginPath(); g.moveTo(x + 2, gy - 70); g.lineTo(x + 34, gy - 62 + wave); g.lineTo(x + 2, gy - 52); g.closePath(); g.fill();
    });
    // Kisten
    m.crates.forEach(([x, y], i) => {
      const c = snap.c[i];
      if (!c || !c[0]) return;
      const bob = Math.sin(now * 0.005 + i) * 3;
      g.save(); g.translate(x, y + bob);
      g.fillStyle = 'rgba(255,230,120,0.25)'; g.beginPath(); g.arc(0, 0, 30, 0, Math.PI * 2); g.fill();
      g.fillStyle = '#b7791f'; rr(g, -17, -17, 34, 34, 4); g.fill();
      g.strokeStyle = '#7b4a12'; g.lineWidth = 3; g.strokeRect(-17, -17, 34, 34);
      g.beginPath(); g.moveTo(-17, -17); g.lineTo(17, 17); g.moveTo(17, -17); g.lineTo(-17, 17); g.stroke();
      g.fillStyle = '#fff'; g.font = 'bold 18px sans-serif'; g.textAlign = 'center'; g.fillText('?', 0, 7);
      g.restore();
    });
    drawVehicle(g, m, snap, now);
  }
  function vehicleOffset(m, snap) {      // Fluchtfahrzeug fährt/fliegt davon
    if (snap.ph !== 'finish') return [0, 0];
    const t = clamp(1 - snap.pt / 240 - 0.15, 0, 1);
    return m.vehicle === 'heli' ? [t * t * 300, -t * t * 600] : [t * t * 900, 0];
  }
  function drawVehicle(g, m, snap, now) {
    const gl = m.goal;
    const cx = gl.x + gl.w / 2, cy = gl.y + gl.h / 2, [dx, dy] = vehicleOffset(m, snap);
    g.save(); g.translate(cx + dx, cy + dy);
    // Zielmarkierung
    if (snap.ph !== 'finish') {
      g.globalAlpha = 0.3 + 0.15 * Math.sin(now * 0.008);
      g.fillStyle = '#5ee07f'; rr(g, -gl.w / 2, -gl.h / 2, gl.w, gl.h, 12); g.fill();
      g.globalAlpha = 1;
      g.fillStyle = '#fff'; g.font = '400 22px Impact, sans-serif'; g.textAlign = 'center'; g.fillText('FLUCHT!', 0, -gl.h / 2 - 50);
    }
    if (m.vehicle === 'heli') {
      g.fillStyle = '#1e40af'; rr(g, -50, -30, 90, 46, 20); g.fill();
      g.fillStyle = '#93c5fd'; rr(g, 10, -24, 26, 22, 8); g.fill();
      g.fillStyle = '#1e3a8a'; g.fillRect(-110, -18, 64, 10); g.fillRect(-116, -34, 10, 26);
      g.strokeStyle = '#111'; g.lineWidth = 4; g.beginPath(); g.moveTo(-40, 26); g.lineTo(40, 26); g.moveTo(-30, 16); g.lineTo(-30, 26); g.moveTo(30, 16); g.lineTo(30, 26); g.stroke();
      g.fillRect(-4, -40, 8, 12);
      const rot = Math.sin(now * 0.06) * 90;
      g.fillStyle = '#111'; g.fillRect(-rot, -44, rot * 2, 5);
      g.fillRect(-120, -26 - Math.sin(now * 0.08) * 12, 6, Math.sin(now * 0.08) * 24 || 1);
    } else if (m.vehicle === 'car') {
      g.fillStyle = '#dc2626'; rr(g, -80, -18, 160, 34, 10); g.fill(); rr(g, -46, -46, 86, 32, 12); g.fill();
      g.fillStyle = '#bfdbfe'; rr(g, -38, -40, 32, 22, 4); g.fill(); rr(g, 2, -40, 32, 22, 4); g.fill();
      g.fillStyle = '#111'; g.beginPath(); g.arc(-48, 18, 15, 0, Math.PI * 2); g.arc(48, 18, 15, 0, Math.PI * 2); g.fill();
      g.fillStyle = '#9ca3af'; g.beginPath(); g.arc(-48, 18, 6, 0, Math.PI * 2); g.arc(48, 18, 6, 0, Math.PI * 2); g.fill();
      if (snap.ph === 'finish') FX.trail(cx + dx - 85, cy + 5, '#9ca3af');
    } else {
      g.fillStyle = '#065f46'; rr(g, -100, -30, 200, 50, 8); g.fill();
      g.fillStyle = '#047857'; g.fillRect(30, -70, 60, 44); g.fillStyle = '#fde68a'; g.fillRect(42, -62, 20, 16);
      g.fillStyle = '#111'; g.fillRect(-70, -64, 22, 36); g.fillRect(-76, -70, 34, 8);
      for (const wx of [-70, -20, 30, 80]) { g.beginPath(); g.arc(wx, 24, 16, 0, Math.PI * 2); g.fill(); }
      if (Math.random() < 0.3) FX.trail(cx + dx - 59, cy - 72, '#e5e7eb');
    }
    g.restore();
  }
  function drawProjectiles(g, prs, now) {
    for (const [, kind, x, y, vx, vy, fuse] of prs) {
      const a = Math.atan2(vy, vx);
      g.save(); g.translate(x, y);
      if (kind === 'bomb') {
        g.fillStyle = fuse < 30 && Math.floor(now / 80) % 2 ? '#ef4444' : '#111827';
        g.beginPath(); g.arc(0, 0, 11, 0, Math.PI * 2); g.fill();
        g.fillStyle = '#fbbf24'; g.beginPath(); g.arc(6, -11, 3, 0, Math.PI * 2); g.fill();
      } else {
        g.rotate(a);
        if (kind === 'rocket') {
          g.fillStyle = '#e5e7eb'; rr(g, -14, -5, 26, 10, 4); g.fill(); g.fillStyle = '#dc2626'; g.beginPath(); g.moveTo(12, -5); g.lineTo(20, 0); g.lineTo(12, 5); g.fill();
          g.fillStyle = '#fb923c'; g.beginPath(); g.moveTo(-14, -4); g.lineTo(-24 - Math.random() * 8, 0); g.lineTo(-14, 4); g.fill();
          FX.trail(x - Math.cos(a) * 20, y - Math.sin(a) * 20, '#9ca3af');
        } else if (kind === 'slug') {
          g.fillStyle = 'rgba(255,255,255,0.5)'; g.fillRect(-60, -1.5, 60, 3); g.fillStyle = '#fff'; g.fillRect(-6, -2.5, 12, 5);
        } else {
          g.fillStyle = 'rgba(255,214,90,0.5)'; g.fillRect(-20, -2, 18, 4); g.fillStyle = '#fff3b0'; rr(g, -4, -3, 10, 6, 3); g.fill();
        }
      }
      g.restore();
    }
  }
  function drawNames(g, players, toScreen) {
    g.font = '700 13px "Segoe UI", system-ui, sans-serif'; g.textAlign = 'center';
    for (const p of players) {
      if (p[8] & 32) continue;
      const info = S.roster[p[0]];
      if (!info) continue;
      const s = toScreen(p[1], p[2] - 72);
      if (s.x < -50 || s.x > W + 50 || s.y < -30 || s.y > H + 30) continue;
      const me = S.ids.includes(p[0]);
      const tw = g.measureText(info.name).width + 10;
      g.fillStyle = 'rgba(0,0,0,0.55)'; g.fillRect(s.x - tw / 2, s.y - 13, tw, 17);
      g.fillStyle = me ? '#ffcf33' : '#fff'; g.fillText(info.name, s.x, s.y);
    }
  }

  /* Kamera: alle Fahrer im Bild, eigene Figuren haben Vorrang */
  function updateCamera(players, dt, snap) {
    const base = Math.min(W / 1600, H / 900);
    if (snap && snap.ph === 'finish') {       // Siegerfahrt: Kamera aufs Fluchtfahrzeug
      const gl = S.curMap.goal, k = 1 - Math.exp(-dt * 2.5);
      cam.x = lerp(cam.x, gl.x + gl.w / 2, k); cam.y = lerp(cam.y, gl.y + gl.h / 2 - 60, k); cam.z = lerp(cam.z, 1, k);
      cam.shake *= Math.pow(0.0009, dt);
      return base * cam.z;
    }
    let x1 = Infinity, x2 = -Infinity, y1 = Infinity, y2 = -Infinity;
    const mine = players.filter((p) => S.ids.includes(p[0]) && !(p[8] & 32));
    const others = players.filter((p) => !(p[8] & 32));
    const use = (list) => { for (const p of list) { x1 = Math.min(x1, p[1]); x2 = Math.max(x2, p[1]); y1 = Math.min(y1, p[2] - 80); y2 = Math.max(y2, p[2] + 40); } };
    use(others);
    const maxW = W / (base * 0.5) - 300;
    if (x2 - x1 > maxW && mine.length) { x1 = Infinity; x2 = -Infinity; y1 = Infinity; y2 = -Infinity; use(mine); }
    if (x1 === Infinity) { const st = S.curMap.start[0]; x1 = st[0] - 300; x2 = st[0] + 300; y1 = st[1] - 200; y2 = st[1] + 100; }
    const pad = 260;
    const bw = x2 - x1 + pad * 2, bh = y2 - y1 + pad * 2;
    const tz = clamp(Math.min(W / (bw * base), H / (bh * base)), 0.5, 1.15);
    const tx = (x1 + x2) / 2, ty = (y1 + y2) / 2;
    if (!cam.init) { cam.x = tx; cam.y = ty; cam.z = tz; cam.init = true; }
    const k = 1 - Math.exp(-dt * 3.5);
    cam.x = lerp(cam.x, tx, k); cam.y = lerp(cam.y, ty, k); cam.z = lerp(cam.z, tz, k * 0.7);
    cam.shake *= Math.pow(0.0009, dt);
    if (cam.shake < 0.3) cam.shake = 0;
    return base * cam.z;
  }

  function posOf(id) {
    const L = S.snaps;
    if (!L.length) return null;
    const p = L[L.length - 1].p.find((q) => q[0] === id);
    return p ? [p[1], p[2]] : null;
  }
  function renderState(now) {
    const L = S.snaps;
    if (!L.length) return null;
    const last = L[L.length - 1];
    const rt = last.t + Math.min(4, (now - last.recv) / TICK_MS) - INTERP;
    let a = last, b = last;
    if (rt < last.t) for (let i = L.length - 1; i > 0; i--) if (L[i - 1].t <= rt) { a = L[i - 1]; b = L[i]; break; }
    const k = b.t > a.t ? clamp((rt - a.t) / (b.t - a.t), 0, 1) : 1;
    const prev = {};
    for (const p of a.p) prev[p[0]] = p;
    const players = b.p.map((p) => {
      const q = prev[p[0]];
      if (!q || Math.abs(q[1] - p[1]) > 200 || Math.abs(q[2] - p[2]) > 200) return p;
      const o = p.slice();
      o[1] = lerp(q[1], p[1], k); o[2] = lerp(q[2], p[2], k);
      let da = p[3] - q[3]; da = Math.atan2(Math.sin(da), Math.cos(da)); o[3] = q[3] + da * k;
      return o;
    });
    return { players, snap: b, last };
  }

  let lastFrame = performance.now();
  function frame(now) {
    requestAnimationFrame(frame);
    const dt = Math.min(0.1, (now - lastFrame) / 1000);
    lastFrame = now;
    lastPad = padBits();
    sendInput();
    if (S.screen !== 'game') return;
    if (S.results && !$('results').classList.contains('hidden')) $('res-auto').textContent = 'Lobby in ' + Math.max(0, Math.ceil((S.resultsUntil - now) / 1000)) + ' s';
    const rs = renderState(now);
    if (!rs) return;
    if (!bg || bg.map !== rs.snap.map) { S.curMap = S.cfg.maps[rs.snap.map]; buildBackground(rs.snap.map); }
    FX.step();
    const scale = updateCamera(rs.players, dt, rs.snap);
    const sx = (Math.random() - 0.5) * cam.shake, sy = (Math.random() - 0.5) * cam.shake;
    const toScreen = (x, y) => ({ x: (x - cam.x) * scale + W / 2 + sx, y: (y - cam.y) * scale + H / 2 + sy });
    const g = ctx;
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, cv.width, cv.height);
    const ps = bg.ps;
    $('para').style.transform = 'translate3d(' + Math.round(W / 2 - (1200 + (cam.x - 2000) * 0.12) * ps) + 'px,' +
      Math.round(H - 900 * ps - (cam.y - 600) * 0.12 * ps) + 'px,0)';
    g.setTransform(DPR * scale, 0, 0, DPR * scale, DPR * (W / 2 - cam.x * scale + sx), DPR * (H / 2 - cam.y * scale + sy));
    drawWorld(g, rs.snap, now);
    drawProjectiles(g, rs.last.pr, now);
    if (rs.snap.ph === 'finish' && S.leaving && S.leaving.id) {   // Sieger fährt mit
      const w = rs.players.find((p) => p[0] === S.leaving.id), m = S.curMap;
      if (w) {
        const [dx, dy] = vehicleOffset(m, rs.snap), gl = m.goal;
        w[1] = gl.x + gl.w / 2 + dx + (m.vehicle === 'heli' ? 0 : 10);
        w[2] = gl.y + gl.h / 2 + dy + (m.vehicle === 'heli' ? 62 : -40);
        w[3] = m.vehicle === 'heli' ? Math.sin(now * 0.006) * 0.25 : 0; w[10] = 0; w[11] = 0;
      }
    }
    for (const p of rs.players) if (!S.ids.includes(p[0])) drawRunner(g, p, now);
    for (const p of rs.players) if (S.ids.includes(p[0])) drawRunner(g, p, now);
    FX.draw(g);
    g.setTransform(DPR, 0, 0, DPR, 0, 0);
    drawNames(g, rs.players, toScreen);
  }

  bindUi();
  resize();
  connect();
  requestAnimationFrame(frame);
  window.FF = { S, cam, FX };
})();
