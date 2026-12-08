// Sber snimku HA pro replay (spustit v konzoli prohlizece na otevrenem HA, prihlaseny admin).
// INGRESS = cesta HADS ingress, napr. '/api/hassio_ingress/<token>/' (z adresy iframe HADS).
// Vysledek: window.__all (JSON). Ulozit jako ha_snapshot.json. Obsahuje soukroma data – NIKDY necommitovat.
const INGRESS = '/api/hassio_ingress/XXXX/';
const h = document.querySelector('home-assistant').hass; const o = {}; const err = {};
const ws = async (k, m) => { try { o[k] = await h.callWS(m) } catch (e) { err[k] = String(e.message || e.code || e) } };
const sup = async (k, ep) => { try { o[k] = await h.callWS({type: 'supervisor/api', endpoint: ep, method: 'get'}) } catch (e) { err[k] = String(e.message || e.code || e) } };
await ws('states', {type: 'get_states'});
for (const [k, t] of [['entities', 'config/entity_registry/list'], ['devices', 'config/device_registry/list'], ['areas', 'config/area_registry/list'],
  ['floors', 'config/floor_registry/list'], ['labels', 'config/label_registry/list'], ['entries', 'config_entries/get'],
  ['repairs', 'repairs/list_issues'], ['syslog', 'system_log/list'], ['config', 'get_config']]) await ws(k, {type: t});
for (const [k, ep] of [['info', '/info'], ['supervisor', '/supervisor/info'], ['core', '/core/info'], ['os', '/os/info'], ['host', '/host/info'],
  ['addons', '/addons'], ['resolution', '/resolution/info'], ['backups', '/backups'], ['dns', '/dns/info'], ['jobs', '/jobs/info'], ['network', '/network/info']]) await sup(k, ep);
o.addon_info = {};
for (const a of (o.addons && o.addons.addons) || []) { try { const i = await h.callWS({type: 'supervisor/api', endpoint: '/addons/' + a.slug + '/info', method: 'get'}); delete i.long_description; delete i.schema; delete i.translations; o.addon_info[a.slug] = i } catch (e) {} }
try { o.hads_readiness = await fetch(INGRESS + 'api/readiness').then(r => r.json()) } catch (e) { err.rd = String(e) }
try { o.hads_cases = await fetch(INGRESS + 'api/cases').then(r => r.json()) } catch (e) { err.cases = String(e) }
try { o.hads_export = await fetch(INGRESS + 'api/export.txt').then(r => r.text()) } catch (e) { err.export = String(e) }
o._err = err; window.__all = JSON.stringify(o); window.__all.length
