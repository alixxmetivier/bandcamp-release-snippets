// Pilote le lecteur intégré Bandcamp pour l'app locale : extraits enchaînés, piste par piste.
// Ne fait rien si le lecteur est affiché ailleurs que dans l'app. Aucun téléchargement,
// aucune requête : on ne fait que cliquer et déplacer la lecture dans le lecteur officiel.
//
// Lecteur -> app : hello | challenge | unavailable | ready | progress | paused | free | autoplay-blocked
//                  | track-error | finished | key | sale {id, albumOnly}
// App -> lecteur : play {index, count, length} | config {count, length} | pause | check {id}
(() => {
  const APP_ORIGINS = ['http://localhost:8000', 'http://127.0.0.1:8000'];
  const appOrigin = window.parent !== window ? location.ancestorOrigins?.[0] : null;
  if (!APP_ORIGINS.includes(appOrigin)) return;

  const START_PCT = 15, END_PCT = 85;          // mêmes positions que backend/app/config.py
  const send = (type, data = {}) =>
    window.parent.postMessage({ source: 'snips-player', type, ...data }, appOrigin);
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  const audio = () => document.querySelector('body > audio');

  send('hello');
  const holder = document.querySelector('[data-player-data]');
  let data = null;
  try { data = JSON.parse(holder?.dataset.playerData || 'null'); } catch (_) { /* ignoré */ }
  if (!data?.tracks?.length) {
    // Lecteur sans données : release retirée ou renommée. Pas de lecteur du tout : vérification
    // anti-robot, c'est à l'utilisateur d'agir dans le cadre.
    send(document.querySelector('#player') ? 'unavailable' : 'challenge');
    return;
  }
  const tracks = data.tracks.map((t, i) => ({
    index: i, id: t.id, title: t.title, artist: t.artist || data.artist,
    duration: t.duration, url: t.title_link, playable: !!t.track_streaming && t.duration > 0,
  }));

  let config = { count: 4, length: 25 };
  let active = false;                          // l'app a pris la main (sinon : lecteur normal)
  let run = 0;                                 // jeton : invalide la séquence précédente
  let cur = null;                              // {index, starts, k, free}

  function snippetStarts(duration, { count, length }) {
    const last = Math.max(0, duration - length - 1);   // -1 s : ne jamais atteindre la fin
    if (last === 0) return [0];
    const step = count > 1 ? (END_PCT - START_PCT) / (count - 1) : 0;
    const first = count > 1 ? START_PCT : (START_PCT + END_PCT) / 2;
    const starts = Array.from({ length: count }, (_, i) =>
      Math.min(last, duration * (first + step * i) / 100));
    return starts.filter((s, i) => i === 0 || s - starts[i - 1] > 1);
  }

  const nextPlayable = (i) => tracks.findIndex((t, j) => j >= i && t.playable);
  const rows = () => [...document.querySelectorAll('#tracklist_ul > li')];

  function isLoaded(a, track) {
    if (!a || a.readyState < 1 || !isFinite(a.duration)) return false;
    // L'URL du flux contient l'id de la piste ; à défaut, on compare la durée.
    if (/\/\d{6,}/.test(a.src)) return a.src.includes(`/${track.id}`);
    return Math.abs(a.duration - track.duration) < 1.5;
  }

  async function start(from, { click = true } = {}) {
    const token = ++run;
    active = true;
    cur = null;
    const index = nextPlayable(from);
    if (index < 0) { audio()?.pause(); send('finished'); return; }
    const track = tracks[index];
    // Liste construite en JS ; absente du lecteur d'une piste seule (on clique alors sur lecture).
    for (let i = 0; i < 30 && !rows()[index]; i++) await sleep(100);
    if (token !== run) return;
    if (click) (rows()[index] || document.querySelector('#big_play_button'))?.click();

    let a = null;
    for (let i = 0; i < 100; i++) {            // 10 s max pour charger la piste
      await sleep(100);
      if (token !== run) return;
      a = audio();
      if (isLoaded(a, track) && !a.paused) break;
      // Chargée mais toujours en pause : le navigateur exige un geste de l'utilisateur.
      if (i > 30 && isLoaded(a, track) && a.paused) { send('autoplay-blocked', { index }); return; }
      if (i === 99) {
        send('track-error', { index });
        start(index + 1);
        return;
      }
    }
    cur = { index, starts: snippetStarts(a.duration, config), length: config.length, k: 0, free: false };
    goTo(0);
  }

  function goTo(k) {
    cur.k = k;
    cur.seekingUntil = Date.now() + 1500;      // ne pas prendre notre saut pour celui de l'utilisateur
    audio().currentTime = cur.starts[k];
    send('progress', { index: cur.index, snippet: k + 1, count: cur.starts.length });
  }

  // On raisonne en temps du morceau : pause et mise en mémoire tampon sont gérées d'office.
  function tick() {
    const a = audio();
    if (!cur || !a || a.seeking || cur.free) return;
    const pos = a.currentTime, begin = cur.starts[cur.k];
    const outside = pos < begin - 2 || pos > begin + cur.length + 2;
    if (outside) {
      if (Date.now() < cur.seekingUntil) return;
      cur.free = true;                         // l'utilisateur a déplacé la lecture : écoute libre
      send('free', { index: cur.index });
      return;
    }
    if (pos >= begin + cur.length) {
      if (cur.k + 1 < cur.starts.length) goTo(cur.k + 1);
      else start(cur.index + 1);
    }
  }
  setInterval(tick, 200);

  document.addEventListener('pause', (e) => {
    if (cur && !e.target.ended) send('paused', { index: cur.index });
  }, true);
  document.addEventListener('playing', () => {
    if (cur && !cur.free) {
      send('progress', { index: cur.index, snippet: cur.k + 1, count: cur.starts.length });
    }
  }, true);
  document.addEventListener('ended', () => {   // fin d'une écoute libre : piste suivante
    if (cur) { const next = cur.index + 1; cur = null; setTimeout(() => start(next), 50); }
  }, true);

  // Clics de l'utilisateur dans le lecteur : on garde l'enchaînement d'extraits.
  document.addEventListener('click', (e) => {
    if (!e.isTrusted || !active) return;
    const li = e.target.closest?.('#tracklist_ul > li');
    if (li) {
      const i = rows().indexOf(li);
      if (tracks[i]?.playable) start(i, { click: false });
    } else if (e.target.closest?.('#prev, #next')) {
      e.preventDefault(); e.stopImmediatePropagation();
      jump(e.target.closest('#prev') ? -1 : 1);
    } else if (!cur && e.target.closest?.('#big_play_button, #play')) {
      e.preventDefault(); e.stopImmediatePropagation();
      start(0);
    }
  }, true);

  // Un morceau non vendu seul ne peut pas être liké seul : Bandcamp like l'album. Son propre
  // lecteur le dit (pas de lien d'achat). Demandé par l'app pour le morceau écouté ou liké.
  async function checkSale(id) {
    if (!tracks.some(t => t.id === id)) return;
    try {
      const page = await (await fetch(`/EmbeddedPlayer/size=large/track=${id}/`)).text();
      const d = JSON.parse(new DOMParser().parseFromString(page, 'text/html')
        .querySelector('[data-player-data]').dataset.playerData);
      if (d?.tracks?.length) send('sale', { id, albumOnly: !d.linkback_action && !!d.album_id });
    } catch (_) { /* inconnu : on n'affirme rien */ }
  }

  function jump(step) {
    let i = (cur ? cur.index : 0) + step;
    while (tracks[i] && !tracks[i].playable) i += step;
    if (tracks[i]) start(i);
  }

  // Le clavier va au lecteur dès qu'on clique dedans : on renvoie les raccourcis à l'app.
  document.addEventListener('keydown', (e) => {
    if (!active || e.ctrlKey || e.metaKey || e.altKey || e.target.matches?.('input, textarea')) return;
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', ' ', 'a', 'A'].includes(e.key)) return;
    e.preventDefault(); e.stopImmediatePropagation();
    send('key', { key: e.key });
  }, true);

  window.addEventListener('message', (e) => {
    if (e.source !== window.parent || e.origin !== appOrigin) return;
    const m = e.data;
    if (m?.source !== 'snips-app') return;
    if (m.type !== 'check') active = true;
    if (m.count) config = { count: m.count, length: m.length };
    if (m.type === 'play') start(m.index || 0);
    if (m.type === 'check') { checkSale(m.id); return; }
    if (m.type === 'pause') audio()?.pause();
  });

  send('ready', {
    album: { id: data.album_id, title: data.album_title, artist: data.artist, url: data.linkback }, tracks,
  });
})();
