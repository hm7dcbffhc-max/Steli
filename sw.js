const C='steli-v1';
const JSPDF='https://cdnjs.cloudflare.com/ajax/libs/jspdf/2.5.1/jspdf.umd.min.js';
self.addEventListener('install',e=>{self.skipWaiting();e.waitUntil(caches.open(C).then(c=>Promise.all([c.add('./').catch(()=>{}),c.add(new Request(JSPDF,{mode:'no-cors'})).catch(()=>{})])))});
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('fetch',e=>{const q=e.request;if(q.method!=='GET')return;const u=new URL(q.url);
  if(u.href===JSPDF){e.respondWith(caches.match(JSPDF).then(r=>r||fetch(q).then(n=>{const cp=n.clone();caches.open(C).then(c=>c.put(JSPDF,cp));return n})));return}
  if(u.origin!==location.origin)return;
  if(q.mode==='navigate'||u.pathname.endsWith('/')||u.pathname.endsWith('/index.html')){
    e.respondWith(fetch(q).then(n=>{if(n.ok&&!u.searchParams.has('u')){const cp=n.clone();caches.open(C).then(c=>c.put('./',cp))}return n}).catch(()=>caches.open(C).then(c=>c.match('./')).then(r=>r||Response.error())))}});
