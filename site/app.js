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
  const scan=d.latest_scan||{};
  document.querySelector('#universe-count').textContent=`${scan.universe_size||50} stocks`;
  const scanText=scan.date
    ? `${scan.universe_name||'NIFTY 50'} · ${scan.symbols_scanned||0}/${scan.universe_size||50} symbols scanned · ${scan.setup_candidates||0} candidate stocks · ${scan.ai_reviews||0} AI reviews · ${scan.ai_review_deferred||0} deferred by the review cap · ${scan.buy_signals||0} approved paper signals · ${scan.paper_fills||0} fills this run.`
    : 'The current Nifty 50 universe is configured for the next run. The latest published journal may predate that expanded scan.';
  const bySetup=Object.entries(scan.by_strategy||{}).map(([name,n])=>`${esc(name)}: ${n}`).join(' · ');
  const dataErrors=(scan.data_errors||[]).map(e=>`${esc(e.symbol)}: ${esc(e.error)}`).join('<br>');
  document.querySelector('#scan-summary').innerHTML=`<p>${esc(scanText)}</p>${bySetup?`<p>Matched setups · ${bySetup}</p>`:''}${dataErrors?`<details><summary>Data/API skips (${scan.data_errors.length})</summary><p>${dataErrors}</p></details>`:''}`;
  const mcx=d.market_context||{}, regime=document.querySelector('#market-regime');
  if(mcx.close&&mcx.sma50){const bullish=mcx.close>mcx.sma50&&mcx.sma20>mcx.sma50;regime.className=`pill ${bullish?'buy':'no'}`;regime.textContent=bullish?'NIFTY TREND UP':'NIFTY TREND WEAK';regime.title=`Nifty ${fmt(mcx.close)} · 20D avg ${fmt(mcx.sma20)} · 50D avg ${fmt(mcx.sma50)}`;document.querySelector('#market-news').innerHTML=(d.market_news||[]).slice(0,6).map(n=>`<article class="signal"><div class="signal-top"><span class="signal-name">${esc(n.title)}</span><span class="micro">${esc(n.source||'')}</span></div><small class="muted">${esc(n.published||'')}</small></article>`).join('')||'<div class="empty">No market headlines retrieved.</div>'}else{regime.textContent=mcx.status||'No scan yet';document.querySelector('#market-news').innerHTML='<div class="empty">Market context appears after the first successful scan.</div>'}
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
  const tm=d.time_machine, aggregate=tm?.aggregate, mc=tm?.monte_carlo;
  if(aggregate){
    if(aggregate.trade_count){
      const tmcards=[['Historical trades',aggregate.trade_count,'20-day breakout replay'],['Win rate',pct(aggregate.win_rate_pct),'past breakout setups'],['Expectancy',`${aggregate.expectancy_r>=0?'+':''}${Number(aggregate.expectancy_r).toFixed(2)}R`,'net of estimated costs'],['Profit factor',aggregate.profit_factor??'—','gross wins / gross losses'],['Positive scenario odds',mc?pct(mc.probability_positive_pct):'—',mc?`${mc.replays.toLocaleString()} paths · next ${mc.future_trades} trades`:'no scenarios'],['Scenario return range',mc?.return_5_95_pct?`${mc.return_5_95_pct[0]}% to ${mc.return_5_95_pct[1]}%`:'—','5th to 95th percentile']];
      document.querySelector('#time-machine').innerHTML=tmcards.map(c=>`<div class="metric"><span>${c[0]}</span><strong>${c[1]}</strong><em>${c[2]}</em></div>`).join('');
      document.querySelector('#time-machine-note').textContent=`${tm.interpretation||'Historical scenarios only.'} Sample: ${mc?.historical_sample_trades||aggregate.trade_count} past trades. ${mc?.warning||''} Portfolio overlap, cross-stock correlation, corporate actions and real-world market impact are simplified.`;
    }else{
      document.querySelector('#time-machine-note').textContent='No historical 20-day breakout trades qualified in this replay sample. The table compares all four rule sets; zero trades is a valid result.';
    }
  }
  const historical=tm?.strategies||{};
  document.querySelector('#time-machine-strategies').innerHTML=Object.values(historical).map(x=>{const a=x.aggregate||{};return `<tr><td>${esc(x.name||'')}</td><td>${a.trade_count||0}</td><td>${a.trade_count?pct(a.win_rate_pct):'—'}</td><td>${a.expectancy_r==null?'—':`${a.expectancy_r>=0?'+':''}${Number(a.expectancy_r).toFixed(2)}R`}</td><td>${a.profit_factor??'—'}</td></tr>`}).join('');
  document.querySelector('#signals').innerHTML=signals.slice().reverse().slice(0,50).map(s=>{const p=s.plan||{};const buy=p.decision==='BUY';const approved=buy&&['PENDING_NEXT_OPEN','PAPER_FILLED'].includes(s.status);const checks=s.strategy_checks||[];const evidence=(p.evidence||[]).map(x=>`<li>${esc(x)}</li>`).join('');const ruleDetails=checks.length?`<details><summary>Rule checks (${checks.length} setups)</summary>${checks.map(c=>`<div class="rule-check"><strong>${c.eligible?'MATCH':'NO MATCH'} · ${esc(c.strategy)}</strong><ul>${(c.eligible?c.matched_rules:c.failed_rules||[]).map(x=>`<li>${esc(x)}</li>`).join('')}</ul></div>`).join('')}</details>`:'';const riskChecks=(p.risk_check_rejections||[]).length?`<details><summary>Why risk checks rejected this plan</summary><ul>${p.risk_check_rejections.map(x=>`<li>${esc(x)}</li>`).join('')}</ul></details>`:'';return `<article class="signal"><div class="signal-top"><span class="signal-name">${esc(s.symbol)} <span class="micro">${esc(s.date||'')}</span></span><span class="pill ${approved?'buy':'no'}">${esc(s.status||p.decision||'RESEARCH')}</span></div><p>${esc(p.reasoning||'')}</p>${evidence?`<ul class="evidence">${evidence}</ul>`:''}<div class="signal-grid"><span>Setup <b>${esc(p.setup||'—')}</b></span><span>Confidence <b>${p.confidence??s.confidence??'—'}%</b></span>${buy?`<span>Entry <b>${fmt(p.entry_price)}</b></span><span>Stop <b>${fmt(p.stop_loss)}</b></span><span>Target <b>${fmt(p.target_price)}</b></span><span>Trail <b>${p.trailing_atr_multiple} ATR</b></span>`:''}</div>${ruleDetails}${riskChecks}${p.news_assessment?`<details><summary>News and risk notes</summary><p>${esc(p.news_assessment)} ${esc(p.invalidation||'')}</p><ul>${(s.news||[]).map(n=>`<li>${esc(n.title)} <small>${esc(n.source)}</small></li>`).join('')}</ul></details>`:''}</article>`}).join('')||'<div class="empty">No scan records yet.</div>';
  document.querySelector('#history-rows').innerHTML=positions.slice().reverse().map(p=>`<tr><td>${esc(p.entry_date||'')}</td><td class="symbol">${esc(p.symbol)}</td><td>${esc(p.strategy||'')}</td><td>${fmt(p.entry)}</td><td>${p.exit?fmt(p.exit):'Open'}</td><td>${esc(p.exit_reason||p.status)}</td><td class="${Number(p.pnl_inr)>=0?'pos':'neg'}">${p.pnl_inr==null?'—':fmt(p.pnl_inr)}</td></tr>`).join('');
  draw(daily,Number(d.starting_capital_inr||100000));
}
function draw(points,capital){const box=document.querySelector('#equity-chart');if(points.length<2){box.innerHTML='<div class="empty">Daily performance will appear here after multiple scans.</div>';return}const vals=points.map(p=>Number(p.equity_inr)),min=Math.min(...vals,capital),max=Math.max(...vals,capital),range=max-min||1,w=700,h=180,pad=14;const coords=vals.map((v,i)=>`${pad+i*(w-2*pad)/(vals.length-1)},${h-pad-(v-min)*(h-2*pad)/range}`).join(' ');box.innerHTML=`<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="Paper equity curve"><line x1="${pad}" y1="${h-pad-(capital-min)*(h-2*pad)/range}" x2="${w-pad}" y2="${h-pad-(capital-min)*(h-2*pad)/range}" stroke="#637894" stroke-dasharray="4 5"/><polyline points="${coords}" fill="none" stroke="#55d6be" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/><text x="${pad}" y="14" fill="#91a5c1" font-size="11">${fmt(max)}</text><text x="${pad}" y="${h-2}" fill="#91a5c1" font-size="11">${fmt(min)}</text></svg>`}
function esc(v){return String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
document.querySelector('#reload').addEventListener('click',loadDashboard);loadDashboard();
