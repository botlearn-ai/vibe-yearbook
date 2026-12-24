// Keep the story order from the author. Missing photos are normal.
const coverButton=$('openBook'),buttons=document.querySelector('article .buttons');
// Only remember that this report has been seen. Offline file viewers can deny storage.
const resultKey='botlearn:yearbook:seen:__ATLAS_RESULT_ID__';
let resultSeen=false;
try{resultSeen=localStorage.getItem(resultKey)==='1'}catch{}
function rememberResult(){
  if(resultSeen)return;
  resultSeen=true;
  try{localStorage.setItem(resultKey,'1')}catch{}
}
const portraitResult=matchMedia('(max-aspect-ratio:6/5)');
function actionIcon(id){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  const use=document.createElementNS(svg.namespaceURI,'use');
  svg.setAttribute('viewBox','0 0 24 24');
  svg.setAttribute('aria-hidden','true');
  use.setAttribute('href','#'+id);
  svg.append(use);
  return svg;
}
function updateSaveLabel(){
  if(pos===last)$('read').replaceChildren(actionIcon('download-icon'),portraitResult.matches?'保存海报':'保存分享海报');
}
function atlasControls(t,start,end){
  const label=muted?'取消静音':'静音';
  $('mute').title=label;
  $('mute').setAttribute('aria-label',label);
  $('mute').classList.toggle('muted',muted);
  if(start){
    $('read').disabled=false;
    $('read').innerHTML=coverButton.innerHTML;
    $('read').className='begin';
    return;
  }
  $('read').className='btn';
  $('prev').title=pos===1?'返回封面':'上一页';
  $('prev').setAttribute('aria-label',$('prev').title);
  if(!end)$('read').textContent='下一页';
  $('read').classList.toggle('forward',!end);
  $('read').disabled=false;
  const secondary=end?'再看一次':t.quiz?'猜一猜':t.items?.length>1?'展开详情':'';
  $('go').textContent=secondary;
  $('go').hidden=!secondary;
  fitAtlasCopy();
}
// Measure after the controls have their final height. Reset before each pass so
// changing chapters, zoom or orientation can also restore the full type size.
function fitAtlasCopy(){
  const copy=$('copy');
  const nodes=[copy.querySelector('.label'),$('metric'),$('title'),$('body'),$('pull')];
  for(const node of nodes)node.style.removeProperty('font-size');
  if(!pos||pos===last||!copy.clientHeight)return;
  const fits=()=>copy.scrollHeight<=copy.clientHeight && copy.scrollWidth<=copy.clientWidth;
  if(fits())return;
  const sizes=nodes.map(node=>parseFloat(getComputedStyle(node).fontSize));
  const apply=scale=>nodes.forEach((node,i)=>node.style.fontSize=sizes[i]*scale+'px');
  let lo=0,hi=1;
  for(let i=0;i<9;i++){
    const mid=(lo+hi)/2;
    apply(mid);
    if(fits())lo=mid;else hi=mid;
  }
  apply(lo);
}
function bindAtlasControls(){
  new ResizeObserver(fitAtlasCopy).observe($('copy'));
  document.fonts.ready.then(fitAtlasCopy);
  portraitResult.addEventListener('change',updateSaveLabel);
  const rail=$('rail');
  rail.setAttribute('aria-valuemax',last);
  for(let i=0;i<last;i++)rail.append(document.createElement('span'));
  $('mute').onclick=()=>{
    muted=!muted;
    if(muted)stop();else play();
  };
  $('jumpResult').onclick=()=>{
    document.body.classList.add('instant-result');
    go(last);
    $('read').focus({preventScroll:true});
  };
  $('prev').onclick=()=>go(pos-1);
  $('read').onclick=()=>pos===last?openPoster():go(pos+1);
  // Buttons sit above the native scroll layer. Wheel input there still feeds the paper.
  $('app').addEventListener('wheel',e=>{
    if(pos!==last||modal.open||e.ctrlKey||!e.target.closest('button,a')||e.target.closest('.paper-scroll'))return;
    const unit=e.deltaMode===1?16:e.deltaMode===2?innerHeight:1;
    document.querySelector('.paper-scroll')?.scrollBy(0,e.deltaY*unit);
  },{passive:true});
  window.addEventListener('keydown',e=>{
    if(pos!==last||modal.open||e.altKey||e.metaKey||e.ctrlKey)return;
    const scroll=document.querySelector('.paper-scroll');
    if(scroll&&(e.key==='ArrowUp'||e.key==='ArrowDown')){
      e.preventDefault();
      scroll.scrollBy(0,(e.key==='ArrowDown'?1:-1)*scroll.clientHeight*.15);
    }
  });
  document.addEventListener('visibilitychange',()=>{
    if(audio&&!document.hidden&&!muted&&!modal.open)play();
  });
}
const props=__ATLAS_PROPS__,plates=__ATLAS_PLATES__;
// Put dynamic type in the same coordinate system as the painted scene.
function backdrop(t,quote){
  const scene=$('scene');
  scene.replaceChildren();
  if(!plates[t.backdrop]||['talk','night'].includes(t.scene))return;
  const stage=element('div','panorama'),image=element('img','environment');
  image.alt='';image.src=plates[t.backdrop];
  if(t.backdrop==='sky'||t.backdrop==='slate'){
    const clouds=image.cloneNode();
    clouds.className=t.backdrop==='sky'?'clouds':'film-strip';
    stage.append(clouds);
  }
  stage.append(image);
  if(t.backdrop==='slate'){
    const {zh,en}=book.epithet, label=element('div','slate');
    label.append(element('b','',zh),element('em',en.length>24?'long':'',en));
    stage.append(label);
  }else if(t.backdrop==='voice' && quote && quote.length<=24){
    const bubble=element('div','speech',quote);
    if(quote.length>4)bubble.classList.add('wordy');
    if(quote.length>12)bubble.classList.add('long');
    stage.append(bubble);
  }
  scene.append(stage);
}
function element(tag,cls,text){
  const el=document.createElement(tag);el.className=cls;
  if(text!=null)el.textContent=text;
  return el;
}
function mascot(){
  const img=element('img','mascot');img.src='__ART_d4__';img.alt='';return img;
}
function toolSymbol(name){
  return $('tool-'+name.toLowerCase().replace(/[\s_-]/g,''));
}
function toolLabel(name,cls=''){
  const label=element('b',cls,name);
  const id=toolSymbol(name)?.id;
  const ns='http://www.w3.org/2000/svg';
  const icon=document.createElementNS(ns,'svg'),use=document.createElementNS(ns,'use');
  icon.setAttribute('class','tool-icon');
  icon.setAttribute('aria-hidden','true');
  use.setAttribute('href',id?'#'+id:'#tool-other');
  icon.append(use);
  label.prepend(icon);
  return label;
}
function closingSummary(text){
  // Keep the original line breaks on phones. Pair short facts on wide screens.
  const parts=[];
  text.split('\n').forEach((line,i)=>{
    if(i)parts.push(element('span',i%2?'soft-break':'paragraph-break','\n'));
    parts.push(...line.split(/(\d[\d,.:]*%?(?!\d|\s*[月日年])|「[^」]{1,12}」)/)
      .map((part,j)=>j%2?element('strong','mark',part):part));
  });
  $('body').replaceChildren(...parts);
}
function atlasPage(t,n){
  const kind=n?(t.scene||"first"):"cover",prop=$('prop'),v=t.art==='stat'||kind==='assistant'?t.items[0].value:'';
  document.body.dataset.kind=kind;
  if(n!==last)document.body.classList.remove('instant-result');
  $('jumpResult').hidden=!resultSeen||n===last;
  document.body.classList.toggle('on-cover',!n);
  $('rail').setAttribute('aria-valuenow',n);
  [...$('rail').children].forEach((segment,i)=>segment.classList.toggle('filled',i<n));
  // The only external destination is the same public homepage as the poster QR.
  const course=$('course');
  course.hidden=n!==last;
  if(n===last)course.href=courseHome;
  else course.removeAttribute('href');
  if(!n||n===last)fitAtlasCopy();
  $('intro').hidden=!!n;
  $('sample').hidden=!book.demo;
  if(!n){
    if(coverButton.isConnected)coverButton.replaceWith($('read'));
    else document.querySelector('.press .read').append($('read'));
    window.dispatchEvent(new Event('atlas-return'));
  }else if($('read').parentElement!==buttons)buttons.insertBefore($('read'),$('course'));
  // Replay takes the place of the result shortcut in the header.
  const replay=$('go');
  if(n===last){
    $('mute').before(replay);
    replay.title='再看一次';
    updateSaveLabel();
  }else if(replay.parentElement!==buttons){
    buttons.append(replay);
    replay.removeAttribute('title');
  }
  $('part').textContent=t.section;
  const quote=t.quote===t.headline?'':t.quote;
  const caption=kind==='epithet'?book.epithet.zh+' · '+book.epithet.en:kind==='phrase'&&quote?.length<=24?quote:'';
  if(caption){
    prop.setAttribute('role','img');prop.setAttribute('aria-label',caption);
  }else{
    prop.removeAttribute('role');prop.removeAttribute('aria-label');
  }
  $('tag').textContent=pad(n);
  // Keep the underlying value for the clock, charts and receipt.
  const metric=$('metric'),headline=t.headline||v;
  metric.textContent=headline;
  metric.hidden=!headline;
  metric.className=t.headline?'words':v.length>8?'compact':'';
  metric.style.setProperty('--letters',Math.min(8,Array.from(headline).length)||1);
  // The closing summary reads as a list of facts: lift its figures and quoted words out of the paragraph.
  if(kind==='epithet'&&t.title.includes(book.epithet.zh)){
    const start=t.title.indexOf(book.epithet.zh);
    const lead=t.title.slice(0,start),rest=t.title.slice(start+book.epithet.zh.length);
    $('title').replaceChildren(lead,element('strong','name',book.epithet.zh),rest);
  }
  if(kind==='epithet')closingSummary(t.body);
  else if(t.tokenChart){
    const body=$('body');
    if(t.tokenValue){
      const value=element('strong','token-value',t.tokenValue);
      value.title=t.fx;
      body.replaceChildren(t.body.slice(0,-t.tokenValue.length),value);
    }
    body.append(element('small','token-note',t.tokenNote));
  }
  else if(t.body.includes('\n\n')){
    $('body').replaceChildren(...t.body.split(/(\n{2,})/).map((part,i)=>
      i%2?element('span','paragraph-break',part):part));
  }
  $('pull').hidden=!quote||(kind==='phrase'&&quote.length<=24);
  backdrop(t,quote);
  prop.replaceChildren();
  prop.scrollTop=0;
  $('app').classList.remove('dense');
  $('app').scrollTop=0;
  if(!n)return;
  if(kind==='print'){
    showResult(prop);
    return;
  }
  const row=element('div','object');
  const boardArt=props['board-'+t.board];
  if(boardArt){
    // Rotate the stationery and its live content together. Only the writing area scrolls.
    const board=element('div','board'),paper=element('img','board-art');
    paper.alt='';paper.src=boardArt;
    board.append(paper,row);
    prop.append(board);
  }else prop.append(row);
  if(props[kind]){
    const image=element('img','prop-image');
    image.alt='';image.src=props[kind];
    row.classList.add('illustrated');
    row.append(image);
  }
  if(kind==='agents'){
    row.classList.add('team');
    prop.prepend(mascot());
    row.append(element('b','paper-title','发给各款 AI 的消息占比'));
    // The bar is the share of all messages. A draft may show "69%" or "3,261 条" as the value,
    // so read the share from the counted messages whenever the assistant is known.
    const total=Object.values(s.runtimes).reduce((a,b)=>a+b,0);
    const amounts=t.items.map(item=>Number(String(item.value).replace(/[^\d.]/g,'')));
    const sum=amounts.reduce((a,b)=>a+b,0);
    for(const [i,item] of t.items.entries()){
      const line=element('div','share-line'),fill=element('i','');
      const pct=item.name in s.runtimes&&total?s.runtimes[item.name]/total*100
        :/%\s*$/.test(item.value)?amounts[i]:sum?amounts[i]/sum*100:NaN;
      fill.style.setProperty('--pct',(Number.isFinite(pct)?clamp(pct,0,100):0)+'%');
      line.append(toolLabel(item.name),element('strong','',item.value),fill);
      row.append(line);
    }
  }else if(kind==='assistant'){
    // A page named for the favourite assistant keeps the assistant itself in its first item.
    const who=t.section in s.runtimes?t.section:t.items[0].name;
    const months=t.tokenChart?s.tokens.monthly:(s.monthly[who]||[]),max=Math.max(1,...months);
    const label=t.tokenChart?n=>s.tokenLabels[n]:fmt;
    const unit=t.tokenChart?' Token':' 条';
    row.classList.add('pass');
    row.classList.toggle('alternate',who==='Codex');
    if(t.tokenChart)row.append(element('b','paper-title','每月用了多少 Token'));
    else row.append(toolLabel(who,'paper-title'),element('strong','total',fmt(s.runtimes[who]||0)+' 条消息'));
    if(months.length)row.append(element('span','high-month',(months.indexOf(max)+1)+' 月最多 · '+label(max)+unit));
    const chart=element('div','activity-chart');
    months.forEach((value,i)=>{
      const bar=element('div',''),fill=element('i','');
      fill.style.height=(value/max*100)+'%';
      bar.title=(i+1)+' 月 · '+label(value)+unit;
      bar.append(fill,element('small','',i+1));
      chart.append(bar);
    });
    row.append(chart);
    if(t.art==='records'){
      const metrics=element('div','team-metrics');
      for(const item of t.items.slice(1,4)){
        const cell=element('div','');
        cell.append(element('strong','',item.value),element('span','',item.name));
        metrics.append(cell);
      }
      row.append(metrics);
    }
  }else if(kind==='growth'){
    row.classList.add('journal');
    for(const g of t.growth){
      const pair=element('div','pair');
      pair.append(element('b','',g.area));
      for(const [date,text] of [[g.since,g.before],[g.until,g.after]]){
        const side=element('div','');
        side.append(element('small','',date.slice(5).replace('-','.')),element('span','',text));
        pair.append(side);
      }
      row.append(pair);
    }
  }else if(kind==='moments'){
    row.classList.add('memo','moments');
    for(const item of t.items){
      const line=element('div','moment');
      line.append(element('time','',item.name),element('b','',item.value));
      row.append(line);
    }
  }else if(kind==='promises'){
    row.classList.add('memo');
    const envelope=element('img','envelope');
    envelope.alt='';envelope.src=props.thanks;
    row.parentElement.append(envelope);
    row.append(element('b','paper-title',s.year+1+'  /  给自己的便签'));
    for(const plan of t.promises){
      const line=element('div','plan');
      line.append(element('span','',plan.text),element('small','',plan.date.slice(5).replace('-','.')));
      row.append(line);
    }
  }else if(kind==='work'){
    const button=element('button','frame'),img=new Image();
    img.alt='第一件作品的原图';img.src=firstWork;
    button.append(img);button.setAttribute('aria-label','查看作品原图');
    button.onclick=()=>{
      sheet('作品原图');
      const full=img.cloneNode();full.className='full';$('sheet').append(full);
    };
    row.append(button,mascot());
  }else if(kind==='threads'){
    const count=parseInt(v,10);
    const total=Number.isFinite(count)?Math.min(72,count):18;
    for(let i=0;i<total;i++)row.append(element('i','tiny-chat'));
    row.style.setProperty('--cols',Math.max(3,Math.ceil(Math.sqrt(total*1.45))));
    row.append(element('b','thread-tag',v));
  }else if(kind==='switch'){
    const tiles=nums.filter(([,m])=>m>0).map(([name,m])=>[name,fmt(m)+' 条消息']);
    for(const [label,amount] of tiles.slice(0,3)){
      const tile=element('div','app-tile');
      tile.append(element('small','','● ● ●'),element('strong','',label),element('span','',amount));
      row.append(tile);
    }
    row.append(element('b','shortcut','⌘ + TAB'));
  }else if(kind==='daily'){
    const evidenceDate=new Date(t.evidence[0].date+'T00:00:00Z');
    const index=(evidenceDate.getTime()-Date.UTC(s.year,0,1))/86400000;
    const date=s.days[index]===peak?evidenceDate:new Date(Date.UTC(s.year,0,1+s.days.indexOf(peak)));
    row.append(element('div','day-top',s.year+' 年 '+(date.getUTCMonth()+1)+' 月'),
      element('b','day-num',date.getUTCDate()),element('span','day-name','星期'+'日一二三四五六'[date.getUTCDay()]),
      element('small','day-stamp','✦ '+fmt(peak)+' 条消息'));
  }else if(kind==='calendar'){
    const month=Number(t.evidence[0].date.slice(5,7));
    const start=(Date.UTC(s.year,month-1,1)-Date.UTC(s.year,0,1))/86400000;
    const total=new Date(Date.UTC(s.year,month,0)).getUTCDate();
    const grid=element('div','grid');
    const offset=new Date(Date.UTC(s.year,month-1,1)).getUTCDay();
    grid.style.gridTemplateRows='repeat('+Math.ceil((offset+total)/7)+',1fr)';
    for(let i=0;i<total;i++){
      const day=element('span','',i+1);
      const messages=s.days[start+i];
      day.style.setProperty('--weight',messages?(.24+.76*messages/peak):0);
      if(i===0)day.style.gridColumn=offset+1;
      grid.append(day);
    }
    row.append(element('b','month',s.year+'  /  '+pad(month)+' 月'),grid,element('small','legend','越深，那天聊得越多'));
  }else if(kind==='clock'){
    const dial=element('div','dial');
    row.append(dial);
    const time=String(v+' '+t.title).match(/(?:^|[^0-9])([01]?[0-9]|2[0-3])[:：]([0-5][0-9])/);
    if(time){
      for(let i=0;i<12;i++){const tick=element('i','tick');tick.style.rotate=i*30+'deg';dial.append(tick)}
      const h=element('i','hour'),m=element('i','minute');
      h.style.rotate=(Number(time[1])*30+Number(time[2])/2)+'deg';
      m.style.rotate=Number(time[2])*6+'deg';
      dial.append(h,m,element('i','pin'));
    }else{dial.append(element('b','clock-value',v||'✦'))}
  }else if(kind==='first'){
    row.append(mascot(),element('b','caption','</>'));
  }
  $('app').classList.toggle('dense',t.title.length>23||t.body.length>85||(t.quote||'').length>28);
  $('app').scrollTop=0;
}
