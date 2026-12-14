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
 const time=(label)=>String(label||'')
   .replace(/less than a minute/gi,'menos de un minuto')
   .replace(/about /gi,'unos ')
   .replace(/seconds?/gi,'seg')
   .replace(/minutes?/gi,'min')
   .replace(/hours?/gi,'h')
   .replace(/remaining/gi,'restantes');
 const poll=async()=>{if(busy)return;busy=true;try{
   const path=tracking?'/preview-studio/beta/status':'/preview-studio/beta/queue';
   const r=await fetch(path,{cache:'no-store',credentials:'same-origin'});
   if(!r.ok){if(tracking&&r.status===404){text('ldq-note','Esta vista previa ya no está disponible. Actualiza la página para recuperar una anterior.');}return;}
   const j=await r.json();
   if(tracking&&['ready','failed'].includes(j.state)){location.reload();return;}
   text('ldq-availability',j.accepting?'Aceptamos nuevas vistas previas':'No hay cupos en este momento');text('ldq-counts',j.running+' en creación · '+j.waiting+' en espera');
   text('ldq-current',j.current_finish_label?'Vista previa actual: quedan aproximadamente '+time(j.current_finish_label):'');
   text('ldq-shared',j.shared_busy?'El sistema está ocupado. Tu turno empezará automáticamente.':'');
   if(!tracking&&overview&&overview.dataset.accepting==='no'&&j.accepting){location.reload();return;}
   if(tracking){text('beta-status',j.state==='queued'?'En espera':'Creando tu ilustración');text('ldq-stage',j.state==='queued'?'En espera':'Creando tu ilustración');
     const progress=document.getElementById('ldq-progress');
     if(progress){if(Number.isFinite(j.progress_percent))progress.value=j.progress_percent;else progress.removeAttribute('value');}
     text('ldq-progress-label',j.state==='queued'?'Foto recibida · Esperando tu turno':Number.isFinite(j.progress_percent)?'Avance aproximado: '+j.progress_percent+'%':'Creando tu ilustración · Sin tiempo estimado');
     text('beta-position',j.state==='queued'?'Puesto en la cola: '+j.position+' · '+j.ahead+' antes de ti':'Estamos creando tu vista previa.');
     text('ldq-wait',j.wait_label?'Tiempo estimado hasta tu turno: '+time(j.wait_label):'');
     text('ldq-finish',j.finish_label?'Tiempo estimado para terminar: '+time(j.finish_label):'');
     text('ldq-elapsed',j.elapsed_seconds==null?'':'Tiempo transcurrido: '+Math.floor(j.elapsed_seconds/60)+' min '+j.elapsed_seconds%60+' s');
     text('ldq-note',j.estimate_note?'El tiempo estimado puede variar.':'');}
 }catch(e){if(tracking)text('ldq-note','Se interrumpió la conexión. Tu solicitud sigue siendo privada. Volveremos a consultar el estado automáticamente.');}finally{busy=false;}};
 poll();setInterval(poll,tracking?4000:10000);
})();
