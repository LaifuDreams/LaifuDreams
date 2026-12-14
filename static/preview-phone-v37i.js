(()=>{
 const upload=document.getElementById('ldq-upload'),uploadStatus=document.getElementById('ldq-upload-progress'),submit=document.getElementById('ldq-submit');
 if(upload&&uploadStatus&&submit){
   upload.addEventListener('submit',()=>{uploadStatus.hidden=false;submit.disabled=true;});
   window.addEventListener('pageshow',()=>{uploadStatus.hidden=true;submit.disabled=false;});
 }
 const overview=document.getElementById('ldq-overview'),status=document.getElementById('beta-status');
 const tracking=status&&['queued','running'].includes(status.dataset.state);
 if(!overview&&!tracking)return;
 let busy=false;
 const text=(id,value)=>{const el=document.getElementById(id);if(el&&el.textContent!==value)el.textContent=value;};
 const poll=async()=>{if(busy)return;busy=true;try{
   const path=tracking?'/preview-studio/beta/status':'/preview-studio/beta/queue';
   const r=await fetch(path,{cache:'no-store',credentials:'same-origin'});
   if(!r.ok){if(tracking&&r.status===404){text('ldq-note','This preview is no longer available. Refresh to recover an existing preview.');}return;}
   const j=await r.json();
   if(tracking&&['ready','failed'].includes(j.state)){location.reload();return;}
   text('ldq-availability',j.availability_label);text('ldq-counts',j.running+' generating · '+j.waiting+' waiting');
   text('ldq-current',j.current_finish_label?'Current preview: approximately '+j.current_finish_label+' remaining':'');
   text('ldq-shared',j.shared_busy?'The shared art engine is busy. Your turn will start automatically.':'');
   if(!tracking&&overview&&overview.dataset.accepting==='no'&&j.accepting){location.reload();return;}
   if(tracking){text('beta-status',j.label);text('ldq-stage',j.state==='queued'?'Waiting in queue':'Generating artwork');
     const progress=document.getElementById('ldq-progress');
     if(progress){if(Number.isFinite(j.progress_percent))progress.value=j.progress_percent;else progress.removeAttribute('value');}
     text('ldq-progress-label',j.state==='queued'?'Photo received · Waiting for your turn':Number.isFinite(j.progress_percent)?'Estimated generation progress: '+j.progress_percent+'%':'Creating your artwork · Timing unavailable');
     text('beta-position',j.state==='queued'?'Queue position #'+j.position+' · '+j.ahead+' ahead of you':'Your preview is being generated.');
     text('ldq-wait',j.wait_label?'Estimated time until your turn: '+j.wait_label:'');
     text('ldq-finish',j.finish_label?'Estimated time until ready: '+j.finish_label:'');
     text('ldq-elapsed',j.elapsed_seconds==null?'':'Current generation elapsed: '+Math.floor(j.elapsed_seconds/60)+' min '+j.elapsed_seconds%60+' sec');
     text('ldq-note',j.estimate_note||'');}
 }catch(e){if(tracking)text('ldq-note','Connection interrupted. Your request is still private; status will retry automatically.');}finally{busy=false;}};
 poll();setInterval(poll,tracking?4000:10000);
})();
