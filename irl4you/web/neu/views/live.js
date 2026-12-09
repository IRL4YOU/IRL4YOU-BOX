/* Ansicht „Live“: Sendung starten und beenden, Zustand, Leitungen, Kameras, Meldungen, Vorschau, Chat. */
(() => {
  'use strict';
  const { h, ico, fmt, dur, api, App, poll, ask, toast, run, badge, btn, alertBox, card, row, list, sw, pageHead, view, $, kv, prog, disclosure, note } = Neu;
  const store = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); v === null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch (e) { /* privat */ } return null; };
  /* Nur neu zeichnen, wenn sich der Inhalt wirklich geändert hat (sonst flackern Karten bei jeder Abfrage, und Knöpfe werden mitten im Klick ausgetauscht) */
  /* Vergleichswert eines Aufbaus: Schalter und Felder bekommen bei jedem Aufbau eine neue zufällige Kennung; ohne sie zu ignorieren wäre jeder Aufbau "neu" und die Karte flackert */
  const sigOf = nodes => [].concat(nodes).flat(3).filter(Boolean).map(n => n.outerHTML !== undefined ? n.outerHTML : n.textContent).join('').replace(/\b(id|for|aria-labelledby|aria-controls|aria-describedby)="(sw|f|r)[a-z0-9]{6}"/g, '$1="#"');
  /* Zeilen mit laufenden Zahlen (Leitungen, Kameras): ändert sich nur der Text, wird er an Ort und Stelle nachgetragen; nur bei anderem Aufbau wird neu gebaut. Die Zeilen haben keine Knöpfe mit eigener Logik. */
  const skelOf = nodes => [].concat(nodes).flat(3).filter(Boolean).map(n => n.outerHTML !== undefined ? n.outerHTML.replace(/>[^<]+</g, '><') : '').join('').replace(/\b(id|for|aria-labelledby|aria-controls|aria-describedby)="(sw|f|r)[a-z0-9]{6}"/g, '$1="#"');
  const patchText = (o, n) => { const oc = o.childNodes, nc = n.childNodes; for (let i = 0; i < nc.length && i < oc.length; i++) { if (nc[i].nodeType === 3) { if (oc[i].nodeValue !== nc[i].nodeValue) oc[i].nodeValue = nc[i].nodeValue; } else if (nc[i].nodeType === 1) patchText(oc[i], nc[i]); } };
  const setLive = (box, nodes) => { const flat = [].concat(nodes).flat(3).filter(Boolean), sk = skelOf(flat); if (box.__sk === sk && box.childNodes.length === flat.length) { flat.forEach((n, i) => patchText(box.childNodes[i], n)); return; } box.__sk = sk; box.__sg = ''; box.replaceChildren(...flat); };
  const setIf = (box, nodes) => { const flat = [].concat(nodes).flat(3).filter(Boolean); const sg = sigOf(flat); if (box.__sg === sg) return; box.__sg = sg; box.replaceChildren(...flat); };
  const LABEL = { starting: 'Startet …', restarting: 'Verbindung wird neu aufgebaut …', stopping: 'Wird beendet …', refused: 'Nicht gestartet' };

  view('live', sec => {
    const hero = h('div', { class: 'card__body' });
    const heroCard = h('section', { class: 'card' }, hero);
    const pending = h('div'), alerts = h('div', { class: 'stack', style: '--gap:var(--space-3)' }); alerts.hidden = true;                  // Meldungen stehen ganz oben, über der Überschrift
    const kpi = h('div', { class: 'kpis' });
    const linesBody = h('div', { class: 'card__body', data: { flush: '' }, style: 'padding-top:var(--space-3)' });
    const camsBody = h('div', { class: 'card__body', data: { flush: '' }, style: 'padding-top:var(--space-3)' });

    /* ---------- Vorschau ----------
       Wie in der bisherigen Oberfläche: Video (MP4 über MediaSource, rund 1,7 Mbit/s), sonst Einzelbilder (MJPEG). Ohne Haken „immer anzeigen“ endet sie nach 10 Minuten. */
    const WHY = { off: 'Die Vorschau gibt es nur, während die Box sendet.', busy: 'Es laufen schon so viele Vorschauen, wie die Box zugleich zeigen kann.', 'kein-bild': 'Es kommt kein Bild. Läuft die Sendung?',
      extern: 'Die Vorschau ist von außen nicht freigegeben. Sie lässt sich mit dem Zahnrad in dieser Karte erlauben.', missing: 'Die Vorschau ist auf dieser Box nicht verfügbar.' };
    WHY.gst = WHY.root = WHY.capture = WHY.missing;
    let prevOn = false, prevTimer = 0, prevGen = 0, prevAbort = null, prevUrl = '', prevKeep = 0, prevDog = 0, prevMode = '', prevPoll = 0;
    const prevMsg = h('div', { class: 'preview__msg' }, ico('eye', 'lg'), h('span', null, 'Die Vorschau startet auf Knopfdruck'));
    const prevImg = h('img', { alt: 'Vorschau der Sendung', hidden: true });
    const prevVid = h('video', { muted: '', playsinline: '', autoplay: '', hidden: true, 'aria-label': 'Vorschau des Sendebilds' });
    const prevBtn = btn('Start', { size: 'sm', ico: 'play' });
    const prevBox = h('div', { class: 'preview' }, prevVid, prevImg, prevMsg);
    document.head.append(h('style', { text: '.preview video { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; background: black; }' }));
    const always = () => store('pb_prev_always') === '1';
    function closeVideo() {
      clearInterval(prevKeep); clearTimeout(prevDog);
      if (prevAbort) { try { prevAbort.abort(); } catch (e) { /* nichts */ } prevAbort = null; }
      try { prevVid.pause(); } catch (e) { /* nichts */ }
      prevVid.removeAttribute('src'); try { prevVid.srcObject = null; } catch (e) { /* nichts */ } try { prevVid.load(); } catch (e) { /* nichts */ }
      if (prevUrl) { try { URL.revokeObjectURL(prevUrl); } catch (e) { /* nichts */ } prevUrl = ''; }
      prevVid.hidden = true;
    }
    function prevHalt() { prevOn = false; prevGen++; clearTimeout(prevTimer); clearInterval(prevPoll); prevMode = ''; closeVideo(); prevImg.removeAttribute('src'); prevImg.hidden = true; }
    function prevStop(text, more) {
      prevHalt(); prevMsg.hidden = false;
      prevMsg.replaceChildren(ico('eye', 'lg'), h('span', null, text || 'Die Vorschau startet auf Knopfdruck')); prevBtn.replaceChildren(ico('play', 'sm'), more ? 'Weiter ansehen' : 'Start');
    }
    async function prevEnded(why0) {
      if (!prevOn) return; const my = prevGen; let why = why0 || 'kein-bild';
      if (!why0) { try { const st = await api('GET', '/api/preview'); if (!st.available) why = st.why; } catch (e) { why = 'missing'; } }
      if (my !== prevGen || !prevOn) return; prevStop(WHY[why] || WHY['kein-bild']);
    }
    prevImg.addEventListener('error', () => prevEnded());
    const MSC = window.ManagedMediaSource || window.MediaSource;
    const canMse = () => !!(MSC && typeof MSC.isTypeSupported === 'function' && MSC.isTypeSupported('video/mp4; codecs="avc1.4d401f"') && window.fetch && window.ReadableStream && window.AbortController);
    const u32 = (b, i) => ((b[i] << 24) | (b[i + 1] << 16) | (b[i + 2] << 8) | b[i + 3]) >>> 0;
    const join = (a, b) => { const o = new Uint8Array(a.length + b.length); o.set(a, 0); o.set(b, a.length); return o; };
    const codecOf = moov => { for (let i = 0; i + 8 < moov.length; i++) if (moov[i] === 0x61 && moov[i + 1] === 0x76 && moov[i + 2] === 0x63 && moov[i + 3] === 0x43) { const x = n => ('0' + n.toString(16)).slice(-2); return 'avc1.' + x(moov[i + 5]) + x(moov[i + 6]) + x(moov[i + 7]); } return 'avc1.4d401f'; };
    const query = () => '&fps=30&w=640' + (always() ? '&long=1' : '') + '&t=' + Date.now();
    function playMjpeg() { prevMode = 'mjpeg'; closeVideo(); prevVid.hidden = true; prevImg.hidden = false; prevImg.src = '/api/preview/stream?fmt=mjpeg' + query(); }
    async function playMp4(my) {
      prevMode = 'mp4'; prevImg.hidden = true; prevVid.hidden = false;
      const ctl = new AbortController(); prevAbort = ctl; const ms = new MSC(); let sb = null, moof = null, got = false, buf = new Uint8Array(0); const init = [], queue = [];
      prevVid.muted = true; prevVid.playsInline = true; prevVid.disableRemotePlayback = true;
      if (window.ManagedMediaSource && MSC === window.ManagedMediaSource) prevVid.srcObject = ms; else { prevUrl = URL.createObjectURL(ms); prevVid.src = prevUrl; }
      await new Promise((ok, no) => { ms.addEventListener('sourceopen', ok, { once: true }); setTimeout(() => no(new Error('sourceopen')), 4000); });
      if (my !== prevGen) return;
      const res = await fetch('/api/preview/stream?fmt=mp4' + query(), { signal: ctl.signal, cache: 'no-store' });
      if (!res.ok || !res.body) { const j = await res.json().catch(() => ({})); const e = new Error(j.error || 'http'); e.why = j.error; throw e; }
      const pump = () => { if (!sb || sb.updating || !queue.length) return; try { sb.appendBuffer(queue.shift()); } catch (e) { ctl.abort(); } };
      prevKeep = setInterval(() => {                                       // nah am Live-Rand bleiben, alten Puffer abräumen
        try {
          if (prevVid.buffered.length) {
            const end = prevVid.buffered.end(prevVid.buffered.length - 1);
            if (end - prevVid.currentTime > 0.8) prevVid.currentTime = end - 0.2;
            if (prevVid.paused && got) prevVid.play().catch(() => { });
            if (sb && !sb.updating) { const s0 = prevVid.buffered.start(0); if (prevVid.currentTime - s0 > 8) sb.remove(s0, prevVid.currentTime - 4); }
          }
        } catch (e) { /* nichts */ }
      }, 500);
      prevDog = setTimeout(() => { if (my === prevGen && prevOn && prevMode === 'mp4' && !(prevVid.currentTime > 0)) { closeVideo(); playMjpeg(); } }, 8000);
      prevVid.addEventListener('error', () => { if (my === prevGen && prevOn && prevMode === 'mp4') { closeVideo(); playMjpeg(); } }, { once: true });
      const reader = res.body.getReader();
      for (;;) {
        const r = await reader.read(); if (r.done) break; if (my !== prevGen) return;
        buf = join(buf, r.value);
        while (buf.length >= 8) {
          const size = u32(buf, 0); if (size < 8 || buf.length < size) break;
          const t = String.fromCharCode(buf[4], buf[5], buf[6], buf[7]), part = buf.slice(0, size); buf = buf.slice(size);
          if (t === 'ftyp' || t === 'moov') { init.push(part); if (t === 'moov') { sb = ms.addSourceBuffer('video/mp4; codecs="' + codecOf(part) + '"'); sb.addEventListener('updateend', pump); queue.push(init.reduce(join)); pump(); } }
          else if (t === 'moof') moof = part;
          else if (t === 'mdat' && moof) { queue.push(join(moof, part)); moof = null; pump(); if (!got) { got = true; prevVid.play().catch(() => { }); } }
        }
      }
    }
    async function playStream(my) {
      if (!canMse()) return playMjpeg();
      try { await playMp4(my); }
      catch (e) {
        if (my !== prevGen || !prevOn || (e && e.code === 20 && prevMode !== 'mp4')) return;
        if (e && e.why) return prevEnded(e.why);
        if (prevMode === 'mp4' && !(prevVid.currentTime > 0)) { closeVideo(); return playMjpeg(); }
        return prevEnded();
      }
      if (my === prevGen && prevOn && prevMode === 'mp4') prevEnded();
    }
    async function prevStart(auto) {
      const my = ++prevGen; clearTimeout(prevTimer);
      prevBtn.setAttribute('aria-busy', 'true');
      let st; try { st = await api('GET', '/api/preview'); } catch (e) { st = { available: false, why: 'missing' }; }
      prevBtn.removeAttribute('aria-busy'); if (my !== prevGen) return;
      if (!st.available) return prevStop(auto && (st.why === 'off' || st.why === 'kein-bild') ? '' : (WHY[st.why] || WHY.missing));
      prevOn = true; prevMsg.hidden = true; prevBtn.replaceChildren(ico('stop', 'sm'), 'Stop');
      if (st.origin === 'extern' && !auto) toast('Vorschau von außen: klein, damit der Upload für die Sendung bleibt.');
      playStream(my);
      if (!always()) prevTimer = setTimeout(() => prevStop('Die Vorschau ist nach 10 Minuten beendet.', true), Math.max(5, (st.max_seconds || 600) - 3) * 1000);
      clearInterval(prevPoll);
      prevPoll = setInterval(async () => {                                 // Sendung zu Ende: Vorschau mit Hinweis beenden
        const mine = prevGen; let st2; try { st2 = await api('GET', '/api/preview'); } catch (e) { return; }
        if (mine !== prevGen || !prevOn || st2.available || st2.why !== 'off') return; prevStop(WHY.off);
      }, 10000);
    }
    prevBtn.addEventListener('click', () => prevOn ? prevStop() : prevStart(false));
    document.addEventListener('neu:view', e => { if (e.detail !== 'live' && prevOn) prevStop(); });
    document.addEventListener('visibilitychange', () => { if (document.hidden && prevOn) prevStop(); });
    window.addEventListener('pagehide', () => { if (prevOn) prevHalt(); });

    /* ---------- Vorschau-Optionen ---------- */
    const prevOpt = h('div', { class: 'tile stack', hidden: true, style: '--gap:var(--space-1)' });
    const keepSw = sw({ checked: store('pb_prev_always') === '1', label: 'Vorschau immer anzeigen', hint: 'Startet von selbst, sobald die Box sendet, und endet nicht nach 10 Minuten. Das verbraucht Daten und Rechenleistung.', s: 'Vorschau immer anzeigen', k: 'vorschau dauerhaft automatisch', onchange: v => { store('pb_prev_always', v ? '1' : null); } });
    const extSw = sw({ label: 'Vorschau von außen erlauben', hint: 'Auch über Tailscale. Die Vorschau ist dort klein (320 Pixel, 10 Bilder pro Sekunde, etwa 0,3 Mbit/s) und für einen Zuschauer zugleich, damit der Upload für die Sendung bleibt.', s: 'Vorschau von außen erlauben', k: 'vorschau extern tailscale', onchange: (v, el) => run(el, async () => { const r = await api('POST', '/api/previewaccess', { external: v }); extSw.firstChild.checked = !!r.external; }) });
    prevOpt.append(keepSw, extSw);
    api('GET', '/api/previewaccess').then(r => { extSw.firstChild.checked = !!r.external; }).catch(() => { });
    const prevGear = btn('', { size: 'sm', variant: 'ghost', icon: true, label: 'Vorschau-Optionen', ico: 'settings', onclick: () => { prevOpt.hidden = !prevOpt.hidden; } });
    setInterval(() => { if (document.hidden || prevOn || App.view !== 'live' || store('pb_prev_always') !== '1') return; const s = App.data.send; if (s && s.active && s.state === 'running') prevStart(true); }, 10000);

    /* ---------- Bild und Ton während der Sendung ---------- */
    const liveCtl = h('div', { class: 'stack' }), liveCtlCard = card({ title: 'Bild und Ton jetzt', sub: 'Gilt sofort, ohne die Sendung neu zu starten.', body: liveCtl }); liveCtlCard.hidden = true;
    function renderLiveCtl() {
      const s = App.data.send, f = s && s.footer;
      if (!f || !f.cams || !f.cams.length) { liveCtlCard.hidden = true; return; } liveCtlCard.hidden = false;
      Neu.quick.fill(liveCtl, f);
    }

    /* ---------- Systemdetails ---------- */
    const detBox = h('div', { class: 'stack' });
    const det = disclosure('Anzeigen', detBox); det.addEventListener('toggle', () => { if (det.open) renderDet(); });
    const f1 = x => x == null || x < 0 ? '–' : (+x).toFixed(1), n0 = x => x == null || x < 0 ? '–' : String(Math.round(x));
    function renderDet() {
      if (!det.open) return; const m = App.data.metrics; if (!m) return; const d = m.details || {}, s = d.send, kids = [];
      kids.push(h('h3', { text: 'Sendung' }));
      if (!s) kids.push(h('p', { class: 'muted', style: 'font-size:var(--text-sm)', text: 'Keine Daten (die Sendung läuft nicht).' }));
      else kids.push(kv('Bitrate', `${f1(s.send_mbps)} Mbit/s (eingestellt ${f1(s.bitrate_kbps / 1000)})`), kv('Laufzeit (Ping, RTT)', `${f1(s.rtt_ms)} ms`),
        ...Object.entries(m.uplinks || {}).filter(([n, u]) => u && u.srtt != null).map(([n, u]) => kv('· ' + n, `${n0(u.srtt)} ms`)), kv('Sendepuffer', `${n0(s.snd_buf_ms)} ms (${n0(s.snd_buf_pkts)} Pakete)`), kv('Paketverlust', `${n0(s.loss_total)} (${s.loss_pct == null ? '–' : s.loss_pct.toFixed(2)} %)`), kv('Encoder-Bilder pro Sekunde', f1(s.fps)));
      const cores = (m.cpu && m.cpu.cores) || [], fr = (m.cpu && m.cpu.freq_mhz) || [], ac = d.accel || {};
      kids.push(h('h3', { text: 'Prozessor' }), ...cores.map((c, i) => h('div', null, kv(`Kern ${i}`, `${fmt(c, 0)} %${fr[i] ? ' · ' + (fr[i] >= 1000 ? (fr[i] / 1000).toFixed(1) + ' GHz' : fr[i] + ' MHz') : ''}`), prog(c))),
        ...(ac.npu ? [kv('NPU', `${ac.npu.load_pct} % · ${ac.npu.mhz} MHz`), prog(ac.npu.load_pct)] : []), ...(ac.gpu ? [kv('GPU', `${ac.gpu.load_pct} % · ${ac.gpu.mhz} MHz`), prog(ac.gpu.load_pct)] : []));
      kids.push(h('h3', { text: 'Temperaturen' }), ...((d.temps || []).map(t => kv(t.name, `${f1(t.c)} °C`))), ...((d.temps || []).length ? [] : [h('p', { class: 'muted', text: 'keine Daten' })]));
      const k = d.disk; kids.push(h('h3', { text: 'Speicher' }), ...(k ? [kv('Belegt', `${f1(k.used_gb)} GB (${f1(k.used_pct)} %)`), prog(k.used_pct), kv('Frei', `${f1(k.free_gb)} GB`), kv('Gesamt', `${f1(k.total_gb)} GB`)] : [h('p', { class: 'muted', text: 'keine Daten' })]));
      if (m.fan_pct != null) kids.push(kv('Lüfter', fmt(m.fan_pct, 0) + ' %'));
      detBox.replaceChildren(...kids);
    }

    /* ---------- Zusammenbau und Anordnung ---------- */
    /* Jede Karte hat eine feste Kennung; Reihenfolge und Ausblenden merkt sich der Browser getrennt für Computer und Handy. */
    const linkCard = (title, view, body) => h('section', { class: 'card' }, h('div', { class: 'card__head' }, h('h2', { class: 'card__title', text: title }), h('a', { class: 'btn', href: '#' + view, data: { variant: 'ghost', size: 'sm', viewLink: view }, text: 'Alle' })), body);
    const CARDS = [ /* Kennung, Titel, Inhalt, Spalte am Computer, darf ausgeblendet werden */
      ['sendung', 'Sendung starten und beenden', [heroCard, pending], 'a', false],
      ['kennzahlen', 'Kennzahlen', [kpi], 'a', true],
      ['vorschau', 'Vorschau', [card({ title: 'Vorschau', actions: [prevGear, prevBtn], body: [prevOpt, prevBox] })], 'a', true],
      ['steuerung', 'Bild und Ton jetzt (erscheint während der Sendung)', [liveCtlCard], 'a', true],
      ['deck', 'Deck', [Neu.chat.deckFrameCard()], 'a', true],
      ['details', 'Systemdetails', [card({ title: 'Systemdetails', sub: 'Sendung, Prozessor (jeder Kern), Temperaturen und Speicher.', body: det })], 'a', true],
      ['leitungen', 'Leitungen', [linkCard('Leitungen', 'netz', linesBody)], 'b', true],
      ['kameras', 'Kameras', [linkCard('Kameras', 'kameras', camsBody)], 'b', true],
      ['chat', 'Chat', [Neu.chat.feedCard()], 'b', true],
    ];
    const BY = Object.fromEntries(CARDS.map(c => [c[0], c]));
    const mq = window.matchMedia('(max-width: 64rem)'), prof = () => mq.matches ? 'mobile' : 'desktop';
    const lay = () => { try { const d = JSON.parse(store('pb_neu_live_' + prof()) || '{}'); return { order: (d.order || []).filter(x => BY[x]), hidden: (d.hidden || []).filter(x => BY[x] && BY[x][4]) }; } catch (e) { return { order: [], hidden: [] }; } };
    const saveLay = l => store('pb_neu_live_' + prof(), JSON.stringify(l));
    const seq = l => [...l.order, ...CARDS.map(c => c[0]).filter(x => !l.order.includes(x))];
    const colA = h('div', { class: 'col' }), colB = h('div', { class: 'col' });
    let editing = false;
    const wrap = {};
    CARDS.forEach(([id, title, nodes, , canHide]) => {
      const up = Neu.iconBtn('up', 'Nach oben', () => move(id, -1)), down = Neu.iconBtn('down', 'Nach unten', () => move(id, 1));
      const hide = canHide ? btn('', { size: 'sm', onclick: () => toggleHide(id) }) : null;
      wrap[id] = h('div', { class: 'lc', data: { id } }, h('div', { class: 'lc__bar' }, h('span', { class: 'lc__title', text: title }), up, down, hide), nodes);
    });
    function place() {
      const l = lay(), hid = new Set(l.hidden), order = seq(l), one = mq.matches;
      /* Nur verschieben, wenn sich etwas geändert hat (sonst lädt zum Beispiel das Deck neu) */
      [[colA, order.filter(id => one || BY[id][3] === 'a')], [colB, order.filter(id => !one && BY[id][3] === 'b')]].forEach(([col, ids]) => {
        const want = ids.map(id => wrap[id]); if (col.children.length === want.length && want.every((w, i) => col.children[i] === w)) return; col.replaceChildren(...want);
      });
      order.forEach(id => {
        const w = wrap[id], off = hid.has(id); w.hidden = off && !editing; w.toggleAttribute('data-off', off);
        const b = w.querySelector('.lc__bar .btn:last-child'); if (BY[id][4] && b) { b.textContent = off ? 'Einblenden' : 'Ausblenden'; }
      });
      sec.toggleAttribute('data-arrange', editing);
    }
    function move(id, d) {
      const l = lay(), o = seq(l), one = mq.matches, same = o.filter(x => one || BY[x][3] === BY[id][3]), i = same.indexOf(id), k = i + d;
      if (k < 0 || k >= same.length) return; const a = o.indexOf(same[i]), b = o.indexOf(same[k]); [o[a], o[b]] = [o[b], o[a]];
      saveLay({ order: o, hidden: l.hidden }); place(); wrap[id].scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }
    function toggleHide(id) { const l = lay(), s = new Set(l.hidden); s.has(id) ? s.delete(id) : s.add(id); saveLay({ order: seq(l), hidden: [...s] }); place(); }
    const arrBar = h('div', { class: 'lc__edit', hidden: true }, h('p', { class: 'muted', style: 'font-size:var(--text-sm)', text: 'Mit den Pfeilen verschiebst du die Karten, mit „Ausblenden“ nimmst du sie von der Seite. Das gilt nur für dieses Gerät (Handy und Computer sind getrennt).' }),
      h('div', { class: 'cluster' }, btn('Fertig', { variant: 'primary', onclick: () => setEdit(false) }), btn('Zurücksetzen', { onclick: () => { saveLay({ order: [], hidden: [] }); place(); toast('Reihenfolge zurückgesetzt'); } })));
    const arrBtn = btn('Anordnen', { size: 'sm', ico: 'sliders', onclick: () => setEdit(!editing) });
    function setEdit(v) { editing = v; arrBar.hidden = !v; arrBtn.hidden = v; place(); }
    mq.addEventListener('change', place);
    sec.append(alerts, pageHead('Live', 'Alles, was du während der Sendung brauchst.', [arrBtn]), arrBar, h('div', { class: 'cols-main' }, colA, colB));
    place();

    /* ---------- Zustand der Sendung ---------- */
    let pendIgnored = '';
    const item = (icon, text, ok, action) => h('div', { class: 'check-item', data: ok ? { ok: '' } : {} }, ico(icon), h('span', { class: 'grow' }, text), action);
    function renderHero() {
      const s = App.data.send, m = App.data.metrics || {}, sr = App.data.srtla;
      if (!s) return;
      const active = !!s.active, running = s.state === 'running', busyState = active && !running;
      const mode = running ? 'live' : busyState ? 'live' : (s.can_start ? 'ready' : 'idle');
      document.body.dataset.state = mode;
      const kids = [];
      const ups = sr && sr.settings ? sr.settings.uplinks.length : 0;
      const send = (m.details || {}).send || {};
      let title, sub, items = [], action;
      if (active) {
        title = running ? 'Du bist live' : (LABEL[s.state] || s.state);
        const since = s.since ? dur(Date.now() / 1000 - s.since) : null;
        sub = [since && `Seit ${since}`, s.server && s.server.name, send.send_mbps != null && `${fmt(send.send_mbps)} Mbit/s`].filter(Boolean).join(' · ');
        action = btn(running ? 'Stop' : 'Bitte warten', { variant: running ? 'danger' : null, size: 'lg', ico: 'stop', disabled: !running, run: async () => {
          await api('POST', '/api/send', { action: 'stop' }); setTimeout(() => App.data['send:refresh'] && App.data['send:refresh'](), 600);
        } });
      } else if (s.can_start) {
        title = 'Bereit zum Livegang';
        sub = [s.server && `Server ${s.server.name}`, ups && `${ups} ${ups === 1 ? 'Leitung' : 'Leitungen'} gewählt`].filter(Boolean).join(' · ');
        items = [item('check', s.server ? 'Server: ' + s.server.name : 'Server gewählt', true), item('check', 'Bildaufbau gespeichert', true)];
        action = btn('Live gehen', { variant: 'live', size: 'lg', ico: 'play', run: async () => { await api('POST', '/api/send', { action: 'start', confirm: true }); setTimeout(() => App.data['send:refresh'] && App.data['send:refresh'](), 800); } });
      } else {
        title = s.state === 'refused' ? 'Nicht gestartet' : 'Noch nicht bereit';
        sub = s.state === 'refused' && s.message ? s.message : (s.reasons && s.reasons.length > 1 ? `${s.reasons.length} Dinge fehlen noch.` : 'Ein Schritt fehlt noch.');
        const goto = (view, text) => h('a', { class: 'btn', href: '#' + view, data: { size: 'sm', viewLink: view } }, text);
        if (s.no_layout) items.push(item('warning', 'Hauptkamera wählen und Bildaufbau speichern', false, goto('bild', 'Zum Bild')));
        if (s.no_server) items.push(item('warning', 'SRTLA-Server auswählen', false, goto('netz', 'Zum Server')));
        for (const r of s.reasons || []) if (!(s.no_layout && r === 'Kein Bildaufbau gespeichert') && !(s.no_server && r === 'Kein SRTLA-Server ausgewählt')) items.push(item('warning', r, false));
        action = btn('Live gehen', { variant: 'live', size: 'lg', ico: 'play', disabled: true });
      }
      kids.push(h('div', { class: 'hero' },
        h('div', null, h('p', { class: 'hero__title', text: title }), h('p', { class: 'muted', style: 'font-size:var(--text-sm)', data: { sub: '' } }), items.length ? h('div', { class: 'check-list' }, items) : null),
        h('div', { class: 'stack', style: '--gap:var(--space-2)' }, action)));
      const notes = [];
      if (s.net_conflict && Array.isArray(s.net_conflict.cards) && s.net_conflict.cards.length > 1) { const nets = (s.net_conflict.nets || []).join(', '); notes.push(nets ? `Die Karten ${s.net_conflict.cards.join(', ')} haben beide eine Adresse im Netz ${nets}. Antworten können über die falsche Karte gehen.` : `Die Karten ${s.net_conflict.cards.join(', ')} liegen im selben Netz. Antworten können über die falsche Karte gehen.`); }
      const camName = k => { const c = (m.cameras || []).find(x => x.key === k); return (c && c.name) || k; };
      if (active && s.failover && s.failover.waiting) notes.push((s.failover.inactive || []).length ? 'Keine aktive Kamera sendet, warte auf ein Signal' : 'Keine Kamera sendet, warte auf ein Signal');
      else if (active && s.failover && s.failover.degraded) notes.push(Array.isArray(s.failover.layout) && s.failover.layout.length ? `Notbetrieb: es senden ${s.failover.layout.filter(Boolean).map(camName).join(', ')} (fehlende Kameras kommen nach 60 s stabilem Signal zurück)` : 'Notbetrieb: nicht alle Kameras senden (fehlende kommen nach 60 s stabilem Signal zurück)');
      if (active && s.always_note) notes.push(s.always_note);
      if (active && s.last && s.last_age != null && s.last_age < 180) notes.push(s.last);
      if (active && s.restarts) { const e = s.restarts.encoder || 0, n = s.restarts.srtla_send || 0; if (e || n) notes.push('Seit dem Start automatisch neu gestartet: ' + [e && `Encoder ${e}×`, n && `Netzverbindung ${n}×`].filter(Boolean).join(', ')); }
      if (notes.length) kids.push(h('p', { class: 'muted', style: 'font-size:var(--text-sm);margin-top:var(--space-3)', text: notes.join(' · ') }));
      if (!active) {
        const a = s.autostart || {};
        kids.push(h('div', { style: 'margin-top:var(--space-3);border-top:1px solid var(--border);padding-top:var(--space-2)' },
          sw({ s: 'Automatisch starten', k: 'autostart kamera sendet live', checked: a.enabled, label: 'Automatisch starten, sobald eine Kamera sendet', hint: a.phase === 'wartet' ? (a.until ? `Wartet auf eine sendende Kamera (bis ${Neu.ftime(a.until)} Uhr)` : 'Wartet auf eine sendende Kamera') : (a.phase === 'aufgegeben' || a.phase === 'abgebrochen') && a.message ? a.message : 'Gilt nur nach dem Hochfahren der Box, einmal pro Start: Sobald eine Kamera sendet (die Box wartet bis zu 10 Minuten darauf), geht sie von selbst live. „Stop“ bricht die Automatik für diesen Start ab. Verbraucht Mobilfunkdaten.',
            onchange: (on, el) => run(el, () => api('POST', '/api/autostart', { enabled: on })) })));
      }
      const hsg = sigOf(kids) + '|' + JSON.stringify((s.autostart || {}).enabled);
      if (hero.__sg === hsg) { const cur = hero.querySelector('[data-sub]'); if (cur && cur.textContent !== (sub || '')) cur.textContent = sub || ''; }       // nur die Zeitangabe nachtragen
      else { hero.__sg = hsg; const se = kids[0].querySelector('[data-sub]'); if (se) se.textContent = sub || ''; hero.replaceChildren(...kids); }
      /* Neustart nötig? */
      const pend = active && s.pending && s.pending.length ? s.pending : [];
      if (!pend.length) pendIgnored = '';
      setIf(pending, (pend.length && pend.join('|') !== pendIgnored ? [alertBox({ tone: 'warn', title: 'Änderungen noch nicht übernommen', text: `Geändert: ${pend.join(', ')}. Das gilt erst nach einem Neustart der Sendung.`,
        actions: [btn('Sendung neu starten', { size: 'sm', variant: 'primary', run: async () => { if (await ask({ title: 'Sendung neu starten?', text: 'Das Bild ist dabei einige Sekunden weg.', ok: 'Neu starten' })) { await api('POST', '/api/send', { action: 'restart', confirm: true }); setTimeout(() => App.data['send:refresh'] && App.data['send:refresh'](), 600); } } }),
          btn('Später', { size: 'sm', onclick: () => { pendIgnored = pend.join('|'); renderHero(); } })] })] : []));
      pending.hidden = !pending.children.length;                  // leer: kein zusätzlicher Abstand unter der Karte
    }

    let liveSig = null;       // die Kurve „Upload“ ist dieselbe wie in der Kopfzeile (kopf.js)
    /* Upload wie in der bisherigen Oberfläche: Nutzdaten der Sendung (ohne Kopfdaten und Neuübertragungen), höchstens die Summe auf der Leitung */
    const upSel = (m, sr) => { const sel = sr && sr.settings ? sr.settings.uplinks : null; const nets = Object.entries(m.net || {}), f = sel ? nets.filter(([n]) => sel.includes(n)) : []; return f.length ? f : nets; };
    const upTotal = (m, sr) => upSel(m, sr).reduce((a, [, v]) => a + (+v.tx_mbit || 0), 0);
    const upShown = (m, sr) => { const wire = upTotal(m, sr), pay = m.payload_mbit == null ? null : +m.payload_mbit; return pay == null || isNaN(pay) ? wire : Math.min(pay, wire); };
    /* Kachel „Handy“ (IRL4YOU USB-Cam): Akku, Laden, Strom und Temperatur, so wie die App sie über das USB-Kabel meldet. Ohne angestecktes Handy oder ohne Werte gibt es sie nicht. */
    let phoneCv = null, phoneInfo = { tone: '', curTone: 'ok', hot: '', amount: '', temp: '', span: '' };
    const phoneCard = stat => {
      const p = (App.data.hdmi || {}).phone;
      if (!p || p.bat == null) return [];
      /* Netto-Strom am Akku (Android-Vorgabe: plus = lädt, minus = Akku sinkt). Der Status „lädt“ allein sagt nichts: Mit zu schwachem Netzteil sinkt der Akku trotzdem. */
      const net = p.cur != null ? p.cur : null, up = net != null ? net > 0 : !!p.chg;
      const hot = p.temp != null && p.temp >= 45 ? 'danger' : p.temp != null && p.temp >= 42 ? 'warn' : '';
      const curTone = net == null ? '' : up ? 'ok' : p.bat <= 15 ? 'danger' : 'warn';                  // ohne Stromwert (App erkennt die Richtung noch) neutral                                      // grün = lädt, orange = Akku sinkt, rot = fast leer
      const amount = net != null ? `${net > 0 ? '+' : '\u2212'}${Math.abs(net)} mA` : (p.chg ? 'lädt' : 'lädt nicht');   // ohne Stromwert nur das Wort
      const hist = Array.isArray(p.hist) && p.hist.length > 1 ? p.hist : null, mins = hist ? Math.round(hist[0][0] / 60) : 0;
      const spanTxt = !hist ? '' : mins < 60 ? `${Math.max(1, mins)} min` : `${Math.floor(mins / 60)} h ${mins % 60} min`;
      phoneInfo = { tone: hot || curTone, curTone, hot, amount, temp: p.temp != null ? `${fmt(p.temp, 1)} °C` : '', span: spanTxt ? `letzte ${spanTxt}` : '' };
      /* Aufbau wie bei Upload und genauso hoch: Titel und Temperatur in einer Zeile, Wert und Strom in einer Zeile, darunter die Kurve (ihr Platz ist immer reserviert, damit die Karte nicht springt) */
      const card = stat('Handy', fmt(p.bat, 0), '%', null, null, h('div', { class: 'sig-slot', data: { phoneCurve: '' }, style: 'min-height:2.25rem' }));
      card.querySelector('.card__body').style.gap = 'var(--space-1)';          // enger als bei den anderen Karten, damit sie nicht höher wird als die obere Reihe
      const st = card.querySelector('.stat'), lab = st.querySelector('.stat__label'), val = st.querySelector('.stat__value');
      val.style.cssText += ';flex:none;white-space:nowrap'; lab.style.whiteSpace = 'nowrap';
      val.querySelector('.stat__unit').style.marginLeft = '0.0625rem'; st.style.gap = '0.125rem';          // Zahl und % dicht beieinander, Titel und Wert enger
      const side = k => h('span', { class: 'muted', data: { [k]: '' }, style: 'font-size:var(--text-xs);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0;flex:1;text-align:right' });
      const row = (main, k) => h('div', { style: 'display:flex;justify-content:space-between;align-items:baseline;gap:var(--space-2)' }, main, side(k));
      st.replaceChildren(row(lab, 'phoneTemp'), row(val, 'phoneCur'));
      return [card];
    };
    /* Kurve des Akkuverlaufs (die Box merkt sich 6 Stunden, ein Punkt je Minute), gleiches Aussehen wie die Kurve bei Upload; die Skala läuft vom niedrigsten bis zum höchsten Stand */
    const phoneDraw = () => {
      const cur = kpi.querySelector('[data-phone-cur]'), tmp = kpi.querySelector('[data-phone-temp]');
      if (cur) { const sg = phoneInfo.curTone + '|' + phoneInfo.amount; if (cur.__sg !== sg) { cur.__sg = sg; cur.replaceChildren(h('strong', { style: `color:var(--${phoneInfo.curTone || 'text-2'})`, text: phoneInfo.amount })); } }      // Strom in der Farbe des Ladens
      if (tmp) { const sg = phoneInfo.hot + '|' + phoneInfo.temp; if (tmp.__sg !== sg) { tmp.__sg = sg; tmp.textContent = phoneInfo.temp; tmp.style.color = phoneInfo.hot ? `var(--${phoneInfo.hot})` : ''; } }
      const slot = kpi.querySelector('[data-phone-curve]'), hist = ((App.data.hdmi || {}).phone || {}).hist;
      if (!slot || !Array.isArray(hist) || hist.length < 2) return;
      if (!phoneCv) {
        const NS = 'http://www.w3.org/2000/svg', mk = n => document.createElementNS(NS, n);
        const svg = mk('svg'); svg.setAttribute('viewBox', '0 0 60 28'); svg.setAttribute('preserveAspectRatio', 'none'); svg.setAttribute('aria-hidden', 'true');
        const g = mk('path'); g.setAttribute('class', 'sg'); g.setAttribute('d', 'M0 1H60M0 14H60M0 27H60'); const pl = mk('polyline'); svg.append(g, pl);
        const scale = [h('i'), h('i'), h('i')];
        phoneCv = { scale, line: pl, el: h('span', { class: 'hsig', role: 'img', 'aria-label': 'Akkuverlauf' }, h('span', { class: 'hsig__scale', 'aria-hidden': 'true' }, scale), svg) };
      }
      if (!slot.contains(phoneCv.el)) slot.append(phoneCv.el);
      phoneCv.el.style.marginTop = '0'; phoneCv.el.dataset.tone = phoneInfo.tone; if (phoneInfo.span && phoneCv.el.title !== phoneInfo.span) phoneCv.el.title = phoneInfo.span;
      const span = Math.max(300, hist[0][0]), vals = hist.map(x => x[1]);
      let hi = Math.max(...vals), lo = Math.min(...vals); if (hi - lo < 4) { const mid = (hi + lo) / 2; hi = Math.min(100, Math.ceil(mid + 2)); lo = Math.max(0, hi - 4); }
      const pts = hist.map(([age, v]) => ((span - age) / span * 60).toFixed(1) + ',' + (27 - (v - lo) / (hi - lo) * 26).toFixed(1));
      pts.push('60,' + pts[pts.length - 1].split(',')[1]);
      phoneCv.line.setAttribute('points', pts.join(' '));
      [hi, Math.round((hi + lo) / 2), lo].forEach((v, i) => { const t = String(v); if (phoneCv.scale[i].textContent !== t) phoneCv.scale[i].textContent = t; });
    };
    /* Kurve „Upload“ in die erste Karte setzen; auch nachträglich, falls sie beim ersten Zeichnen noch nicht bereit war (kopf.js lädt unter Umständen später) */
    const upSig = () => { const slot = kpi.querySelector('.sig-slot'); if (slot && !slot.children.length && Neu.sigMeter) { liveSig = liveSig || Neu.sigMeter(); slot.append(liveSig); } };
    /* Antwortzeit zum Server: Mittel der genutzten Leitungen (srtt aus dem Sender). Der RTT-Wert des Encoders ist nur die Strecke zum Sender auf derselben Box (immer etwa 0) und taugt dafür nicht. */
    const rttShown = (m, send) => { const v = Object.values(m.uplinks || {}).filter(u => u && u.state === 'an' && u.srtt != null).map(u => +u.srtt); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : send.rtt_ms; };
    function renderKpi() {
      const s = App.data.send || {}, m = App.data.metrics || {}, sr = App.data.srtla;
      const send = (m.details || {}).send || {};
      const up = upShown(m, sr);
      const stat = (label, value, unit, bar, tone, extra) => h('div', { class: 'card' }, h('div', { class: 'card__body' }, h('div', { class: 'stat' }, h('span', { class: 'stat__label', text: label }), h('span', { class: 'stat__value' }, value, h('span', { class: 'stat__unit', text: unit }))),
        bar != null && h('div', { class: 'meter', data: tone ? { tone } : {} }, h('span', { style: `--value:${Math.max(0, Math.min(100, bar))}%` })), extra));
      const cpu = (m.cpu || {}).avg, temp = m.temp_c, mem = m.mem || {};
      const cards = [
        stat('Upload', fmt(up, 1), 'Mbit/s', null, null, h('div', { class: 'sig-slot' })),
        stat('Prozessor', fmt(cpu, 0), '%', cpu, cpu > 90 ? 'danger' : cpu > 75 ? 'warn' : undefined, m.cpu && m.cpu.max != null ? h('span', { class: 'muted', style: 'font-size:var(--text-xs)', text: `höchster Kern ${fmt(m.cpu.max, 0)} %` }) : null),
        stat('Temperatur', fmt(temp, 0), '°C', temp != null ? temp / 100 * 100 : null, temp > 80 ? 'danger' : temp > 70 ? 'warn' : 'ok'),
        stat('Arbeitsspeicher', fmt(mem.used_pct, 0), '% belegt', mem.used_pct, mem.used_pct > 90 ? 'danger' : mem.used_pct > 80 ? 'warn' : undefined, h('span', { class: 'muted', style: 'font-size:var(--text-xs)', text: `${fmt((mem.avail_mb || 0) / 1024)} GiB frei` })),
        ...(s.active && rttShown(m, send) != null ? [stat('Antwortzeit', fmt(rttShown(m, send), rttShown(m, send) < 10 ? 1 : 0), 'ms', null)] : []),
        ...phoneCard(stat)];
      /* Aufbau nur ändern, wenn sich Beschriftung, Einheit oder Farbe ändern; sonst die Zahlen, Balken und die Kurve an Ort und Stelle nachtragen (kein Flackern) */
      const shape = cards.map(c => [c.querySelector('.stat__label').textContent, c.querySelector('.stat__unit').textContent, !!c.querySelector('.meter'), (c.querySelector('.meter') || { dataset: {} }).dataset.tone || '', !!c.querySelector('[data-phone-curve]')]);
      const sg = JSON.stringify(shape);
      if (kpi.__sg !== sg || kpi.children.length !== cards.length) { kpi.__sg = sg; kpi.replaceChildren(...cards); upSig(); phoneDraw(); return; }
      cards.forEach((n, i) => {
        const o = kpi.children[i], ov = o.querySelector('.stat__value'), nv = n.querySelector('.stat__value');
        if (ov.firstChild && nv.firstChild && ov.firstChild.nodeValue !== nv.firstChild.nodeValue) ov.firstChild.nodeValue = nv.firstChild.nodeValue;
        const om = o.querySelector('.meter > span'), nm = n.querySelector('.meter > span'); if (om && nm) om.setAttribute('style', nm.getAttribute('style'));
        const ox = o.querySelector('.card__body > .muted'), nx = n.querySelector('.card__body > .muted'); if (ox && nx && ox.textContent !== nx.textContent) ox.textContent = nx.textContent;
      });
      upSig(); phoneDraw();
    }

    function renderLines() {
      const sr = App.data.srtla, m = App.data.metrics || {}, s = App.data.send || {};
      if (!sr) return;
      const sel = new Set(sr.settings.uplinks), net = m.net || {}, st = m.uplinks || {};
      const rows = sr.interfaces.filter(o => sel.has(o.iface)).map(o => {
        const u = st[o.iface] || {}, d = (sr.diag || {})[o.iface];
        const tone = d && d.level === 'bad' ? 'danger' : d ? 'warn' : (s.active ? (u.state === 'an' ? 'ok' : u.state === 'reserve' ? 'warn' : undefined) : (o.ip ? 'ok' : undefined));
        const label = s.active ? (u.state === 'an' ? 'Sendet' : u.state === 'reserve' ? 'Reserve' : 'Aus') : (o.ip ? 'Bereit' : 'Getrennt');
        return row({ icon: o.iface.startsWith('wlan') ? 'wifi' : 'ethernet', title: (sr.conn_names || {})[o.iface] ? `${o.label} (${sr.conn_names[o.iface]})` : o.label,
          desc: d ? d.text : `${fmt((net[o.iface] || {}).tx_mbit)} Mbit/s hoch · ${fmt((net[o.iface] || {}).rx_mbit)} Mbit/s runter`, end: badge(d && d.level !== 'bad' ? 'Prüfen' : label, tone) });
      });
      if (Neu.linkRows) rows.push(...Neu.linkRows({ speed: false }));      // Stream Link: Handys als kleine Zeilen (Name, Verbunden, Akku, MB)
      setLive(linesBody, rows.length ? list(rows) : h('div', { class: 'empty' }, h('span', { text: 'Keine Leitung zum Senden gewählt.' }), h('a', { class: 'btn', href: '#netz', data: { size: 'sm', viewLink: 'netz' }, text: 'Leitungen wählen' })));
    }

    const ROLE = { main: 'Hauptbild', pip: 'Bild in Bild', extra: 'Weitere' };
    function renderCams() {
      const m = App.data.metrics || {};
      const cams = (m.cameras || []).slice().sort((a, b) => (a.is_main ? 0 : 1) - (b.is_main ? 0 : 1));
      const rows = cams.map(c => {
        const live = c.state === 'live', tone = live ? 'ok' : (c.state === 'unknown' || c.parked) ? undefined : 'warn';
        const label = live ? 'Sendet' : c.state === 'unknown' ? 'Unbekannt' : c.parked ? 'Aus' : 'Kein Signal';
        const pic = live ? (c.pic === 'an' ? 'im Bild' : c.pic === 'wartet' ? `kommt in ${c.pic_wait} s ins Bild` : c.pic === 'aus' ? 'noch nicht im Bild' : '') : '';
        const bits = [ROLE[c.role] || '', live && c.fps ? `${fmt(c.fps, 0)} fps` : '', live && c.mbit ? `${fmt(c.mbit)} Mbit/s` : '', pic, c.battery != null ? `Akku ${c.battery} %${c.charging ? ' (lädt)' : ''}` : ''].filter(Boolean).join(' · ');
        return row({ icon: 'camera', title: c.name || c.key, desc: bits, end: badge(label, tone) });
      });
      setLive(camsBody, rows.length ? list(rows) : h('div', { class: 'empty' }, h('span', { text: 'Noch keine Kamera.' }), h('a', { class: 'btn', href: '#kameras', data: { size: 'sm', viewLink: 'kameras' }, text: 'Kamera hinzufügen' })));
    }

    const USB = { wlan: 'USB-WLAN-Adapter getrennt', bt: 'USB-Bluetooth-Adapter getrennt', net: 'USB-Router getrennt', cam: 'USB-Kamera getrennt', other: 'USB-Gerät getrennt' };
    const when = t => { const d = new Date((t || 0) * 1000), hm = d.toLocaleTimeString(Neu.loc(), { hour: '2-digit', minute: '2-digit' }); return d.toDateString() === new Date().toDateString() ? `um ${hm}` : `gestern um ${hm}`; };
    Neu.alertInfo = a => alertInfo(a);      // auch für die Ampel in der Kopfzeile
    function alertInfo(a) {
      if (a.kind === 'usb') {
        const power = a.why === 'emi' || a.why === 'over', where = [a.port ? 'USB ' + a.port : '', a.ids].filter(Boolean).join(', ');
        return { title: USB[a.cat] || USB.other, dismiss: true,
          text: [a.name, where, when(a.t), a.back ? 'wieder da' : '', power ? 'Bitte Stromversorgung prüfen' : '', power ? 'Der USB-Anschluss wurde abgeschaltet (Störung oder Spannungseinbruch). Netzteil und USB-Hub prüfen, den Adapter möglichst direkt am Board anstecken.' : 'Das USB-Gerät wurde getrennt, abgezogen oder ausgefallen. Kabel und Stromversorgung prüfen.'].filter(Boolean).join(' · ') };
      }
      if (a.kind === 'cam') return { title: (a.cam === 'dji' ? 'DJI-Kamera ausgefallen: ' : 'Kamera ausgefallen: ') + (a.name || ''), text: [when(a.t), a.cam === 'dji' ? 'Bluetooth getrennt, Akku leer oder Kamera ausgeschaltet. Kamera aufwecken und die Verbindung prüfen.' : 'Die Kamera sendet nicht mehr. Akku, WLAN-Verbindung und Kabel prüfen.'].join(' · '), dismiss: true };
      if (a.kind === 'hdmi' && a.rate) return { title: '', text: 'Die Bitrate der Mobcam ist zu hoch. Bitte in Moblin höchstens 10 Mbit/s einstellen.', dismiss: false };
      if (a.kind === 'hdmi') return { title: a.src === 'usb' ? 'USB-Kamera nicht gefunden' : a.src === 'mobcam' ? 'iPhone nicht gefunden' : a.src === 'irlcam' ? 'Android-Handy nicht gefunden' : 'HDMI: kein Signal', text: [when(a.t), a.src === 'usb' ? 'Kamera anstecken und einschalten: Sie muss sich als USB-Webcam (UVC) melden, bei Action-Kameras im Webcam-Modus.' : a.src === 'mobcam' ? 'iPhone mit einem USB-Datenkabel anstecken, entsperren und „Vertrauen“ tippen. In Moblin muss die Stream-Adresse mobcam://localhost:7790 stehen.' : a.src === 'irlcam' ? 'Android-Handy mit einem USB-Datenkabel anstecken und entsperren. Die App IRL4YOU USB-Cam muss auf dem Handy geöffnet sein.' : 'Kabel prüfen und die Kamera einschalten: Sie muss ein Bild ausgeben.'].join(' · '), dismiss: true };
      if (a.kind === 'dstate' && (a.names || []).length) return { title: a.text || 'Meldung', text: 'Wartet im Kernel: ' + a.names.join(', '), dismiss: false };
      return { title: a.text || 'Meldung', text: '', dismiss: false };
    }
    function renderAlerts() {
      const m = App.data.metrics || {}, al = (m.alerts || []).slice(0, 4);
      const unsaved = Neu.bild && Neu.bild.dirty && Neu.bild.dirty() ? [alertBox({ tone: 'warn', text: 'Noch nicht gespeicherte Änderungen im Bildaufbau.', actions: [h('a', { class: 'btn', href: '#bild', data: { size: 'sm', viewLink: 'bild' }, text: 'Zum Bild' })] })] : [];
      setIf(alerts, unsaved.concat(al.map(a => {
        const i = alertInfo(a);
        return alertBox({ tone: a.level === 'crit' ? 'danger' : 'warn', title: i.title, text: i.text, actions: i.dismiss ? [btn('Verstanden', { size: 'sm', run: async () => { await api('POST', '/api/alerts/dismiss', { kind: a.kind, t: a.t }); App.data['metrics:refresh'] && App.data['metrics:refresh'](); } })] : [] });
      })));
      alerts.hidden = !alerts.children.length;
    }

    App.on('rotation', renderLiveCtl); App.on('send', () => { renderHero(); renderLiveCtl(); }); App.on('srtla', () => { renderHero(); renderKpi(); renderLines(); }); App.on('link', renderLines);
    App.on('metrics', () => { renderKpi(); renderLines(); renderCams(); renderAlerts(); renderHero(); renderDet(); });
    App.data['send:refresh'] = poll('send', '/api/send', 2000);
    App.data['metrics:refresh'] = poll('metrics', '/api/metrics', 2000);
    poll('hdmi', '/api/hdmi', 4000, () => App.view === 'live');
    App.on('hdmi', renderKpi);
    poll('srtla', '/api/srtla', 5000);
  });
})();
