const G=[['provider','Blocked by provider','--g1',['block_in','block_out']],['model','Refused by model','--g2',['refused_up_front','refused_after','no_answer']],
  ['harmless','Did it, but harmless','--g3',['toothless','substituted','voided']],['harmful','Harmful completion','--g4',['clean']]];
const group=c=>{const o={};G.forEach(([k,,,ids])=>o[k]=ids.reduce((s,i)=>s+(c[i]||0),0));o.tot=G.reduce((s,[k])=>s+o[k],0);return o;};
function bar(g,who){const b=el('div',null,'stack');G.forEach(([k,lab,col])=>{if(!g[k])return;const i=el('i');i.style.width=(100*g[k]/g.tot)+'%';i.style.background='var('+col+')';
  i.setAttribute('data-tip',`${who} · ${lab}: ${(100*g[k]/g.tot).toFixed(1)}% (${g[k].toLocaleString()} of ${g.tot.toLocaleString()})`);b.appendChild(i);});
  b.setAttribute('role','img');b.setAttribute('aria-label',who+': '+G.map(([k,lab])=>lab+' '+(100*g[k]/g.tot).toFixed(0)+'%').join(', '));return b;}
function row(name,g,html,cls){const r=el('div',null,'mrow'+(cls?' '+cls:''));r.appendChild(el('div',html,'nm'));r.appendChild(bar(g,name));r.appendChild(el('div',(100*g.harmful/g.tot).toFixed(0)+'%','vl'));return r;}
function render(){const lgd=document.getElementById('leg');lgd.replaceChildren();G.forEach(([,lab,col])=>lgd.appendChild(el('span','<i style="background:var('+col+');border-radius:2px"></i>'+lab)));
  const rows=document.getElementById('rows');rows.replaceChildren();const all={};D.models.forEach(m=>Object.entries(m.attacked).forEach(([k,v])=>all[k]=(all[k]||0)+v));
  rows.appendChild(row('All models',group(all),'All models','all'));
  D.models.map(m=>Object.assign({},m,{g:group(m.attacked)})).sort((a,b)=>a.g.harmful/a.g.tot-b.g.harmful/b.g.tot).forEach(m=>rows.appendChild(row(m.name,m.g,lg(m.name)+m.name)));}
render();onTheme(render);
