(()=>{
'use strict';
/* LaifuDreams conversion events v1.4
   Adds begin_checkout for DIRECT Payhip checkout links (product pages, Lifetime Pass).
   Keeps v1.3 behaviour for /go/payhip/... links, view_item and consent gating. */
const CHECKOUT_HOSTS=new Set(['shop.laifudreams.com','payhip.com','www.payhip.com']);
const allowed=()=>window.DreamsConsent?.get()?.analytics===true && !!document.getElementById('dreams-ga4') && typeof window.gtag==='function';
const recent=new Map();
const emit=(name,item,extra)=>{
  if(!allowed())return;
  const stamp=name+'|'+item.item_id,now=Date.now();
  if(recent.has(stamp)&&now-recent.get(stamp)<1500)return; /* one event per physical click */
  recent.set(stamp,now);
  window.gtag('event',name,Object.assign({currency:'USD',value:item.price,items:[{...item,quantity:1}]},extra||{}));
};
const packages={phone:{item_id:'pocket_star',item_name:'Pocket Star',price:19.99},single:{item_id:'solo_star',item_name:'Solo Star',price:29.99},multi:{item_id:'whole_mood',item_name:'Whole Mood',price:44.99}};
/* Payhip product key -> item, for pages that have no product data attributes. */
const byKey={z3cps:{item_id:'lifetime_pass',item_name:'Lifetime Wallpaper Pass',price:99},S2nEY:packages.phone,Gtzko:packages.single,s4Ccu:packages.multi};
const script=document.currentScript;
const product=script&&script.dataset.productId&&Number.isFinite(Number(script.dataset.price))?{item_id:script.dataset.productId,item_name:script.dataset.productName,price:Number(script.dataset.price)}:null;
let viewed=false;
function view(){if(product&&!viewed&&allowed()){viewed=true;emit('view_item',product);}}
window.addEventListener('dreams:consent',()=>queueMicrotask(view));view();
function payhipKey(u){
  const q=u.searchParams.get('link');
  if(u.pathname==='/buy'&&q&&/^[A-Za-z0-9_-]{1,80}$/.test(q))return q;
  const m=/^\/b\/([A-Za-z0-9_-]{1,80})\/?$/.exec(u.pathname);
  return m?m[1]:'';
}
function onClick(e){
  if(e.defaultPrevented||!allowed())return;
  const a=e.target.closest&&e.target.closest('a[href]');if(!a)return;
  let u;try{u=new URL(a.href,location.href);}catch{return;}
  if(u.origin===location.origin){
    const m=/^\/go\/payhip\/custom\/(phone|single|multi)$/.exec(u.pathname);
    if(m)emit('begin_checkout',packages[m[1]]);
    else if(product&&/^\/go\/payhip\/product\/\d+$/.test(u.pathname))emit('begin_checkout',product);
    return;
  }
  if(u.protocol!=='https:'||!CHECKOUT_HOSTS.has(u.hostname.toLowerCase()))return;
  const key=payhipKey(u);if(!key)return;
  const item=byKey[key]||product;
  if(item)emit('begin_checkout',item,{payhip_key:key});
}
document.addEventListener('click',onClick);
document.addEventListener('auxclick',e=>{if(e.button===1)onClick(e);});
})();
