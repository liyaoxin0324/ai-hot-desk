/* AI热点助手安卓版业务逻辑：采集/列表/报告/待办日历/节日卡。
   数据源与桌面版对齐：sources.json 的 124 个 RSS、60s 热榜、抖音/头条热榜、B站视频。
   原生桥 fetch 绕 CORS；浏览器预览时降级为 fetch（部分源会因 CORS 失败，属预期）。 */
'use strict';
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const strip = s => String(s ?? '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
const todayStr = (d = new Date()) => d.getFullYear() + '-' + String(d.getMonth()+1).padStart(2,'0') + '-' + String(d.getDate()).padStart(2,'0');
const store = {
  get(k, d) { try { const v = localStorage.getItem('ah_' + k); return v ? JSON.parse(v) : d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem('ah_' + k, JSON.stringify(v)); } catch {} }
};
let articles = store.get('articles', []);
let readIds = new Set(store.get('read', []));
let favIds = new Set(store.get('fav', []));
let laterIds = new Set(store.get('later', []));
let todos = store.get('todos', []);
let settings = Object.assign({theme:'spring', view:'card', srcLimit:36, apiBase:''}, store.get('settings', {}));
let searchHistory = store.get('searchHistory', []);
let curTab = '精选', shown = 10, query = '', reportKind = 'daily', todoKind = 'day';
let calCursor = new Date(); calCursor.setDate(1);
let selDate = todayStr();
const TABS = ['精选','热搜','视频','公众号','全部','收藏','稍后读','已读'];
const THEMES = {
  light:{label:'浅色',bg:'#EEF2F7',card:'#FFFFFF',border:'#DCE4EF',fg:'#0F172A',muted:'#64748B',accent:'#2563EB',soft:'#E3EDFD'},
  dark:{label:'深色',bg:'#0B1220',card:'#141E30',border:'#263650',fg:'#E6EDF7',muted:'#94A7C0',accent:'#5B9BFF',soft:'#1B2E4D'},
  spring:{label:'春绿',bg:'#E9F4EA',card:'#F8FCF8',border:'#C4DEC8',fg:'#17351F',muted:'#47634E',accent:'#2E7D32',soft:'#DCEFDE'},
  peach:{label:'浅桃红',bg:'#FBEAEA',card:'#FFF9F7',border:'#F0CFC8',fg:'#3D1F1F',muted:'#75504B',accent:'#C04A4A',soft:'#F9DEDC'},
  kraft:{label:'牛皮纸',bg:'#E7D9BE',card:'#F7F0DD',border:'#D3BE93',fg:'#3B2F1E',muted:'#68543A',accent:'#8F6224',soft:'#EFE1C2'},
  mist:{label:'雾蓝',bg:'#E4EDF5',card:'#F8FBFD',border:'#C3D5E5',fg:'#1C2F42',muted:'#4E6378',accent:'#3F719E',soft:'#D8E7F3'},
  lavender:{label:'薰衣草',bg:'#EBE6F6',card:'#FAF8FF',border:'#D2C7EA',fg:'#2E2447',muted:'#5B5178',accent:'#6D4FA8',soft:'#E2D9F4'}
};
function saveAll(){ store.set('articles',articles.slice(0,800)); store.set('read',[...readIds]);
  store.set('fav',[...favIds]); store.set('later',[...laterIds]); store.set('todos',todos);
  store.set('settings',settings); store.set('searchHistory',searchHistory); }
function toast(msg){ if(window.AndroidBridge){AndroidBridge.toast(msg);return;}
  const t=$('#toast'); t.textContent=msg; t.style.display='block';
  clearTimeout(t._h); t._h=setTimeout(()=>t.style.display='none',2200); }
function openUrl(url){ if(!url) return; if(window.AndroidBridge) AndroidBridge.openUrl(url); else window.open(url,'_blank'); }

/* ---------- 原生桥 fetch ---------- */
const pending = {}; let seq = 0;
window.__bridgeResolve = (id, payload) => { const p = pending[id]; if(!p) return; delete pending[id];
  try { const r = JSON.parse(payload); r.ok ? p.res(r.body) : p.rej(new Error(r.error||'fetch failed')); }
  catch(e){ p.rej(e); } };
function fetchText(url, referer){
  if(window.AndroidBridge) return new Promise((res,rej)=>{
    const id = 'f' + (++seq); pending[id] = {res,rej};
    setTimeout(()=>{ if(pending[id]){delete pending[id]; rej(new Error('timeout'));} }, 25000);
    AndroidBridge.fetchUrl(id, url, referer || '');
  });
  return fetch(url).then(r=>{ if(!r.ok) throw new Error('HTTP '+r.status); return r.text(); });
}
async function pool(items, n, fn){ const out=[]; let i=0;
  await Promise.all(Array.from({length:Math.min(n,items.length)}, async()=>{
    while(i<items.length){ const j=i++; try{ out[j]=await fn(items[j]); }catch{ out[j]=null; } } }));
  return out; }

/* ---------- 采集 ---------- */
function scoreOf(a){ let s = 5;
  const ageH = (Date.now() - (a.ts||Date.now()))/3600000;
  s += ageH < 6 ? 2.5 : ageH < 24 ? 1.8 : ageH < 72 ? 0.8 : 0;
  if(/AI|人工智能|大模型|GPT|Claude|Gemini|DeepSeek|OpenAI|芯片|机器人/i.test(a.title)) s += 1.6;
  if(a.heat) s += Math.min(1.5, Math.log10(a.heat+1)/3);
  if(a.cover) s += 0.3;
  return Math.min(10, Math.round(s*10)/10); }
function mkId(url,title){ let h=0; const s=url+'|'+title;
  for(let i=0;i<s.length;i++) h=(h*31 + s.charCodeAt(i))|0; return 'a'+(h>>>0).toString(36); }
function parseFeed(xml, src){
  const doc = new DOMParser().parseFromString(xml,'text/xml');
  const items = [...doc.querySelectorAll('item, entry')].slice(0,12);
  return items.map(it=>{
    const g = sel => { const el = it.querySelector(sel); return el ? el.textContent.trim() : ''; };
    let link = g('link');
    if(!link){ const l = it.querySelector('link[href]'); link = l ? l.getAttribute('href') : ''; }
    const descRaw = g('description') || g('summary') || g('content');
    let cover = '';
    const enc = it.getElementsByTagName('enclosure')[0];
    if(enc && /image/.test(enc.getAttribute('type')||'')) cover = enc.getAttribute('url')||'';
    if(!cover){ const m = descRaw.match(/<img[^>]+src=["']([^"']+)["']/i); if(m) cover = m[1]; }
    const date = g('pubDate') || g('published') || g('updated');
    const a = {id:mkId(link,g('title')), title:strip(g('title')), url:link, desc:strip(descRaw).slice(0,300),
      source:src.name, cat:'资讯', cover, ts: date ? (Date.parse(date)||Date.now()) : Date.now(), heat:0};
    a.score = scoreOf(a); return a;
  }).filter(a=>a.title && a.url);
}
async function fetchRss(){
  const srcs = (window.AHDATA.sources||[]).slice(0, settings.srcLimit);
  const res = await pool(srcs, 6, async s => parseFeed(await fetchText(s.url), s));
  return res.flatMap(x=>x||[]);
}
async function fetchSocial(){
  const out = [];
  const jobs = [
    ['微博热搜','https://60s.viki.moe/v2/weibo','https://60s.viki.moe/'],
    ['知乎热榜','https://60s.viki.moe/v2/zhihu','https://60s.viki.moe/']];
  for(const [name,url,ref] of jobs){ try{
    const j = JSON.parse(await fetchText(url,ref));
    for(const it of (j.data||[]).slice(0,15)){
      const a={id:mkId(it.url||'',it.title||''),title:it.title||'',url:it.url||'',desc:strip(it.description||''),
        source:name,cat:'热搜',cover:it.cover||'',ts:Date.now(),heat:Number(it.hot_value||it.heat||0)};
      a.score=scoreOf(a); if(a.title&&a.url) out.push(a); }
  }catch{} }
  try{ const j=JSON.parse(await fetchText('https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc','https://www.toutiao.com/'));
    for(const it of (j.data||[]).slice(0,12)){ const url=it.ClusterId?`https://www.toutiao.com/trending/${it.ClusterId}/`:(it.Url||'');
      const a={id:mkId(url,it.Title||''),title:it.Title||'',url,desc:'',source:'头条热榜',cat:'热搜',cover:'',ts:Date.now(),heat:Number(it.HotValue||0)};
      a.score=scoreOf(a); if(a.title&&a.url) out.push(a); } }catch{}
  try{ const j=JSON.parse(await fetchText('https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/','https://www.douyin.com/'));
    for(const it of ((j.data&&j.data.word_list)||[]).slice(0,10)){ const url='https://www.douyin.com/search/'+encodeURIComponent(it.word||'');
      const a={id:mkId(url,it.word||''),title:it.word||'',url,desc:'',source:'抖音热搜',cat:'热搜',cover:'',ts:Date.now(),heat:Number(it.hot_value||0)};
      a.score=scoreOf(a); if(a.title) out.push(a); } }catch{}
  return out;
}
async function fetchVideo(){
  const out=[];
  try{ const j=JSON.parse(await fetchText('https://api.bilibili.com/x/web-interface/popular?ps=20&pn=1','https://www.bilibili.com/'));
    for(const it of ((j.data&&j.data.list)||[])){ const url='https://www.bilibili.com/video/'+it.bvid;
      const a={id:mkId(url,it.title||''),title:it.title||'',url,desc:strip(it.desc||'').slice(0,200),
        source:'B站热门',cat:'视频',cover:(it.pic||'').replace(/^http:/,'https:'),ts:(it.pubdate||0)*1000||Date.now(),
        heat:Number((it.stat&&it.stat.view)||0)};
      a.score=scoreOf(a); if(a.title) out.push(a); } }catch{}
  return out;
}
let collecting=false;
async function collect(){
  if(collecting) return; collecting=true;
  $('#status').textContent='采集中… RSS / 热搜 / 视频';
  try{
    const [rss,social,video] = await Promise.all([fetchRss(),fetchSocial(),fetchVideo()]);
    const fresh=[...rss,...social,...video];
    const seen=new Map(articles.map(a=>[a.id,a]));
    for(const a of fresh) seen.set(a.id, Object.assign({}, seen.get(a.id)||{}, a));
    articles=[...seen.values()].sort((x,y)=>y.score-x.score || y.ts-x.ts).slice(0,800);
    saveAll(); shown=10; renderList(); renderReport();
    $('#status').textContent=`已采集 ${fresh.length} 条 · 共 ${articles.length} 条 · ${new Date().toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'})}`;
    toast(fresh.length?`采集完成 ${fresh.length} 条`:'采集无结果，检查网络后重试');
  }catch(e){ $('#status').textContent='采集失败：'+e.message; }
  collecting=false;
}

/* ---------- 列表 ---------- */
function visibleArticles(){
  let list = articles.slice();
  if(query){ const q=query.toLowerCase();
    list=list.filter(a=>(a.title+' '+a.desc+' '+a.source).toLowerCase().includes(q)); }
  else if(curTab==='精选') list=list.filter(a=>a.score>=7 && !readIds.has(a.id));
  else if(curTab==='热搜') list=list.filter(a=>a.cat==='热搜' && !readIds.has(a.id));
  else if(curTab==='视频') list=list.filter(a=>a.cat==='视频' && !readIds.has(a.id));
  else if(curTab==='公众号') list=list.filter(a=>a.cat==='公众号');
  else if(curTab==='全部') list=list.filter(a=>!readIds.has(a.id));
  else if(curTab==='收藏') list=list.filter(a=>favIds.has(a.id));
  else if(curTab==='稍后读') list=list.filter(a=>laterIds.has(a.id));
  else if(curTab==='已读') list=list.filter(a=>readIds.has(a.id));
  return list.sort((x,y)=>y.score-x.score || y.ts-x.ts);
}
function timeAgo(ts){ const h=(Date.now()-ts)/3600000;
  return h<1?Math.max(1,Math.round(h*60))+'分钟前':h<24?Math.round(h)+'小时前':Math.round(h/24)+'天前'; }
function cardHtml(a){
  const fav=favIds.has(a.id), lat=laterIds.has(a.id);
  const head = settings.view==='card' && a.cover
    ? `<img class="cover" src="${esc(a.cover)}" loading="lazy" onerror="this.remove()">` : '';
  return `<article class="card" data-id="${a.id}">${head}
    <div class="meta"><span class="badge">${esc(a.cat)}</span><span>${esc(a.source)}</span>
    <span class="score">${a.score.toFixed(1)}</span><span>${timeAgo(a.ts)}</span>${readIds.has(a.id)?'<span>已读</span>':''}</div>
    <div class="title">${esc(a.title)}</div>
    ${a.desc?`<div class="desc">${esc(a.desc)}</div>`:''}
    <div class="actions">
      <button data-act="open">打开原文</button>
      <button data-act="fav" class="${fav?'on':''}">${fav?'★ 已收藏':'☆ 收藏'}</button>
      <button data-act="later" class="${lat?'on':''}">${lat?'🕐 稍后读':'稍后读'}</button>
      <button data-act="todo">加待办</button>
    </div></article>`;
}
function renderTabs(){ $('#tabs').innerHTML=TABS.map(t=>
  `<button class="tab ${t===curTab&&!query?'on':''}" data-tab="${t}">${t}</button>`).join(''); }
function renderList(){
  renderTabs();
  const list=visibleArticles();
  $('#countInfo').textContent=query?`搜索「${query}」· ${list.length} 条`:`${curTab} · ${list.length} 条`;
  $('#btnView').textContent=settings.view==='card'?'列表视图':'卡片视图';
  const page=list.slice(0,shown);
  $('#list').innerHTML=page.length?page.map(cardHtml).join('')
    :`<div class="empty">${curTab==='公众号'
      ?'公众号视图暂无内容<br>到「设置」粘贴公众号文章链接存入，<br>完整公众号采集请用桌面版。'
      :'暂无内容<br>点右上角「↻ 采集」拉取最新热点'}</div>`;
  $('#btnMore').style.display=list.length>shown?'block':'none';
  renderHistory();
}
function renderHistory(){
  $('#historyChips').innerHTML=searchHistory.length
    ? searchHistory.map(h=>`<button class="chip" data-h="${esc(h)}">${esc(h)}</button>`).join('')
      +'<button class="chip" id="clearHist">清历史</button>' : '';
  const c=$('#clearHist'); if(c) c.onclick=()=>{searchHistory=[];saveAll();renderHistory();};
  document.querySelectorAll('[data-h]').forEach(b=>b.onclick=()=>{ $('#search').value=b.dataset.h; doSearch(b.dataset.h); });
}
function doSearch(q){ query=(q||'').trim(); shown=10;
  if(query){ searchHistory=[query,...searchHistory.filter(h=>h!==query)].slice(0,12); }
  saveAll(); renderList(); switchPage('home'); }
function markRead(a){ if(!favIds.has(a.id)&&!laterIds.has(a.id)) readIds.add(a.id); saveAll(); }

/* ---------- 详情弹窗 ---------- */
function showModal(html){ $('#sheetBody').innerHTML=html; $('#modal').classList.add('on'); }
function hideModal(){ $('#modal').classList.remove('on'); }
function showDetail(a){
  showModal(`<div class="meta"><span class="badge">${esc(a.cat)}</span><span>${esc(a.source)}</span>
    <span class="score">${a.score.toFixed(1)}</span><span>${timeAgo(a.ts)}</span></div>
    <h3 style="margin-top:10px">${esc(a.title)}</h3>
    ${a.cover?`<img class="cover" style="width:100%;border-radius:12px" src="${esc(a.cover)}" onerror="this.remove()">`:''}
    <p class="note" style="color:var(--fg)">${esc(a.desc||'暂无摘要，打开原文查看。')}</p>
    <button class="btn" style="width:100%" id="dOpen">打开原文 / 原视频</button>
    <div class="actions"><button id="dFav">${favIds.has(a.id)?'★ 已收藏':'☆ 收藏'}</button>
    <button id="dLater">${laterIds.has(a.id)?'🕐 稍后读':'稍后读'}</button></div>`);
  $('#dOpen').onclick=()=>{ markRead(a); openUrl(a.url); hideModal(); renderList(); };
  $('#dFav').onclick=e=>{ toggle(favIds,a.id); e.target.textContent=favIds.has(a.id)?'★ 已收藏':'☆ 收藏'; renderList(); };
  $('#dLater').onclick=e=>{ toggle(laterIds,a.id); e.target.textContent=laterIds.has(a.id)?'🕐 稍后读':'稍后读'; renderList(); };
}
function toggle(set,id){ set.has(id)?set.delete(id):set.add(id); saveAll(); }

/* ---------- 日报 / 周报 HTML ---------- */
function reportItems(kind){
  const now=Date.now(), day=86400000;
  let list=articles.filter(a=>now-a.ts < (kind==='daily'?2*day:7*day));
  if(kind==='weekly' && list.length<10){
    const social=articles.filter(a=>a.cat==='热搜');
    list=[...list,...social.filter(a=>!list.includes(a))];
  }
  return list.sort((x,y)=>y.score-x.score).slice(0, kind==='daily'?25:30);
}
function reportHtml(kind){
  const items=reportItems(kind), d=new Date();
  const dateStr=`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
  const todayTodos=todos.filter(t=>t.due===todayStr()&&!t.done);
  const hero=kind==='daily'
    ?`<div class="hero"><h2>AI 热点日报</h2><p>${dateStr} · 精选 ${items.length} 条${todayTodos.length?` · 今日待办 ${todayTodos.length} 项`:''}</p></div>`
    :`<div class="hero"><h2>WEEKLY 趋势周报</h2><p>近 7 天 · ${items.length} 条 · 数据不足时补社会热点</p></div>`;
  const body=items.length?items.map(a=>
    `<div class="item"><a href="${esc(a.url)}" data-open="${esc(a.url)}">${esc(a.title)}</a>
     <p><span class="score">${a.score.toFixed(1)}</span> ${esc(a.source)} · ${esc(a.cat)}</p>
     ${a.desc?`<p>${esc(a.desc)}</p>`:''}</div>`).join('')
    :'<div class="item"><p>暂无数据，先到热点页采集。</p></div>';
  const todoHtml=(kind==='daily'&&todayTodos.length)
    ?`<div class="item"><b>📌 今日待办</b>${todayTodos.map(t=>`<p>· ${esc(t.title)}（${esc(t.priority)}）</p>`).join('')}</div>`:'';
  return `<div class="report ${kind}">${hero}${todoHtml}${body}</div>`;
}
function renderReport(){ $('#reportBox').innerHTML=reportHtml(reportKind);
  document.querySelectorAll('#reportBox [data-open]').forEach(a=>{
    a.onclick=e=>{ e.preventDefault(); openUrl(a.dataset.open); }; }); }

/* ---------- 节日 / 日历 ---------- */
function holidaysOn(dateStr){
  const [y,m,d]=dateStr.split('-').map(Number), out=[], D=window.AHDATA;
  for(const [mm,dd,name,kind] of D.fixedHolidays) if(mm===m&&dd===d) out.push({name,kind});
  for(const [mm,nth,dow,name] of D.floatingHolidays){
    const first=new Date(y,mm-1,1); let offset=(dow+1-first.getDay()+7)%7;
    if(mm===m && d===1+offset+(nth-1)*7) out.push({name,kind:'common'}); }
  for(const [mm,dd,name,stat] of (D.datedFestivals[y]||[]))
    if(mm===m&&dd===d) out.push({name,kind:stat?'statutory':'traditional'});
  for(const [name,[sm,sd],[em,ed],work] of (D.offRanges[y]||[])){
    const cur=m*100+d;
    if(cur>=sm*100+sd && cur<=em*100+ed) out.push({name:name+'假期',kind:'off'});
    for(const [wm,wd] of work) if(wm===m&&wd===d) out.push({name:'调休上班',kind:'workday'});
  }
  return out;
}
function festivalCard(name,dateStr){
  const meta=(window.AHDATA.festivalCards||{})[name]||{};
  const greet=(window.AHDATA.greetings||{})[name]||(name+'快乐！');
  const particles='✦✧·✿❄'.split('').map((c,i)=>
    `<span style="left:${8+i*18}%;top:0;animation-delay:${i*0.7}s;color:var(--accent)">${c}</span>`).join('');
  showModal(`<div class="fest"><div class="particles">${particles}</div>
    ${meta.image?`<img class="subject" src="${esc(meta.image)}" onerror="this.outerHTML='<div class=glyph>${meta.subject||'🎉'}</div>'">`
      :`<div class="glyph">${meta.subject||'🎉'}</div>`}
    <h2>${esc(name)}</h2><div class="line"></div>
    <p>${esc(dateStr||todayStr())}</p><p>${esc(greet)}</p>
    ${meta.author?`<p class="attr">图片：${esc(meta.author)} · ${esc(meta.license)} · Wikimedia Commons</p>`:''}
  </div>`);
}
function renderCalendar(){
  const y=calCursor.getFullYear(), m=calCursor.getMonth();
  $('#calTitle').textContent=`${y} 年 ${m+1} 月`;
  const first=new Date(y,m,1), start=(first.getDay()+6)%7, days=new Date(y,m+1,0).getDate();
  let html=['一','二','三','四','五','六','日'].map(d=>`<div class="dow">${d}</div>`).join('');
  for(let i=0;i<start;i++) html+='<div class="day dim"></div>';
  for(let d=1;d<=days;d++){
    const ds=`${y}-${String(m+1).padStart(2,'0')}-${String(d).padStart(2,'0')}`;
    const hs=holidaysOn(ds), fest=hs.find(h=>['statutory','common','traditional'].includes(h.kind));
    const off=hs.some(h=>h.kind==='off');
    html+=`<div class="day ${ds===todayStr()?'today':''} ${ds===selDate?'sel':''} ${off?'off':''}" data-date="${ds}">${d}
      ${fest?`<small>🎉${esc(fest.name)}</small>`:off?'<small>休</small>':''}</div>`;
  }
  $('#calGrid').innerHTML=html;
  document.querySelectorAll('#calGrid .day[data-date]').forEach(el=>el.onclick=()=>{
    selDate=el.dataset.date; renderCalendar();
    const fest=holidaysOn(selDate).find(h=>['statutory','common','traditional'].includes(h.kind));
    if(fest) festivalCard(fest.name,selDate);
  });
  const hs=holidaysOn(selDate), dayTodos=todos.filter(t=>t.due===selDate);
  $('#calDetail').innerHTML=`<b>${selDate}</b>`+
    (hs.length?hs.map(h=>`<br>🎉 ${esc(h.name)}`).join(''):'')+
    (dayTodos.length?dayTodos.map(t=>`<br>${t.done?'✓':'○'} ${esc(t.title)}`).join(''):'<br>当天无待办');
}

/* ---------- 待办 ---------- */
function todoRange(){ const now=new Date(), t=todayStr(now);
  if(todoKind==='day') return [t,t];
  if(todoKind==='week'){ const mon=new Date(now); mon.setDate(now.getDate()-((now.getDay()+6)%7));
    const sun=new Date(mon); sun.setDate(mon.getDate()+6); return [todayStr(mon),todayStr(sun)]; }
  return [todayStr(new Date(now.getFullYear(),now.getMonth(),1)),
          todayStr(new Date(now.getFullYear(),now.getMonth()+1,0))];
}
function renderTodos(){
  const [a,b]=todoRange(), t=todayStr();
  const list=todos.filter(x=>x.due>=a&&x.due<=b)
    .sort((x,y)=>(x.done-y.done)||x.due.localeCompare(y.due));
  $('#todoList').innerHTML=list.length?list.map(x=>
    `<div class="card todo"><input type="checkbox" data-todo="${x.id}" ${x.done?'checked':''}>
     <div style="flex:1"><div class="${x.done?'done':''}">${esc(x.title)}</div>
     <div class="meta"><span class="${x.due<t&&!x.done?'overdue':''}">${x.due}${x.due<t&&!x.done?' · 已逾期':''}</span>
     <span class="pri ${x.priority==='高'?'hi':''}">${esc(x.priority)}</span></div></div>
     <button class="btn ghost" data-del="${x.id}">删</button></div>`).join('')
    :'<div class="empty">这个范围还没有待办<br>在下面添加一条</div>';
  document.querySelectorAll('[data-todo]').forEach(c=>c.onchange=()=>{
    const x=todos.find(v=>v.id===c.dataset.todo); if(x){x.done=c.checked;saveAll();renderTodos();renderCalendar();} });
  document.querySelectorAll('[data-del]').forEach(btn=>btn.onclick=()=>{
    todos=todos.filter(v=>v.id!==btn.dataset.del); saveAll(); renderTodos(); renderCalendar(); });
}

/* ---------- 主题 / 页面 ---------- */
function applyTheme(name){ const t=THEMES[name]||THEMES.spring; settings.theme=name;
  for(const k of ['bg','card','border','fg','muted','accent','soft'])
    document.documentElement.style.setProperty('--'+k,t[k]);
  document.querySelectorAll('#themeGrid button').forEach(b=>b.classList.toggle('on',b.dataset.theme===name));
  saveAll(); }
function renderThemes(){ $('#themeGrid').innerHTML=Object.entries(THEMES).map(([k,t])=>
  `<button data-theme="${k}"><div class="sw" style="background:linear-gradient(135deg,${t.bg},${t.accent})"></div>${t.label}</button>`).join('');
  document.querySelectorAll('#themeGrid button').forEach(b=>b.onclick=()=>applyTheme(b.dataset.theme)); }
function switchPage(p){
  document.querySelectorAll('.page').forEach(s=>s.classList.toggle('on',s.id==='page-'+p));
  document.querySelectorAll('#bottomNav button').forEach(b=>b.classList.toggle('on',b.dataset.p===p));
  if(p==='report') renderReport();
  if(p==='planner'){ renderTodos(); renderCalendar(); }
  if(p==='settings') renderSettings();
  window.scrollTo(0,0);
}
function renderSettings(){
  $('#srcLimit').value=String(settings.srcLimit);
  $('#apiBase').value=settings.apiBase||'';
  if(window.AndroidBridge) $('#apiKey').value=AndroidBridge.secureGet('apiKey')||'';
  $('#cfgNote').textContent=window.AndroidBridge
    ?'API Key 用 AndroidKeyStore 加密存储，不落明文。'
    :'浏览器预览模式：Key 不保存（安卓 App 内走 KeyStore 加密）。';
  $('#dataInfo').textContent=`本地文章 ${articles.length} 条 · 已读 ${readIds.size} · 收藏 ${favIds.size} · 待办 ${todos.length} 项`;
}

/* ---------- 事件 ---------- */
$('#tabs').addEventListener('click',e=>{ const b=e.target.closest('[data-tab]'); if(!b)return;
  curTab=b.dataset.tab; query=''; $('#search').value=''; shown=10; renderList(); });
$('#list').addEventListener('click',e=>{
  const card=e.target.closest('[data-id]'); if(!card) return;
  const a=articles.find(x=>x.id===card.dataset.id); if(!a) return;
  const act=e.target.closest('[data-act]')?.dataset.act;
  if(act==='open'){ markRead(a); openUrl(a.url); renderList(); }
  else if(act==='fav'){ toggle(favIds,a.id); renderList(); }
  else if(act==='later'){ toggle(laterIds,a.id); renderList(); }
  else if(act==='todo'){ todos.push({id:'t'+Date.now(),title:'看：'+a.title,due:todayStr(),priority:'普通',done:false});
    saveAll(); toast('已加入今日待办'); }
  else showDetail(a);
});
$('#btnMore').onclick=()=>{ shown+=10; renderList(); };
$('#btnView').onclick=()=>{ settings.view=settings.view==='card'?'list':'card'; saveAll(); renderList(); };
$('#btnReadAll').onclick=()=>{ const page=visibleArticles().slice(0,shown);
  page.forEach(a=>{ if(!favIds.has(a.id)&&!laterIds.has(a.id)) readIds.add(a.id); });
  saveAll(); renderList(); toast('本页已全部标为已读'); };
$('#btnRefresh').onclick=collect;
$('#btnTheme').onclick=()=>switchPage('settings');
$('#btnSearch').onclick=()=>doSearch($('#search').value);
$('#search').addEventListener('keydown',e=>{ if(e.key==='Enter') doSearch(e.target.value); });
$('#search').addEventListener('search',e=>{ if(!e.target.value){query='';renderList();} });
$('#bottomNav').addEventListener('click',e=>{ const b=e.target.closest('[data-p]'); if(b) switchPage(b.dataset.p); });
$('#reportSeg').addEventListener('click',e=>{ const b=e.target.closest('[data-r]'); if(!b)return;
  reportKind=b.dataset.r;
  document.querySelectorAll('#reportSeg button').forEach(x=>x.classList.toggle('on',x===b)); renderReport(); });
$('#btnShareReport').onclick=()=>{ const items=reportItems(reportKind);
  const text=(reportKind==='daily'?'AI热点日报 ':'趋势周报 ')+todayStr()+'\n'+
    items.map((a,i)=>`${i+1}. ${a.title} ${a.url}`).join('\n');
  if(window.AndroidBridge) AndroidBridge.shareText('AI热点助手报告',text);
  else navigator.clipboard?.writeText(text).then(()=>toast('已复制报告文本')); };
$('#todoSeg').addEventListener('click',e=>{ const b=e.target.closest('[data-t]'); if(!b)return;
  todoKind=b.dataset.t;
  document.querySelectorAll('#todoSeg button').forEach(x=>x.classList.toggle('on',x===b)); renderTodos(); });
$('#todoForm').addEventListener('submit',e=>{ e.preventDefault();
  const f=new FormData(e.target);
  todos.push({id:'t'+Date.now(),title:String(f.get('title')).trim(),due:String(f.get('due')),
    priority:String(f.get('priority')),done:false});
  e.target.reset(); e.target.due.value=todayStr(); saveAll(); renderTodos(); renderCalendar(); toast('待办已添加'); });
$('#calPrev').onclick=()=>{ calCursor.setMonth(calCursor.getMonth()-1); renderCalendar(); };
$('#calNext').onclick=()=>{ calCursor.setMonth(calCursor.getMonth()+1); renderCalendar(); };
$('#btnFestPreview').onclick=()=>{
  const names=['元旦','春节','元宵节','清明节','劳动节','端午节','七夕','中秋节','国庆节','圣诞节','春分'];
  showModal('<h3>节日卡片预览</h3><div class="chips">'+
    names.map(n=>`<button class="chip" data-fest="${n}" style="padding:9px 14px;font-size:14px">${n}</button>`).join('')+'</div>');
  document.querySelectorAll('[data-fest]').forEach(b=>b.onclick=()=>festivalCard(b.dataset.fest,todayStr()));
};
$('#btnSaveCfg').onclick=()=>{ settings.srcLimit=Number($('#srcLimit').value);
  settings.apiBase=$('#apiBase').value.trim(); saveAll();
  if(window.AndroidBridge) AndroidBridge.secureSet('apiKey',$('#apiKey').value.trim());
  toast('设置已保存'); };
$('#btnMpAdd').onclick=()=>{ const url=$('#mpLink').value.trim();
  if(!/mp\.weixin\.qq\.com/.test(url)){ toast('请粘贴公众号文章链接'); return; }
  articles.unshift({id:mkId(url,url),title:'公众号文章（手动存入）',url,desc:url,source:'公众号',
    cat:'公众号',cover:'',ts:Date.now(),heat:0,score:7});
  saveAll(); $('#mpLink').value=''; toast('已存入公众号视图'); };
$('#btnClearRead').onclick=()=>{ readIds.clear(); saveAll(); renderList(); renderSettings(); toast('已读记录已清空'); };
$('#modalClose').onclick=hideModal;
$('#modal').addEventListener('click',e=>{ if(e.target.id==='modal') hideModal(); });
window.__onBack=()=>{ if($('#modal').classList.contains('on')){ hideModal(); return true; } return false; };

/* ---------- 启动 ---------- */
renderThemes(); applyTheme(settings.theme);
document.querySelector('#todoForm [name=due]').value=todayStr();
renderList(); renderReport();
const festToday=holidaysOn(todayStr()).find(h=>['statutory','common','traditional'].includes(h.kind));
if(festToday && store.get('festShown','')!==todayStr()+festToday.name){
  store.set('festShown',todayStr()+festToday.name);
  setTimeout(()=>festivalCard(festToday.name,todayStr()),600);
}
if(!articles.length) collect();
else $('#status').textContent=`本地 ${articles.length} 条 · 点采集刷新`;
