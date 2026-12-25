const C='steli-v1';
const JSPDF='https://cdnjs.cloudflare.com/ajax/libs/jspdf/2.5.1/jspdf.umd.min.js';
const ver=t=>(t.match(/const VER='([^']+)'/)||[])[1];
// зберегти свіжу сторінку, а ту, що була, лишити як запасну
async function keep(n){const c=await caches.open(C),b=await n.text();if(!ver(b))return;const o=await c.match('./');if(o){const a=await o.text();if(ver(a)&&ver(a)!==ver(b))await c.put('./prev',new Response(a,{headers:{'Content-Type':'text/html; charset=utf-8'}}))}await c.put('./',new Response(b,{headers:{'Content-Type':'text/html; charset=utf-8'}}))}
self.addEventListener('install',e=>{self.skipWaiting();e.waitUntil(Promise.all([fetch('./').then(n=>n.ok?keep(n):0).catch(()=>{}),caches.open(C).then(c=>c.add(new Request(JSPDF,{mode:'no-cors'}))).catch(()=>{})]))});
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('fetch',e=>{const q=e.request;if(q.method!=='GET')return;const u=new URL(q.url);
  if(u.href===JSPDF){e.respondWith(caches.match(JSPDF).then(r=>r||fetch(q).then(n=>{const cp=n.clone();caches.open(C).then(c=>c.put(JSPDF,cp));return n})));return}
  if(u.origin!==location.origin)return;
  if(q.mode==='navigate'||u.pathname.endsWith('/')||u.pathname.endsWith('/index.html')){
    if(u.searchParams.get('prev')){e.respondWith(caches.open(C).then(c=>c.match('./prev')).then(r=>r||fetch('./')));return}
    e.respondWith(fetch(q).then(n=>{if(n.ok&&!u.searchParams.has('u'))e.waitUntil(keep(n.clone()).catch(()=>{}));return n}).catch(()=>caches.open(C).then(c=>c.match('./')).then(r=>r||Response.error())))}});
