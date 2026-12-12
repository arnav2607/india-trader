const fmt = n => new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:0}).format(Number(n||0));
const pct = n => `${Number(n||0).toFixed(1)}%`;
const dataUrl = 'data/dashboard.json';
async function loadDashboard(){
  const notice=document.querySelector('#notice');
  try{
    const res=await fetch(`${dataUrl}?v=${Date.now()}`,{cache:'no-store'});
    if(!res.ok) throw new Error('Scanner data is not available yet.');
    const d=await res.json(); render(d);
    notice.hidden=true;
  }catch(e){notice.textContent='Scanner output is not published yet. The daily scan needs to complete before the dashboard can show signals and paper results.';}
}
function render(d){
  document.querySelector('#updated').textContent=d.last_run?`Last scan ${new Date(d.last_run).toLocaleString()}`:'Waiting for first scan';
  const positions=d.positions||[], signals=d.signals||[], daily=d.daily||[];
  const open=positions.filter(p=>p.status==='OPEN'), closed=positions.filter(p=>p.status==='CLOSED');
  const realized=closed.reduce((a,p)=>a+Number(p.pnl_inr||0),0);
  const wins=closed.filter(p=>Number(p.pnl_inr)>0).length;
  const feePct=Number(d.estimated_charges_pct_per_side||0)/100;
  const unreal=open.reduce((a,p)=>a+(Number(p.mark||p.entry)-Number(p.entry))*p.qty-Number(p.entry_fee||0)-Number(p.mark||p.entry)*p.qty*feePct,0);
  const capital=Number(d.starting_capital_inr||100000), ret=Number(d.equity_inr||0)-capital;
  let peak=capital,maxDd=0;for(const p of daily){const v=Number(p.equity_inr);peak=Math.max(peak,v);if(peak)maxDd=Math.max(maxDd,(peak-v)/peak*100)}
  const grossWin=closed.filter(p=>p.pnl_inr>0).reduce((a,p)=>a+Number(p.pnl_inr),0),grossLoss=Math.abs(closed.filter(p=>p.pnl_inr<0).reduce((a,p)=>a+Number(p.pnl_inr),0));
  const cards=[['Paper equity',fmt(d.equity_inr),'cash + marked positions'],['Total return',`${ret>=0?'+':''}${fmt(ret)}`,`${pct(ret/capital*100)} from start`],['Realized P&L',fmt(realized),`${closed.length} closed trades · PF ${grossLoss? (grossWin/grossLoss).toFixed(2):'—'}`],['Open P&L',fmt(unreal),`${open.length} open positions`],['Win rate',closed.length?pct(wins/closed.length*100):'—',`${wins} wins of ${closed.length}`],['Max drawdown',pct(maxDd),'peak to trough']];
  document.querySelector('#metrics').innerHTML=cards.map(c=>`<div class="metric"><span>${c[0]}</span><strong class="${Number(String(c[1]).replace(/[^\d.-]/g,''))<0?'neg':''}">${c[1]}</strong><em>${c[2]}</em></div>`).join('');
  document.querySelector('#open-count').textContent=open.length;
  document.querySelector('#open-rows').innerHTML=open.map(p=>`<tr><td class="symbol">${esc(p.symbol)}</td><td>${p.qty}</td><td>${fmt(p.entry)}</td><td>${fmt(p.mark)}</td><td>${fmt(p.stop)}</td><td>${fmt(p.target)}</td><td class="${(p.mark-p.entry)>=0?'pos':'neg'}">${fmt((p.mark-p.entry)*p.qty)}</td></tr>`).join('');
  document.querySelector('#empty-open').hidden=open.length>0;
  const by={};
  for(const p of positions){const k=p.strategy||'Unlabelled';const s=by[k]||(by[k]={closed:0,wins:0,pnl:0,open:0});if(p.status==='CLOSED'){s.closed++;s.wins+=p.pnl_inr>0?1:0;s.pnl+=Number(p.pnl_inr||0)}else s.open++}
  const entries=Object.entries(by).sort((a,b)=>b[1].pnl-a[1].pnl);
  document.querySelector('#strategy-rows').innerHTML=entries.map(([k,s])=>`<tr><td>${esc(k)}</td><td>${s.closed}</td><td>${s.closed?pct(s.wins/s.closed*100):'—'}</td><td class="${s.pnl>=0?'pos':'neg'}">${fmt(s.pnl)}</td><td>${s.open}</td></tr>`).join('');
  document.querySelector('#empty-strategy').hidden=entries.length>0;
  document.querySelector('#signals').innerHTML=signals.slice().reverse().slice(0,30).map(s=>{const p=s.plan||{};const buy=p.decision==='BUY';return `<article class="signal"><div class="signal-top"><span class="signal-name">${esc(s.symbol)} <span class="micro">${esc(s.date||'')}</span></span><span class="pill ${buy?'buy':'no'}">${esc(s.status||p.decision||'RESEARCH')}</span></div><p>${esc(p.reasoning||'')}</p><div class="signal-grid"><span>Setup <b>${esc(p.setup||'—')}</b></span><span>Confidence <b>${p.confidence??s.confidence??'—'}%</b></span>${buy?`<span>Entry <b>${fmt(p.entry_price)}</b></span><span>Stop <b>${fmt(p.stop_loss)}</b></span><span>Target <b>${fmt(p.target_price)}</b></span><span>Trail <b>${p.trailing_atr_multiple} ATR</b></span>`:''}</div>${p.news_assessment?`<details><summary>News and risk notes</summary><p>${esc(p.news_assessment)} ${esc(p.invalidation||'')}</p><ul>${(s.news||[]).map(n=>`<li>${esc(n.title)} <small>${esc(n.source)}</small></li>`).join('')}</ul></details>`:''}</article>`}).join('')||'<div class="empty">No scan records yet.</div>';
  document.querySelector('#history-rows').innerHTML=positions.slice().reverse().map(p=>`<tr><td>${esc(p.entry_date||'')}</td><td class="symbol">${esc(p.symbol)}</td><td>${esc(p.strategy||'')}</td><td>${fmt(p.entry)}</td><td>${p.exit?fmt(p.exit):'Open'}</td><td>${esc(p.exit_reason||p.status)}</td><td class="${Number(p.pnl_inr)>=0?'pos':'neg'}">${p.pnl_inr==null?'—':fmt(p.pnl_inr)}</td></tr>`).join('');
  draw(daily,Number(d.starting_capital_inr||100000));
}
function draw(points,capital){const box=document.querySelector('#equity-chart');if(points.length<2){box.innerHTML='<div class="empty">Daily performance will appear here after multiple scans.</div>';return}const vals=points.map(p=>Number(p.equity_inr)),min=Math.min(...vals,capital),max=Math.max(...vals,capital),range=max-min||1,w=700,h=180,pad=14;const coords=vals.map((v,i)=>`${pad+i*(w-2*pad)/(vals.length-1)},${h-pad-(v-min)*(h-2*pad)/range}`).join(' ');box.innerHTML=`<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="Paper equity curve"><line x1="${pad}" y1="${h-pad-(capital-min)*(h-2*pad)/range}" x2="${w-pad}" y2="${h-pad-(capital-min)*(h-2*pad)/range}" stroke="#637894" stroke-dasharray="4 5"/><polyline points="${coords}" fill="none" stroke="#55d6be" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/><text x="${pad}" y="14" fill="#91a5c1" font-size="11">${fmt(max)}</text><text x="${pad}" y="${h-2}" fill="#91a5c1" font-size="11">${fmt(min)}</text></svg>`}
function esc(v){return String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
document.querySelector('#reload').addEventListener('click',loadDashboard);loadDashboard();
