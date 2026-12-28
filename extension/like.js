// Sur une page d'album ou de morceau ouverte par background.js : clique sur le bouton wishlist,
// comme l'utilisateur le ferait, après avoir vérifié que c'est la bonne page.
(async () => {
  if (location.hash !== '#snips-like') return;
  const job = await chrome.runtime.sendMessage({ type: 'job?' });
  if (!job) return;                            // page ouverte par l'utilisateur, pas par l'app
  const verdict = (result, detail) => chrome.runtime.sendMessage({ type: 'verdict', result, detail });
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  const json = (sel, attr) => {
    try { return JSON.parse(document.querySelector(sel)?.getAttribute(attr)); } catch (_) { return null; }
  };

  const item = json('script[data-tralbum]', 'data-tralbum');
  if (!item) return verdict('challenge', 'Bandcamp demande une vérification, ou la page n\'existe plus');
  const blob = json('#pagedata', 'data-blob');
  if (blob?.identities && !blob.identities.fan) return verdict('login', 'connecte-toi à Bandcamp dans ce navigateur');

  // Un morceau dont on ne connaît que l'album : on suit le lien du morceau.
  if (job.type === 'track' && item.item_type === 'album') {
    const link = item.trackinfo?.find(t => (t.track_id || t.id) === job.id)?.title_link;
    if (!link) return verdict('error', 'morceau introuvable dans cet album');
    location.href = new URL(link, location.origin).pathname + '#snips-like';
    return;
  }
  if (item.item_type !== job.type || (job.id && item.id !== job.id)) {
    return verdict('error', 'la page ne correspond pas à ce que tu as liké');
  }

  const visible = (sel) => {
    const n = document.querySelector(sel);
    return !!n && getComputedStyle(n).visibility !== 'hidden' && n.getClientRects().length > 0;
  };
  const owned = () => visible('#wishlisted-msg') || visible('#purchased-msg');
  for (let i = 0; i < 40 && !owned() && !visible('#wishlist-msg'); i++) await sleep(250);
  if (owned()) return verdict('done', 'déjà fait');
  if (!visible('#wishlist-msg')) return verdict('error', 'bouton wishlist introuvable');
  const button = document.querySelector('#wishlist-msg a') || document.querySelector('#wishlist-msg');
  if (job.type === 'track' && /\balbum\b/i.test(button.title)) return verdict('album-only', 'ce morceau n\'est pas vendu seul');
  await sleep(800);                            // laisse la page brancher ses boutons
  button.click();
  for (let i = 0; i < 40; i++) {
    await sleep(250);
    if (owned()) { await sleep(700); return verdict('done'); }   // laisse partir la requête
  }
  verdict('error', 'Bandcamp n\'a pas confirmé l\'ajout');
})();
