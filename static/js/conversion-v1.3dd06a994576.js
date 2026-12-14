(()=>{
'use strict';
const allowed=()=>window.DreamsConsent?.get()?.analytics===true && !!document.getElementById('dreams-ga4') && typeof window.gtag==='function';
const emit=(name,item)=>{if(allowed())window.gtag('event',name,{currency:'USD',value:item.price,items:[{...item,quantity:1}]});};
const packages={phone:{item_id:'pocket_star',item_name:'Pocket Star',price:19.99},single:{item_id:'solo_star',item_name:'Solo Star',price:29.99},multi:{item_id:'whole_mood',item_name:'Whole Mood',price:44.99}};
const script=document.currentScript;
const product=script.dataset.productId && Number.isFinite(Number(script.dataset.price)) ? {item_id:script.dataset.productId,item_name:script.dataset.productName,price:Number(script.dataset.price)}:null;
let viewed=false;
function view(){if(product && !viewed && allowed()){viewed=true;emit('view_item',product);}}
window.addEventListener('dreams:consent',()=>queueMicrotask(view));view();
document.addEventListener('click',e=>{if(e.defaultPrevented||!allowed())return;const a=e.target.closest('a[href]');if(!a)return;const u=new URL(a.href,location.href);if(u.origin!==location.origin)return;const m=/^\/go\/payhip\/custom\/(phone|single|multi)$/.exec(u.pathname);if(m)emit('begin_checkout',packages[m[1]]);else if(product && /^\/go\/payhip\/product\/\d+$/.test(u.pathname))emit('begin_checkout',product);});
})();
