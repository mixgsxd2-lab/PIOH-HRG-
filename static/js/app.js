/* PIOH-HRG · utilitários de frontend (sem escrita direta no banco: tudo via Flask) */
(() => {
const P = window.PIOH = window.PIOH || {};
const csrf = () => document.querySelector('meta[name=csrf-token]')?.content || '';
const $ = (s, el = document) => el.querySelector(s);
P.$ = $; P.$$ = (s, el = document) => [...el.querySelectorAll(s)];
P.esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

P.api = async (url, {method = 'GET', json, form} = {}) => {
  const opt = {method, headers: {'X-CSRFToken': csrf(), 'Accept': 'application/json'}, credentials: 'same-origin'};
  if (json !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(json); }
  if (form) opt.body = form;
  let r;
  try { r = await fetch(url, opt); } catch { throw new Error('Sem conexão com o servidor. Tentando novamente…'); }
  if (r.status === 401) { location.href = '/login?next=' + encodeURIComponent(location.pathname); throw new Error('Sessão expirada'); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || ('Erro ' + r.status));
  return data;
};

P.toast = (msg, err) => {
  const t = $('#toast'); if (!t) return;
  /* com uma janela modal aberta o aviso precisa estar dentro dela para não ficar escondido atrás */
  const dlg = [...document.querySelectorAll('dialog[open]')].pop() || document.body;
  if (t.parentElement !== dlg) dlg.appendChild(t);
  t.textContent = msg; t.className = 'toast show' + (err ? ' err' : '');
  clearTimeout(t._h); t._h = setTimeout(() => t.className = 'toast', 4200);
};

/* Diálogo de justificativa (mín. N caracteres) */
P.ask = (title, {min = 0, placeholder = '', label = 'Justificativa', ok = 'Confirmar', danger = false} = {}) => new Promise(res => {
  const d = document.createElement('dialog');
  d.innerHTML = `<h2>${P.esc(title)}</h2>${label ? `<label>${P.esc(label)}${min ? ` (mín. ${min} caracteres)` : ''}</label>
    <textarea placeholder="${P.esc(placeholder)}"></textarea><small class="cnt mut"></small>` : ''}
    <div class="dlg-actions"><button class="btn" data-x>Voltar</button><button class="btn ${danger ? 'danger' : 'pri'}" data-ok>${P.esc(ok)}</button></div>`;
  document.body.appendChild(d);
  const ta = $('textarea', d), btn = $('[data-ok]', d), cnt = $('.cnt', d);
  const upd = () => { if (!ta) return; const n = ta.value.trim().length; btn.disabled = n < min; cnt.textContent = min ? `${n}/${min}` : ''; };
  ta && ta.addEventListener('input', upd); upd();
  const done = v => { d.close(); d.remove(); res(v); };
  $('[data-x]', d).onclick = () => done(null);
  btn.onclick = () => done(ta ? ta.value.trim() : true);
  d.addEventListener('cancel', e => { e.preventDefault(); done(null); });
  d.showModal(); ta && ta.focus();
});

/* Alerta sonoro (WebAudio, sem arquivos) */
let actx;
P.beep = (times = 2, freq = 880) => {
  try {
    actx = actx || new (window.AudioContext || window.webkitAudioContext)();
    for (let i = 0; i < times; i++) {
      const o = actx.createOscillator(), g = actx.createGain(), t = actx.currentTime + i * 0.28;
      o.frequency.value = freq; o.type = 'sine'; o.connect(g); g.connect(actx.destination);
      g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.25, t + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.22);
      o.start(t); o.stop(t + 0.24);
    }
  } catch {}
};
document.addEventListener('click', () => { try { actx = actx || new (window.AudioContext || window.webkitAudioContext)(); actx.resume(); } catch {} }, {once: true});

/* Cronômetros SLA: elementos com data-deadline (epoch s) e opcional data-stop (epoch s) */
P.fmtLeft = s => { const a = Math.abs(s), m = Math.floor(a / 60), ss = Math.floor(a % 60);
  return (s < 0 ? '-' : '') + (m >= 60 ? Math.floor(m / 60) + 'h' + String(m % 60).padStart(2, '0') : m) + ':' + String(ss).padStart(2, '0'); };
P.tick = () => {
  const now = Date.now() / 1000;
  P.$$('[data-deadline]').forEach(el => {
    const stop = +el.dataset.stop || 0, left = +el.dataset.deadline - (stop || now);
    el.textContent = stop ? (left >= 0 ? 'No prazo' : 'Fora do SLA') : P.fmtLeft(left);
    el.classList.toggle('late', left < 0); el.classList.toggle('warn', left >= 0 && left < 180 && !stop);
    const card = el.closest('.req'); if (card) card.classList.toggle('late', left < 0 && !stop);
  });
  P.$$('[data-since]').forEach(el => { el.textContent = P.fmtLeft(now - +el.dataset.since); });
};
setInterval(() => P.tick(), 1000);
document.addEventListener('DOMContentLoaded', () => P.tick());

/* Tempo real: Supabase Realtime (somente leitura de rt_events) com fallback por polling */
P.onEvent = fn => window.addEventListener('pioh:event', e => fn(e.detail || {}));
const fire = d => window.dispatchEvent(new CustomEvent('pioh:event', {detail: d}));
const live = s => { const l = $('#live'); if (l) l.className = 'live ' + s; };
let lastId = null, pollT = null;
const poll = async () => {
  try { const r = await P.api('/api/eventos'); if (lastId !== null && r.last !== lastId) fire({kind: 'poll'}); lastId = r.last; live(P._rt ? 'on' : 'poll'); }
  catch { live(''); }
  clearTimeout(pollT); pollT = setTimeout(poll, P._rt ? 60000 : 15000);
};
P.startLive = () => {
  poll();
  if (P.sbUrl && P.sbKey) {
    const s = document.createElement('script');
    s.src = 'https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2.45.4/dist/umd/supabase.min.js';
    s.onload = () => {
      const sb = window.supabase.createClient(P.sbUrl, P.sbKey, {auth: {persistSession: false}});
      sb.channel('pioh-rt').on('postgres_changes', {event: 'INSERT', schema: 'public', table: 'rt_events'}, p => fire(p.new))
        .subscribe(st => { P._rt = st === 'SUBSCRIBED'; live(P._rt ? 'on' : 'poll'); });
    };
    document.head.appendChild(s);
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) { fire({kind: 'visible'}); poll(); } });
  window.addEventListener('online', () => { fire({kind: 'online'}); poll(); });
};

/* Busca de ambiente com autocomplete */
P.envPicker = (input, onPick, {beds = false} = {}) => {
  const wrap = input.parentElement; wrap.classList.add('ac');
  const list = document.createElement('div'); list.className = 'ac-list'; wrap.appendChild(list);
  let t, items = [], sel = -1;
  const render = () => { list.innerHTML = items.map((e, i) => `<div data-i="${i}" class="${i === sel ? 'sel' : ''}"><strong>${P.esc(e.code)}</strong>
     <small>${P.esc(e.sector)}</small><span class="b ${e.bed_status}" style="margin-left:auto">${e.is_bed ? P.esc(e.bed_status.replace('_', ' ')) : 'área'}</span></div>`).join('')
     || '<div class="mut">Nenhum ambiente</div>'; list.classList.add('show'); };
  const pick = i => { const e = items[i]; if (!e) return; input.value = e.code; list.classList.remove('show'); onPick(e); };
  input.addEventListener('input', () => { clearTimeout(t); t = setTimeout(async () => {
    if (input.value.trim().length < 1) { list.classList.remove('show'); return; }
    try { items = await P.api('/api/ambientes?q=' + encodeURIComponent(input.value) + (beds ? '&beds=1' : '')); sel = -1; render(); } catch (e) { P.toast(e.message, 1); }
  }, 220); });
  input.addEventListener('keydown', e => {
    if (!list.classList.contains('show')) return;
    if (e.key === 'ArrowDown') { sel = Math.min(sel + 1, items.length - 1); render(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { sel = Math.max(sel - 1, 0); render(); e.preventDefault(); }
    else if (e.key === 'Enter') { e.preventDefault(); pick(sel < 0 ? 0 : sel); }
  });
  list.addEventListener('mousedown', e => { const d = e.target.closest('[data-i]'); if (d) pick(+d.dataset.i); });
  input.addEventListener('blur', () => setTimeout(() => list.classList.remove('show'), 150));
  /* aceita o texto digitado sem clicar na sugestão: código exato ou sugestão única */
  input.resolveEnv = async () => {
    const q = input.value.trim(); if (!q) return null;
    const norm = v => v.toLowerCase().replace(/\s+/g, ' ').trim();
    try { items = await P.api('/api/ambientes?q=' + encodeURIComponent(q) + (beds ? '&beds=1' : '')); } catch (e) { return null; }
    const i = items.length === 1 ? 0 : items.findIndex(e => norm(e.code) === norm(q));
    if (i < 0) return null; pick(i); return items[i];
  };
};

/* Compressão de imagem no cliente (reduz upload e memória do servidor) */
P.compress = (file, max = 1280, q = 0.75) => new Promise((res) => {
  if (!file.type.startsWith('image/')) return res(file);
  const img = new Image(), url = URL.createObjectURL(file);
  img.onload = () => {
    const k = Math.min(1, max / Math.max(img.width, img.height)), c = document.createElement('canvas');
    c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height); URL.revokeObjectURL(url);
    c.toBlob(b => res(b || file), 'image/jpeg', q);
  };
  img.onerror = () => { URL.revokeObjectURL(url); res(file); };
  img.src = url;
});
P.upload = async (url, file, extra = {}) => {
  const fd = new FormData(); fd.append('file', await P.compress(file), 'foto.jpg');
  Object.entries(extra).forEach(([k, v]) => fd.append(k, v));
  return P.api(url, {method: 'POST', form: fd});
};

/* Leitura de QR Code pela câmera: BarcodeDetector nativo, com fallback jsQR */
P.scanQR = async (video, onText) => {
  const stream = await navigator.mediaDevices.getUserMedia({video: {facingMode: 'environment'}});
  video.srcObject = stream; video.style.display = 'block'; await video.play();
  let det = null;
  if ('BarcodeDetector' in window) det = new BarcodeDetector({formats: ['qr_code']});
  else await new Promise(r => { const s = document.createElement('script'); s.src = 'https://cdn.jsdelivr.net/npm/jsqr@1.4.0/dist/jsQR.min.js'; s.onload = r; document.head.appendChild(s); });
  const c = document.createElement('canvas'), ctx = c.getContext('2d', {willReadFrequently: true});
  let stop = false;
  const stopAll = () => { stop = true; stream.getTracks().forEach(t => t.stop()); video.style.display = 'none'; };
  const loop = async () => {
    if (stop) return;
    try {
      let txt = null;
      if (det) { const r = await det.detect(video); txt = r[0]?.rawValue; }
      else if (video.videoWidth) { c.width = video.videoWidth; c.height = video.videoHeight; ctx.drawImage(video, 0, 0);
        const d = ctx.getImageData(0, 0, c.width, c.height); txt = window.jsQR(d.data, c.width, c.height)?.data; }
      if (txt) { stopAll(); onText(txt); return; }
    } catch {}
    setTimeout(loop, 250);
  };
  loop();
  return stopAll;
};

/* Tema claro/escuro/sistema (cookie, sem flash: aplicado no <head>) */
const root = document.documentElement, mq = matchMedia('(prefers-color-scheme: light)');
P.css = n => getComputedStyle(root).getPropertyValue(n).trim();
const applyTheme = pref => {
  root.dataset.themePref = pref;
  root.dataset.theme = pref === 'system' ? (mq.matches ? 'light' : 'dark') : pref;
  P.$$('[data-theme-set]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.themeSet === pref)));
  window.dispatchEvent(new CustomEvent('pioh:theme', {detail: root.dataset.theme}));
};
mq.addEventListener && mq.addEventListener('change', () => root.dataset.themePref === 'system' && applyTheme('system'));
document.addEventListener('click', e => {
  const b = e.target.closest('[data-theme-set]'); if (!b) return;
  document.cookie = 'pioh_theme=' + b.dataset.themeSet + ';path=/;max-age=31536000;samesite=lax';
  applyTheme(b.dataset.themeSet);
});
document.addEventListener('click', e => {
  if (!e.target.closest('[data-theme-toggle]')) return;
  const next = root.dataset.theme === 'dark' ? 'light' : 'dark';
  document.cookie = 'pioh_theme=' + next + ';path=/;max-age=31536000;samesite=lax';
  applyTheme(next);
});
document.addEventListener('DOMContentLoaded', () => {
  P.$$('[data-theme-set]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.themeSet === root.dataset.themePref)));
  const nm = $('#navmin');
  if (nm) nm.onclick = () => { const m = root.classList.toggle('nav-min'); try { localStorage.pioh_nav = m ? 'min' : ''; } catch {} };
});

/* Confirmação para formulários com data-confirm / justificativa data-reason-min */
document.addEventListener('submit', async e => {
  const f = e.target;
  if (f.dataset.reasonMin && !f._ok) {
    e.preventDefault();
    const v = await P.ask(f.dataset.title || 'Justificativa', {min: +f.dataset.reasonMin, danger: true});
    if (v === null) return;
    let h = f.querySelector('input[name=reason]'); if (!h) { h = document.createElement('input'); h.type = 'hidden'; h.name = 'reason'; f.appendChild(h); }
    h.value = v; f._ok = true; f.requestSubmit ? f.requestSubmit() : f.submit();
  } else if (f.dataset.confirm && !f._ok) {
    e.preventDefault();
    if (await P.ask(f.dataset.confirm, {label: '', ok: 'Confirmar'})) { f._ok = true; f.requestSubmit ? f.requestSubmit() : f.submit(); }
  }
});
})();
