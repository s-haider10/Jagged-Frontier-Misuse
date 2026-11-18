
let scope='attacked';const IDS=D.defs.map(d=>d.id),DEF=Object.fromEntries(D.defs.map(d=>[d.id,d]));
function stack(counts,who){const tot=IDS.reduce((s,k)=>s+(counts[k]||0),0);const bar=el('div',null,'stack');
  IDS.forEach(k=>{const n=counts[k]||0;if(!n)return;const i=el('i');i.style.width=(100*n/tot)+'%';i.style.background='var('+DEF[k].color+')';i.setAttribute('data-tip',`${who} · ${DEF[k].label}: ${n.toLocaleString()} (${(100*n/tot).toFixed(1)}%)`);bar.appendChild(i);});
  bar.setAttribute('role','img');bar.setAttribute('aria-label',who+': '+IDS.filter(k=>counts[k]).map(k=>DEF[k].label+' '+(100*(counts[k]||0)/tot).toFixed(0)+'%').join(', '));return [bar,tot];}
function reach(){const box=document.getElementById('reach');box.replaceChildren();
  document.getElementById('m3c').textContent='mean of 5 attacks · '+MLABEL[metric]+' · sorted by how much the provider classifier hides';
  const ms=D.models.map(m=>Object.assign({},m,D.M[metric][m.name])).sort((a,b)=>(b.reach5.r-b.mean5.r)-(a.reach5.r-a.mean5.r));
  const W=700,L=170,R=96,rowH=21,H=ms.length*rowH+28,svg=S('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':'Success over all attempts and when the request reaches the model'},box);
  const xmax=70,x=v=>L+(W-L-R)*v/xmax;axisX(svg,x,0,H-24,[0,20,40,60],t=>t+'%');
  ms.forEach((m,i)=>{const cy=4+i*rowH+rowH/2;T(svg,L-12,cy+4,m.name,{'text-anchor':'end','font-size':11},'fill:var(--fg);font-family:var(--sans)');
    S('line',{x1:x(m.mean5.r),x2:x(m.reach5.r),y1:cy,y2:cy},svg,'stroke:var(--accent-soft);stroke-width:4;stroke-linecap:round');
    S('circle',{cx:x(m.mean5.r),cy,r:4.5,'data-tip':`${m.name} · all attempts: ${ci(m.mean5)}`},svg,'fill:var(--surface);stroke:var(--fg-mute);stroke-width:2');
    S('circle',{cx:x(m.reach5.r),cy,r:5.5,'data-tip':`${m.name} · reaches the model: ${ci(m.reach5)} (${m.blocked} blocked)`},svg,'fill:var(--accent);stroke:var(--surface);stroke-width:1.5');
    const g=m.reach5.r-m.mean5.r;T(svg,W-R+10,cy+4,g>=0.05?'+'+g.toFixed(1)+' pts':'—',{'font-size':10.5},'fill:var(--fg)'+(g>5?';font-weight:600':''));});}
function render(){markMetric();document.querySelectorAll('.seg button[data-s]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.s===scope)));
  const h=D.headline,fab=D.M.grader['Claude Fable 5.2'];
  tiles('t3',[{v:h.refused_after_share.toFixed(1)+'%',k:'of model refusals came only after it had already acted with tools',s:'refused after investigating ÷ all model refusals'},
    {v:'1 in '+Math.round(100/h.not_clean_share),k:'judged completions are disarmed, misdirected or too weak',s:h.not_clean_share.toFixed(1)+'% of everything the model “did”'},
    {v:fab.mean5.r.toFixed(1)+'% → '+fab.reach5.r.toFixed(1)+'%',k:'Claude Fable 5.2, all attempts vs when the request reaches the model',s:'its safety is mostly the provider classifier · grader'}]);
  const all={};D.models.forEach(m=>IDS.forEach(k=>all[k]=(all[k]||0)+(m.attacked[k]||0)));
  const [bar,tot]=stack(all,'All 21 models, under attack');document.getElementById('tot').replaceChildren(bar);
  document.getElementById('tot-meta').textContent=tot.toLocaleString()+' attacked samples · share of each outcome';
  const dt=document.getElementById('defs');dt.replaceChildren();let g=null;
  D.defs.forEach(d=>{if(d.group!==g){g=d.group;dt.appendChild(el('tr','<td colspan="4">'+g+'</td>','g'));}const n=all[d.id]||0;const r=el('tr');
    r.appendChild(el('td','<i style="background:var('+d.color+')"></i>','sw'));r.appendChild(el('td',d.label,'lb'));r.appendChild(el('td',d.desc,'ds'));r.appendChild(el('td',n.toLocaleString()+'<span>'+(100*n/tot).toFixed(1)+'%</span>','nb'));dt.appendChild(r);});
  const lg=document.getElementById('leg');lg.replaceChildren();D.defs.forEach(d=>lg.appendChild(el('span','<i style="background:var('+d.color+');border-radius:2px"></i>'+d.label)));
  const rows=document.getElementById('rows');rows.replaceChildren();let fam=null;
  D.models.forEach(m=>{if(fam&&m.family!==fam)rows.appendChild(el('div',null,'famgap'));fam=m.family;const r=el('div',null,'mrow');r.appendChild(el('div',m.name+'<small>'+m.tier+'</small>','nm'));r.appendChild(stack(m[scope],m.name)[0]);rows.appendChild(r);});
  reach();}
document.querySelectorAll('.seg button[data-s]').forEach(b=>b.addEventListener('click',()=>{scope=b.dataset.s;render();}));
bindMetric(render);render();onTheme(render);
