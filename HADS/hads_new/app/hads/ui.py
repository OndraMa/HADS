PAGE = r"""<!doctype html>
<html lang="cs"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="csrf" content="__CSRF__"><title>HADS</title>
<style>
:root{--bg:#f5f6f4;--fg:#1c2427;--mut:#5b676b;--line:#d8ddda;--card:#fff;--ok:#1b6b3a;--warn:#8a5a00;--bad:#a02323;--acc:#1f4e5f}
@media (prefers-color-scheme:dark){:root{--bg:#161b1d;--fg:#e6ebe9;--mut:#9aa6a9;--line:#2c3538;--card:#1d2427;--ok:#6fcf97;--warn:#e0b04c;--bad:#ff8a80;--acc:#7fc4da}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:50rem;margin:0 auto;padding:1rem 1rem 3rem}
h1{font-size:1.4rem;margin:.2rem 0}
.bar{display:flex;gap:.6rem;align-items:center;flex-wrap:wrap;margin:.5rem 0 1rem}
button{font:inherit;padding:.5rem .9rem;border-radius:.4rem;border:1px solid var(--acc);background:var(--acc);color:var(--bg);cursor:pointer}
button.t{background:transparent;color:var(--fg);border-color:var(--line)}
button.t[aria-selected=true]{border-color:var(--acc);font-weight:600}
button:disabled{opacity:.55;cursor:wait}
button:focus-visible,summary:focus-visible{outline:3px solid var(--fg);outline-offset:2px}
.meta{color:var(--mut);font-size:.9rem}
.box{background:var(--card);border:1px solid var(--line);border-radius:.5rem;padding:.7rem 1rem;margin-bottom:.8rem}
.row{padding:.55rem 0;border-top:1px solid var(--line)}.row:first-child{border-top:0}
.lab{font-weight:600}.sum{color:var(--mut);font-size:.92rem;overflow-wrap:anywhere}
.ok{color:var(--ok)}.warn{color:var(--warn)}.bad{color:var(--bad)}
.chip{font-size:.8rem;border:1px solid var(--line);border-radius:1rem;padding:.05rem .5rem;margin-right:.3rem}
details>summary{cursor:pointer;list-style:none}
.chat{margin-top:1rem;border-top:1px solid var(--line);padding-top:.5rem}
.msg{margin:.4rem 0;padding:.5rem .6rem;border-radius:.5rem;background:var(--card);border:1px solid var(--line)}
.msg.user{margin-left:2rem}.msg.claude{margin-right:2rem}.msg.system{opacity:.8;font-size:.9em}
.msg .who{font-size:.8em;opacity:.7;margin-bottom:.2rem}.msg .txt{white-space:pre-wrap}
details>summary::-webkit-details-marker{display:none}
details.case>summary .arr{display:inline-block;width:1.2em;transition:transform .15s}
details.case[open]>summary .arr{transform:rotate(90deg)}
details.case>summary .meta{margin:4px 0 0 1.2em}
details.case .cbody{margin-top:10px;border-top:1px solid var(--line,#8884);padding-top:8px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.8rem;background:var(--bg);padding:.5rem;border-radius:.3rem;max-height:18rem;overflow:auto}
.lv{display:flex;flex-wrap:wrap;gap:.25rem;margin-top:.25rem}
textarea{width:100%;min-height:6rem;font:inherit;padding:.5rem;border-radius:.4rem;border:1px solid var(--line);background:var(--card);color:var(--fg)}
.acts{display:flex;flex-wrap:wrap;gap:.4rem;margin-top:.4rem}
h3{font-size:1rem;margin:.8rem 0 .2rem}
a{color:var(--acc)}
.prop{border:1px solid var(--line);border-radius:.4rem;padding:.5rem .7rem;margin:.4rem 0}
</style></head><body><main>
<h1>HADS</h1>
<div class="bar"><button id="go">Zkontrolovat znovu</button><span class="meta" id="when"></span></div>
<div class="bar" role="tablist" id="tabs"></div>
<div id="view"></div>
<script>
const SYM={ok:["✓","ok"],partial:["◐","warn"],absent:["–",""],forbidden:["!","bad"],notfound:["?","warn"],unavailable:["✕","bad"],timeout:["…","warn"],invalid:["!","warn"],error:["✕","bad"]};
const NAME={ok:"Úspěšně přečteno",partial:"Částečně připraveno",absent:"Nenalezeno v domácnosti",forbidden:"Chybí oprávnění",notfound:"Rozhraní nenalezeno",unavailable:"Zdroj nedostupný",timeout:"Vypršel čas",invalid:"Neplatná data",error:"Chyba zdroje"};
const SEV={high:["Vysoká","bad"],medium:["Střední","warn"],low:["Nízká",""],info:["Informativní",""]};
const LV={installed:"Nainstalováno",running:"Spuštěno",connected:"Připojeno",authenticated:"Ověřeno",catalog:"Katalog načten",read:"Čtení ověřeno"};
const csrf=document.querySelector('meta[name=csrf]').content;
const el=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e};
const when=t=>t?new Date(t*1000).toLocaleString('cs-CZ'):'?';
let D=null,C=null,TAB='pri';
const TABS=[['pri','Případy'],['hla','Nahlásit problém'],['dom','Nálezy'],['nas','Nástroje'],['apl','Aplikace'],['zdr','Zdroje'],['sys','Zátěž'],['his','Historie']];
function tabs(){const b=document.getElementById('tabs');b.replaceChildren();
 TABS.forEach(([k,l])=>{const x=el('button','t',l);x.setAttribute('role','tab');x.setAttribute('aria-selected',k===TAB);x.onclick=()=>{TAB=k;tabs();if(k==='his')load();else view()};b.append(x)})}
function line(r){const [s,c]=SYM[r.state]||["?","warn"];const row=el('div','row');
 const h=el('div');h.append(el('span','lab '+c,s+' '),el('span','lab',r.label+' '),el('span','meta',(NAME[r.state]||r.state)+(r.http_status?' (HTTP '+r.http_status+')':'')));
 row.append(h);if(r.summary)row.append(el('div','sum',r.summary));return row}
function det(r){if(!r.detail)return null;const d=el('details');d.append(el('summary','meta','technický detail'));
 d.append(el('pre',null,JSON.stringify(r.detail,null,1)));return d}
const TS={pass:['✓','ok','ověřeno'],fail:['✕','bad','selhalo'],warn:['!','warn','neshoda'],skip:['○','','neověřeno']};
const VC={'ověřeno':'ok','ověřeno částečně':'warn','ověřeno s upozorněním':'warn','chyba':'bad','nelze ověřit':'warn'};
function testView(t){const w=el('details');w.open=true;
 const c=t.counts||{};w.append(el('summary','lab '+(VC[t.verdict]||''),`Test ${when(t.ts)}: ${t.verdict} (✓ ${c.pass||0}, ✕ ${c.fail||0}, ! ${c.warn||0}, ○ ${c.skip||0})`));
 t.checks.forEach(x=>{const [s,cl,nm]=TS[x.state]||['?','',''];const r=el('div','row');
  const h=el('div');h.append(el('span','lab '+cl,s+' '),el('span','lab',x.label+' '),el('span','meta',nm+(x.ms?' · '+x.ms+' ms':'')));r.append(h);
  if(x.call)r.append(el('div','meta','Volání: '+x.call));if(x.expect)r.append(el('div','meta','Očekáváno: '+x.expect));
  r.append(el('div','sum','Výsledek: '+x.got));w.append(r)});return w}
async function runTest(k){const r=await fetch('api/tools/test',{method:'POST',headers:{'X-HADS-CSRF':csrf,'Content-Type':'application/json'},body:JSON.stringify({tool:k})});
 if(r.status===409){document.getElementById('when').textContent='Právě běží jiná kontrola.';return}poll()}

const ST_CL={'vyšetřuje se':'warn','návrh připraven':'warn','bez návrhu':'','čeká na zálohu':'warn','provádí se':'warn','ruční zásah':'warn','nevyřešeno':'bad','vyřešeno':'ok','zavřeno':''};
const RISK={low:['nízké riziko','ok'],medium:['střední riziko','warn'],high:['vysoké riziko','bad']};
async function post(u,b){const r=await fetch(u,{method:'POST',headers:{'X-HADS-CSRF':csrf,'Content-Type':'application/json'},body:JSON.stringify(b||{})});
 let j={};try{j=await r.json()}catch(e){}if(!r.ok)msg(j.error||('HTTP '+r.status));return {ok:r.ok,j}}
function msg(t){document.getElementById('when').textContent=t}
function list(arr){const u=el('ul');(arr||[]).forEach(x=>u.append(el('li',null,typeof x==='string'?x:JSON.stringify(x))));return u}
function link(href){const a=el('a',null,href.replace(/^https?:\/\//,'').slice(0,90));a.href=href;a.target='_blank';a.rel='noopener noreferrer';return a}
function hyp(h,who){const b=el('div','prop');b.append(el('div','lab',(who?who+': ':'')+h.cause),el('div','meta','Jistota: '+(h.confidence||'?')));
 if((h.because||[]).length){b.append(el('div','meta','Na čem to stojí:'),list(h.because))}
 if((h.manual||[]).length){b.append(el('div','meta','Ruční kroky:'),list(h.manual))}
 if(h.verify)b.append(el('div','meta','Ověření: '+h.verify));
 if((h.rejected||[]).length){b.append(el('div','meta warn','Odmítnuté návrhy (nejsou v katalogu nebo neplatné): '+h.rejected.join('; ')))}
 if((h.sources||[]).length){const s=el('div','meta','Zdroje: ');h.sources.forEach(x=>{if(/^https?:/.test(x)){s.append(link(x),document.createTextNode(' '))}});b.append(s)}
 return b}
function propView(p,c){const b=el('div','prop');const [rl,rc]=RISK[p.risk]||['',''];
 const h=el('div');h.append(el('span','lab',p.label+' '),el('span','chip '+rc,rl),el('span','chip',p.reversible?'vratné':'nevratné'));if(p.backup)h.append(el('span','chip warn','před opravou záloha HABS'));b.append(h);
 b.append(el('div','meta',`Provede: ${p.tool} · návrh: ${p.origin} · stav: ${p.status}`+(p.decided_by?` (${p.decided_by})`:'')));
 if(p.why)b.append(el('div','sum',p.why));if(p.note)b.append(el('div','sum warn',p.note));
 const a=el('div','acts');
 if(['navrženo','selhalo','čeká na zálohu'].includes(p.status)){const pv=el('button','t','Náhled změny');const po=el('pre');po.style.display='none';
  pv.onclick=async()=>{if(po.style.display==='block'){po.style.display='none';return}po.textContent='Připravuji náhled…';po.style.display='block';
   try{po.textContent=(await (await fetch('api/proposals/preview?id='+p.id)).json()).text}catch(e){po.textContent='Náhled se nepodařil.'}};
  a.append(pv);b.append(po)}
 const dec=async(d,extra)=>{if(d==='approve'&&!confirm(`Provést: ${p.label}?\nRiziko: ${rl}${p.backup?'\nPřed opravou se spustí záloha HABS.':''}${p.reversible?'':'\nTuto opravu nelze vrátit.'}`))return;
  const r=await post('api/proposals/decide',Object.assign({id:p.id,decision:d},extra||{}));if(r.ok)poll()};
 if(p.status==='navrženo'||p.status==='selhalo'||p.status==='vráceno'){const x=el('button',null,p.status==='selhalo'?'Zkusit znovu':p.status==='vráceno'?'Provést znovu':'Schválit');x.onclick=()=>dec('approve');a.append(x);
  const y=el('button','t','Zamítnout');y.onclick=()=>dec('reject');const z=el('button','t','Udělám ručně');z.onclick=()=>dec('manual');a.append(y,z)}
 if(p.status==='čeká na zálohu'){const x=el('button',null,'Zkusit znovu se zálohou HABS');x.onclick=()=>dec('approve');
  const y=el('button','t','Pokračovat se zálohou HA');y.onclick=()=>dec('approve',{ha_backup:true});const z=el('button','t','Zamítnout');z.onclick=()=>dec('reject');a.append(x,y,z)}
 if(p.status==='zamítnuto'||p.status==='ručně'){const u=el('button','t','Vrátit rozhodnutí');u.title='Návrh se vrátí do stavu „navrženo“ a můžeš rozhodnout znovu.';
  u.onclick=()=>dec('undo');a.append(u)}
 if(a.children.length)b.append(a);return b}
const DRAFT={};
function chatView(c){const box=el('div','chat');box.append(el('h3',null,'Chat s Claudem k tomuto případu'));
 const busy=(C.chat_busy||[]).includes(c.id),msgs=c.chat||[],used=msgs.filter(m=>m.role==='user').length,max=C.chat_max||12;
 if(!msgs.length)box.append(el('div','meta','Napiš, co o případu víš („senzor nepotřebuju“, „zařízení je vypnuté záměrně“) nebo se zeptej proč a co dál. Claude odpoví a může navrhnout opravu – provede se až po tvém schválení.'));
 msgs.forEach(m=>{const d=el('div','msg '+m.role);d.append(el('div','who',m.role==='user'?'Ty':m.role==='claude'?'Claude':'HADS'));
  d.append(el('div','txt',m.text));const mt=m.meta||{};
  if(m.role==='claude'){const info=[`${(+mt.usd||0).toFixed(3)} USD`,`${mt.s||'?'} s`];if(mt.searches)info.push(`${mt.searches}× web`);
   if(mt.added)info.push(`nových návrhů: ${mt.added} (níže v Návrzích oprav)`);d.append(el('div','meta',info.join(' · ')));
   (mt.rejected||[]).forEach(x=>d.append(el('div','meta warn','Návrh odmítnut kontrolou HADS: '+x)));
   if(mt.sources&&mt.sources.length){const s=el('div','meta');s.textContent='Zdroje: '+mt.sources.join(' ');d.append(s)}
   if(mt.case==='očekávané'&&!['zavřeno'].includes(c.status)){const k=el('button','t','Zavřít jako očekávané');
    k.onclick=async()=>{if(c.incident_key)await post('api/incidents/ignore',{key:c.incident_key,ignore:true});await post('api/cases/close',{id:c.id});load()};d.append(k)}
   if(mt.case==='vyřešeno'&&!['zavřeno'].includes(c.status)){const k=el('button','t','Zavřít případ');k.onclick=async()=>{await post('api/cases/close',{id:c.id});load()};d.append(k)}}
  box.append(d)});
 if(busy)box.append(el('div','meta','Claude odpovídá…'));
 const t=el('textarea');t.maxLength=2000;t.placeholder='Zpráva pro Clauda k tomuto případu';t.value=DRAFT[c.id]||'';t.style.minHeight='4rem';
 t.oninput=()=>{DRAFT[c.id]=t.value};t.dataset.chat=c.id;
 const s=el('button',null,'Odeslat');s.disabled=busy||!C.ai.configured||used>=max;
 s.onclick=async()=>{const txt=t.value.trim();if(!txt)return;s.disabled=true;const r=await post('api/cases/chat',{case_id:c.id,text:txt});
  if(r.ok){DRAFT[c.id]='';poll()}else{let e='';try{e=(await r.json()).error}catch(x){}alert(e||'Odeslání se nepodařilo');s.disabled=false}};
 box.append(t);const a=el('div','acts');a.append(s,el('span','meta',` zbývá ${Math.max(0,max-used)} z ${max} zpráv`));box.append(a);return box}
function candBtn(c,x){const bt=el('button','t',`${x.name||x.id}${x.area?' · '+x.area:''}${x.integration?' · '+x.integration:''}${x.model?' · '+x.model:''}`);
 bt.title=(x.why||[]).join('; ');bt.onclick=async()=>{bt.disabled=true;const r=await post('api/cases/subject',{id:c.id,kind:x.kind,subject:x.id});
  if(r.ok)poll();else{let e='';try{e=(await r.json()).error}catch(z){}alert(e||'Nepodařilo se');bt.disabled=false}};
 const w=el('div','prop');w.append(bt);if((x.why||[]).length)w.append(el('div','meta',x.why.join(' · ')));return w}
function pickerView(c,cands){const box=el('div');(cands||[]).forEach(x=>box.append(candBtn(c,x)));
 const row=el('div','acts');const q=el('input');q.placeholder='Napiš název zařízení, místnost nebo entitu';q.style.minWidth='16rem';
 const go=el('button','t','Hledat');const out=el('div');
 go.onclick=async()=>{if(!q.value.trim())return;go.disabled=true;out.replaceChildren(el('div','meta','Hledám…'));
  try{const r=await fetch('api/subject_search?q='+encodeURIComponent(q.value));const d=await r.json();out.replaceChildren();
   (d.candidates||[]).forEach(x=>out.append(candBtn(c,x)));if(!(d.candidates||[]).length)out.append(el('div','meta','Nic nenalezeno.'))}
  catch(e){out.replaceChildren(el('div','meta bad','Hledání selhalo'))}go.disabled=false};
 q.onkeydown=e=>{if(e.key==='Enter')go.onclick()};row.append(q,go);box.append(row,out);return box}
function subjView(c){const res=(c.subjects&&c.subjects.resolution)||null;const w=el('div','box');
 if(!res){w.append(el('div','meta','Starší případ bez rozpoznání zařízení – klikni Znovu vyšetřit.'));return w}
 const ch=res.chosen;const cands=(res.candidates||[]).filter(x=>!ch||x.id!==ch.id);
 if(ch){const how=res.pinned?'vybral jsi ty':ch.by==='Claude'?'vybral Claude (HADS si nebyl jistý)':'jistota '+res.confidence;
  w.append(el('div','lab',`Zařízení: ${ch.name||ch.id}${ch.area?' · '+ch.area:''}${ch.integration?' · '+ch.integration:''}`),el('div','meta',how+((ch.why||[]).length?' · '+ch.why.join(' · '):'')));
  const d=el('details');d.append(el('summary','meta','Vybrat jiné zařízení'));d.append(pickerView(c,cands));w.append(d)}
 else{w.append(el('div','lab warn',res.candidates&&res.candidates.length?'Nevím jistě, které zařízení myslíš – vyber ho:':'Zařízení jsem podle popisu nenašel – vyhledej ho:'));
  if(res.ai_error)w.append(el('div','meta','Claude nerozhodl: '+res.ai_error));w.append(pickerView(c,cands))}
 if((res.types||[]).length||(res.symptoms||[]).length)w.append(el('div','meta','Z popisu: '+[...(res.types||[]),...(res.symptoms||[]).map(x=>({unavailable:'nedostupné',stale:'nemění se',wrong_value:'špatná hodnota',unexpected:'samo se změnilo',no_command:'nereaguje'}[x]||x))].join(', ')));
 return w}
let OPEN=new Set();try{OPEN=new Set(JSON.parse(localStorage.getItem('hads_open')||'[]'))}catch(e){}
function saveOpen(){try{localStorage.setItem('hads_open',JSON.stringify([...OPEN]))}catch(e){}}
function caseView(c){const w=el('details','box case');w.open=OPEN.has(c.id);
 w.ontoggle=()=>{w.open?OPEN.add(c.id):OPEN.delete(c.id);saveOpen()};
 const sm=el('summary');const hy0=(c.hypotheses||[])[0]||(c.ai&&c.ai.cause?c.ai:null);const np=(c.proposals||[]).filter(p=>p.status==='navrženo').length;
 sm.append(el('span','arr','▸'),el('span','chip '+(ST_CL[c.status]||''),c.status),el('span','lab',c.title));
 const gone=c.incident&&c.incident.status!=='open'&&!['vyřešeno','zavřeno'].includes(c.status);
 if(gone)sm.append(el('span','chip ok','už se neprojevuje'));else if(np&&!['zavřeno'].includes(c.status))sm.append(el('span','chip warn',np===1?'1 návrh čeká':`${np} návrhy čekají`));
 sm.append(el('div','meta',(c.source==='hlášení'?'Tvé hlášení':'Nález HADS')+' · '+when(c.updated)+(hy0?' · '+String(hy0.cause).slice(0,140)+(String(hy0.cause).length>140?'…':''):'')));
 w.append(sm);const b=el('div','cbody');w.append(b);
 if(gone){const t=x=>new Date(x*1000).toLocaleTimeString('cs-CZ',{hour:'2-digit',minute:'2-digit'});
  b.append(el('div','sum ok',`Zdroj nález naposledy hlásil v ${t(c.incident.last_seen)}, od ${t(c.incident.recovered_at||c.incident.last_seen)} se neprojevuje – nejspíš vyřešeno mimo HADS. `+
   (c.auto_close_at?`Případ se sám zavře v ${t(c.auto_close_at)}, nebo ho zavři hned.`:'Pokud je to vyřešené, případ zavři.')+' Návrhy níže už nejspíš nejsou potřeba.'))}
 b.append(el('div','meta',`${c.source==='hlášení'?'Tvé hlášení':'Nález HADS'} · založeno ${when(c.created)} · aktualizováno ${when(c.updated)}`));
 if(c.source==='hlášení'&&c.text)b.append(el('div','sum','„'+c.text+'“'));
 const subj=(c.subjects&&c.subjects.entities)||[];
 if(c.source==='hlášení'&&c.status!=='vyšetřuje se')b.append(subjView(c));
 if(subj.length)b.append(el('div','meta','Entity v důkazech: '+subj.join(', ')));
 const rel=(c.subjects&&c.subjects.related)||[];if(rel.length)b.append(el('div','meta','Související nálezy z dalších zdrojů: '+rel.map(r=>r.title).join('; ')));
 if((c.sources_used||[]).length){const s=el('div','lv');s.append(el('span','meta','Prošel jsem: '));c.sources_used.forEach(x=>s.append(el('span','chip ok','✓ '+x)));b.append(s)}
 if(c.status==='vyšetřuje se')b.append(el('div','meta warn','Sbírám důkazy a hledám příčinu…'));
 const hy=c.hypotheses||[];b.append(el('h3',null,'Příčina'));
 if(hy.length)hy.forEach(x=>b.append(hyp(x,'HADS')));else if(c.status!=='vyšetřuje se')b.append(el('div','meta','Známé vzorce na tento případ nesedí.'));
 const ai=c.ai;if(ai){if(ai.error)b.append(el('div','sum bad','Claude: '+ai.error));else if(ai.cause)b.append(hyp(ai,'Claude'));
  if(ai._meta)b.append(el('div','meta',`Claude: ${ai._meta.model||''}, ${ai._meta.searches} hledání na webu, cena ${(+ai._meta.usd).toFixed(3)} USD, ${ai._meta.s} s`))}
 if(C&&C.ai){const x=el('button','t',ai&&ai.cause?'Vyšetřit s Claudem znovu':'Vyšetřit s Claudem (web, GitHub, fórum)');
  x.disabled=!C.ai.configured||c.status==='vyšetřuje se';x.onclick=async()=>{const r=await post('api/cases/ai',{case_id:c.id});if(r.ok)poll()};
  b.append(el('div','acts'));b.lastChild.append(x);if(!C.ai.configured)b.append(el('div','meta','Claude API klíč není zadaný v nastavení aplikace.'))}
 const ps=c.proposals||[];b.append(el('h3',null,'Návrhy oprav'));
 if(ps.length)ps.forEach(p=>b.append(propView(p,c)));else b.append(el('div','meta','Žádný návrh, který by HADS uměl provést sám. Postupuj podle ručních kroků výše.'));
 (c.executions||[]).forEach(x=>{const e=el('div','prop');e.append(el('div','lab','Průběh opravy: '+x.state));
  x.steps.forEach(s=>e.append(el('div','sum '+(s.ok===true?'ok':s.ok===false?'bad':''),`${s.ok===true?'✓':s.ok===false?'✕':'○'} ${s.step}: ${s.detail}`)));
  const p=ps.find(q=>q.id===x.proposal_id);if(p&&p.reversible&&['hotovo','neověřeno'].includes(x.state)&&p.status!=='vráceno'){
   const rb=el('button','t','Vrátit tuto opravu');rb.onclick=async()=>{if(!confirm('Vrátit opravu „'+p.label+'“?'))return;const r=await post('api/executions/rollback',{id:x.id});if(r.ok)poll()};e.append(rb)}
  b.append(e)});
 if(c.report){b.append(el('h3',null,'Zpráva'));b.append(el('pre',null,c.report))}
 if(C&&C.ai)b.append(chatView(c));
 if(c.evidence){const d=el('details');d.append(el('summary','meta','všechny důkazy'));d.append(el('pre',null,JSON.stringify(c.evidence,null,1)));b.append(d)}
 if(['návrh připraven','bez návrhu','nevyřešeno'].includes(c.status)){const rb=el('button','t','Znovu vyšetřit');rb.onclick=async()=>{const r=await post('api/cases/rebuild',{id:c.id});if(r.ok)poll()};b.append(el('div','acts'));b.lastChild.append(rb)}
 if(!['zavřeno'].includes(c.status)){const x=el('button','t','Zavřít případ');x.onclick=async()=>{const r=await post('api/cases/close',{id:c.id});if(r.ok)load()};b.append(el('div','acts'));b.lastChild.append(x)}
 if(['zavřeno','vyřešeno'].includes(c.status)){const x=el('button','t','Znovu otevřít');x.title='Případ se vrátí mezi otevřené; čekající návrhy pak můžeš schválit.';
  x.onclick=async()=>{const r=await post('api/cases/reopen',{id:c.id});if(r.ok)load()};b.append(el('div','acts'));b.lastChild.append(x)}
 return w}
function aiLine(){if(!C||!C.ai)return '';return C.ai.configured?`Claude (${C.ai.model}): tento měsíc ${C.ai.spent.toFixed(2)} z ${C.ai.limit.toFixed(2)} USD, ${C.ai.calls} vyšetření.`:'Claude není nastavený: HADS vyšetřuje jen podle známých vzorců. API klíč doplníš v nastavení aplikace.'}
function view(){const v=document.getElementById('view');v.replaceChildren();if(!D)return;
 const res=(D.latest&&D.latest.results)||[];
 if(TAB==='pri'){const cs=(C&&C.cases)||[];const top=el('div','box');
  const op=cs.filter(c=>!['vyřešeno','zavřeno'].includes(c.status));
  top.append(el('div','lab',op.length?`Otevřené případy: ${op.length}`:'Žádný otevřený případ'),el('div','meta',aiLine()));
  const nb=el('button',null,'Nahlásit problém');nb.onclick=()=>{TAB='hla';tabs();view()};
  const ea=el('button','t','Rozbalit vše');ea.onclick=()=>{cs.forEach(c=>OPEN.add(c.id));saveOpen();view()};
  const ca=el('button','t','Sbalit vše');ca.onclick=()=>{OPEN.clear();saveOpen();view()};
  top.append(el('div','acts'));top.lastChild.append(nb,ea,ca);v.append(top);
  op.forEach(c=>v.append(caseView(c)));const done=cs.filter(c=>['vyřešeno','zavřeno'].includes(c.status));
  if(done.length){const d=el('details','box');d.append(el('summary','lab',`Vyřešené a zavřené (${done.length})`));done.forEach(c=>d.append(caseView(c)));v.append(d)}
 }else if(TAB==='hla'){const b=el('div','box');b.append(el('div','lab','Co se stalo?'),el('div','meta','Napiš to jako člověku, např. „nesvítí světlo v kuchyni“ nebo „od rána nejde topení v obýváku“. HADS dohledá entitu, zařízení, logy a nástroje, najde příčinu a navrhne opravu.'));
  const t=el('textarea');t.maxLength=1000;const g=el('button',null,'Nahlásit a vyšetřit');
  g.onclick=async()=>{g.disabled=true;const r=await post('api/report',{text:t.value});g.disabled=false;if(r.ok){t.value='';TAB='pri';tabs();poll()}};
  b.append(t,el('div','acts'));b.lastChild.append(g);b.append(el('div','meta',aiLine()));v.append(b)}
 else if(TAB==='his'){const ex=el('div','box');ex.append(el('div','lab','Export pro rozbor (zkušební)'),
   el('div','meta','Textový souhrn případů, nálezů, testů a auditu k prodiskutování mimo HADS. Jen čte – nic nemění, Clauda nevolá. Tajné údaje jsou maskované.'));
  const eb=el('button',null,'Vytvořit export');const out=el('div');
  eb.onclick=async()=>{eb.disabled=true;let txt='';try{txt=await (await fetch('api/export.txt',{cache:'no-store'})).text()}catch(e){txt='Export se nepodařil: '+e}eb.disabled=false;
   out.replaceChildren();const ta=el('textarea');ta.value=txt;ta.readOnly=true;ta.style.minHeight='16rem';ta.style.fontFamily='monospace';
   const cp=el('button','t','Kopírovat');cp.onclick=async()=>{try{await navigator.clipboard.writeText(txt);cp.textContent='Zkopírováno'}catch(e){ta.select();document.execCommand('copy');cp.textContent='Zkopírováno'}};
   const dl=el('button','t','Stáhnout .txt');dl.onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([txt],{type:'text/plain;charset=utf-8'}));
    a.download='hads_export_'+new Date().toISOString().slice(0,16).replace(/[-:T]/g,'')+'.txt';document.body.append(a);a.click();a.remove()};
   out.append(el('div','meta',`${txt.length.toLocaleString('cs-CZ')} znaků`),ta,el('div','acts'));out.lastChild.append(cp,dl)};
  ex.append(el('div','acts'));ex.lastChild.append(eb);ex.append(out);v.append(ex);
  const b=el('div','box');b.append(el('div','lab','Auditní záznam (každý zásah, schválení a zamítnutí)'));
  (D.audit||[]).forEach(a=>{const r=el('div','row');r.append(el('div','meta',when(a.ts)+' – '+a.what),el('div','sum',a.detail));b.append(r)});
  if(!(D.audit||[]).length)b.append(el('div','meta','Zatím žádné zásahy.'));v.append(b)}
 else if(TAB==='dom'){
  const open=(D.incidents||[]).filter(i=>i.status==='open'&&!i.ignored),recAll=(D.incidents||[]).filter(i=>i.status!=='open'&&!i.ignored),
   rec=recAll.filter(i=>Date.now()/1000-(i.recovered_at||i.last_seen)<48*3600).sort((a,b)=>(b.recovered_at||b.last_seen)-(a.recovered_at||a.last_seen)),ign=(D.incidents||[]).filter(i=>i.ignored);
  const top=el('div','box');
  top.append(el('div','lab',D.latest?(open.length?`Aktivních zjištění: ${open.length}`:'Žádné aktivní zjištění'):'Čekám na první kontrolu'));
  top.append(el('div','meta',D.latest?'Poslední kontrola: '+when(D.latest.finished):(D.running?'První kontrola právě probíhá, na pomalém Raspberry Pi to může trvat minutu.':'Zatím neproběhla žádná kontrola.')));
  top.append(el('div','meta','Nedostupný zdroj není důkaz, že je vše v pořádku. Takové mezery jsou na záložce Nástroje.'));
  v.append(top);
  const mk=(list,title,fold)=>{if(!list.length)return;const b=fold?el('details','box'):el('div','box');
   if(fold)b.append(el('summary','lab',`${title} (${list.length}) ▸`));else b.append(el('div','lab',title));
   list.forEach(i=>{const row=el('div','row');const [sl,sc]=SEV[i.severity]||["",""];
    const h=el('div');h.append(el('span','chip '+sc,sl),el('span','lab',i.title));row.append(h);
    row.append(el('div','sum',i.what));
    if(i.cause){const cz=el('div','meta','Příčina (případ #'+i.case_id+'): '+i.cause);cz.style.color='var(--fg)';row.append(cz)}
    row.append(el('div','meta',`První výskyt ${when(i.first_seen)}, poslední ${when(i.last_seen)}, zachyceno v ${i.occurrences} kontrolách`+(i.reopened?`, vrátilo se ${i.reopened}×`:'')+(i.status!=='open'?'. Aktuálně se neprojevuje, to ale není ověřená oprava.':'')));
    if(i.hint)row.append(el('div','sum',i.hint));
    const iv=el('button',null,'Vyšetřit');iv.onclick=async()=>{const r=await post('api/incidents/investigate',{key:i.key});if(r.ok){TAB='pri';tabs();poll()}};row.append(iv);
    const bt=el('button','t',i.ignored?'Znovu sledovat':'Je to očekávané, neukazovat');bt.onclick=async()=>{await fetch('api/incidents/ignore',{method:'POST',headers:{'X-HADS-CSRF':csrf,'Content-Type':'application/json'},body:JSON.stringify({key:i.key,ignore:!i.ignored})});await load()};row.append(bt);
    const d=el('details');d.append(el('summary','meta','důkazy a časová osa'));
    d.append(el('pre',null,JSON.stringify({dukazy:i.evidence,osa:i.timeline.map(t=>when(t.ts)+' – '+t.event)},null,1)));row.append(d);b.append(row)});v.append(b)};
  mk(open,'Co HADS zjistil');
  mk(rec,'Zmizelo za posledních 48 h'+(recAll.length>rec.length?` – starších ${recAll.length-rec.length} se neukazuje`:''),true);
  mk(ign,'Označeno jako očekávané',true);
 }else if(TAB==='nas'){
  const b=el('div','box');res.filter(r=>r.key.startsWith('tool:')).forEach(r=>{const row=line(r);
   const l=(r.detail&&r.detail.levels)||{};const lv=el('div','lv');
   Object.keys(LV).forEach(k=>lv.append(el('span','chip '+(l[k]?'ok':''),(l[k]?'✓ ':'✕ ')+LV[k])));
   row.append(lv);row.append(el('div','meta','Opravy: jen přes Případy, po tvém schválení.'));
   const k=r.key.slice(5),tt=(D.tests||{})[k];
   const bt=el('button','t','Otestovat'+(tt?' znovu':''));bt.onclick=()=>runTest(k);row.append(bt);
   if(tt&&D.latest&&tt.ts>D.latest.finished&&r.state!=='ok'&&tt.verdict.startsWith('ověřeno'))row.append(el('div','meta warn','Test je novější než poslední kontrola a dopadl lépe. Úrovně výše jsou ze starší kontroly, dej „Zkontrolovat znovu“.'));
   if(tt)row.append(testView(tt));else row.append(el('div','meta','Ještě netestováno tlačítkem: zelená značka výše znamená jen, že se data při kontrole přečetla.'));
   const d=det(r);if(d)row.append(d);b.append(row)});
  const all=el('button',null,'Otestovat všechny nástroje');all.onclick=()=>runTest('all');v.prepend(all);
  const rc=el('div','box');rc.append(el('div','lab','Doporučená nastavení pro plné pokrytí'),
   el('div','meta','Co je potřeba zapnout v HA-MCP, nativním MCP serveru a integracích, aby HADS uměl řešit co nejvíc případů bez nové verze. Jen čte.'));
  const rb=el('button','t','Zkontrolovat doporučená nastavení');const ro=el('div');
  rb.onclick=async()=>{rb.disabled=true;ro.replaceChildren(el('div','meta','Kontroluji…'));let d=null;try{d=await (await fetch('api/recommendations')).json()}catch(e){}
   rb.disabled=false;ro.replaceChildren();if(!d||!d.groups){ro.append(el('div','sum bad','Kontrola se nepodařila.'));return}
   d.groups.forEach(g=>{ro.append(el('h3',null,g.title));g.items.forEach(i=>{const r=el('div','row');
    r.append(el('div','lab',(i.ok===true?'✓ ':i.ok===false?'✕ ':'○ ')+i.label));r.append(el('div','sum '+(i.ok===true?'ok':i.ok===false?'bad':''),i.detail));
    if(i.why)r.append(el('div','meta',i.why));(i.how||[]).forEach(h=>r.append(el('div','sum','→ '+h)));ro.append(r)})})};
  rc.append(el('div','acts'));rc.lastChild.append(rb);rc.append(ro);v.append(rc);v.append(b)}
 else if(TAB==='apl'){const b=el('div','box');res.filter(r=>r.group==='aplikace').forEach(r=>{const row=line(r);const d=det(r);if(d)row.append(d);b.append(row)});
  if(!b.children.length)b.append(el('span','meta','Aplikace se nepodařilo přečíst.'));v.append(b)}
 else if(TAB==='zdr'){const b=el('div','box');res.filter(r=>r.group==='zaklad'||r.group==='core').forEach(r=>{const row=line(r);const d=det(r);if(d)row.append(d);b.append(row)});v.append(b)}
 else{const s=D.system||{},b=el('div','box');b.append(el('div','lab','Zátěž'));
  b.append(el('div','sum',`volná paměť ${s.mem_available_mib??'?'} z ${s.mem_total_mib??'?'} MiB; HADS používá ${s.hads_rss_mib??'?'} MiB; zátěž CPU ${s.load1!=null?s.load1.toFixed(2):'?'}; databáze ${s.db_kib} KiB; verze ${D.version}`));v.append(b)}}
async function load(){const r=await fetch('api/readiness');D=await r.json();
 try{C=await (await fetch('api/cases')).json()}catch(e){}
 if(TAB==='his'){try{D.audit=(await (await fetch('api/audit')).json()).audit}catch(e){}}
 document.getElementById('when').textContent=D.running?('Probíhá: '+(D.progress||'kontrola')):'';
 const fa=document.activeElement,fc=fa&&fa.dataset?fa.dataset.chat:null,pos=fc?fa.selectionStart:0;
 view();if(fc){const n=document.querySelector(`textarea[data-chat="${fc}"]`);if(n){n.focus();try{n.setSelectionRange(pos,pos)}catch(e){}}}
 const busy=(C&&(C.exec_running||(C.chat_busy||[]).length||(C.cases||[]).some(c=>['vyšetřuje se','provádí se'].includes(c.status))));
 return D.running||busy}
const go=document.getElementById('go');
let POLLING=false;
async function poll(){if(POLLING)return;POLLING=true;try{
 for(let i=0;i<600;i++){let run=true;try{run=await load()}catch(e){}
  const r=!!(D&&D.running);go.disabled=r;go.textContent=r?'Kontroluji…':'Zkontrolovat znovu';if(!run)break;await new Promise(r=>setTimeout(r,3000))}}finally{POLLING=false}}
go.onclick=async()=>{const r=await fetch('api/readiness/run',{method:'POST',headers:{'X-HADS-CSRF':csrf}});
 if(r.status===429){document.getElementById('when').textContent='Chvíli počkej a zkus to znovu.';return}
 poll()};
tabs();load().then(run=>{if(run)poll()});
</script></main></body></html>"""
