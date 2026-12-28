// Ouvre la page Bandcamp d'un like dans un onglet en arrière-plan, attend le verdict de like.js,
// puis ferme l'onglet. En cas de souci, l'onglet reste ouvert et passe devant.
const jobs = new Map();                        // tabId -> {job, finish}
const TIMEOUT_MS = 45000;

function validUrl(url) {
  try {
    const u = new URL(url);
    return u.protocol === 'https:' && u.hostname.endsWith('.bandcamp.com')
      && /^\/(album|track)\/[^/]+/.test(u.pathname) ? u : null;
  } catch (_) { return null; }
}

async function run(job) {
  const url = validUrl(job?.url);
  if (!url || !['album', 'track'].includes(job.type)) {
    return { result: 'error', detail: 'adresse non prise en charge, à liker à la main' };
  }
  url.hash = 'snips-like';                     // like.js reste inerte sur les autres pages
  const tab = await chrome.tabs.create({ url: 'about:blank', active: false });
  const verdict = await new Promise((finish) => {
    jobs.set(tab.id, { job, finish });
    setTimeout(() => finish({ result: 'error', detail: 'pas de réponse de la page Bandcamp' }), TIMEOUT_MS);
    chrome.tabs.update(tab.id, { url: url.href });
  });
  jobs.delete(tab.id);
  if (verdict.result === 'done') await chrome.tabs.remove(tab.id).catch(() => {});
  else await chrome.tabs.update(tab.id, { active: true }).catch(() => {});
  return verdict;
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (msg.type === 'like') { run(msg.job).then(reply); return true; }
  const entry = jobs.get(sender.tab?.id);
  if (msg.type === 'job?') reply(entry?.job || null);
  if (msg.type === 'verdict') entry?.finish({ result: msg.result, detail: msg.detail });
});
chrome.tabs.onRemoved.addListener((id) =>
  jobs.get(id)?.finish({ result: 'error', detail: 'onglet fermé avant la fin' }));
