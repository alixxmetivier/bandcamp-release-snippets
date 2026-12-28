// Relie la page de l'app à l'extension pour les likes (window.postMessage <-> background).
// App -> extension : like {jobs: [{key, url, type: 'album'|'track', id}]}
// Extension -> app : bridge-ready | like-result {key, result, detail} | like-end
(() => {
  const post = (type, data = {}) =>
    window.postMessage({ source: 'snips-ext', type, ...data }, location.origin);
  let running = false;

  window.addEventListener('message', async (e) => {
    if (e.source !== window || e.origin !== location.origin || e.data?.source !== 'snips-app') return;
    if (e.data.type === 'bridge?') { post('bridge-ready'); return; }
    // Un like touche le compte Bandcamp : uniquement en réponse directe à un clic dans l'app.
    if (e.data.type !== 'like' || running || !navigator.userActivation.isActive) return;
    running = true;
    for (const job of e.data.jobs || []) {     // un par un, au rythme d'une personne
      let r;
      try { r = await chrome.runtime.sendMessage({ type: 'like', job }); }
      catch (_) { r = { result: 'error', detail: "l'extension a été rechargée : recharge cette page" }; }
      post('like-result', { key: job.key, result: r?.result || 'error', detail: r?.detail });
      if (r?.result !== 'done') break;         // au premier souci, on n'insiste pas
      await new Promise(ok => setTimeout(ok, 1500));
    }
    running = false;
    post('like-end');
  });
  post('bridge-ready');
})();
