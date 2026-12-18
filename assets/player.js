// One timeline in score seconds. Changing recordings preserves the page and its fraction.
const last=list.length-1, summary=fmt(s.messages)+' 条消息 · '+fmt(s.sessions)+' 场对话 · '+s.activeDays+' 天';
const seconds=t=>pad(Math.floor(t/60))+':'+pad(Math.floor(t%60));
const clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
let duration=0;
const scenes=list.map((t,i)=>{
  const chars=Array.from(t.title+t.body+(t.quote||'')).reduce((n,c)=>n+(/[\x00-\x7f]/.test(c)?.48:1),0);
  const bars=t.bars||clamp(Math.ceil((chars+5)/21),i===last?3:2,12);
  const scene={start:duration,duration:bars*2.5,mood:i===0?'open':i===last?'close':t.mood||'drive'};
  duration+=scene.duration;
  return scene;
});
const el=$('wave'), modal=$('dialog'), stage=document.querySelector('main');
const readerMode=typeof atlasControls==='function';
const series=s.days.slice(s.days.findIndex(n=>n>0),s.days.length-[...s.days].reverse().findIndex(n=>n>0));
let pos=-1,time=0,anchor=0,running=false,muted=readerMode,auto=!readerMode,resumeAfter=false,seq=0,frame=0;
let audio,score,mp3,buffer,decoding,external=!!book.music,noticeID,clockSource;
const ratio=()=>external?(buffer?.duration||book.music.seconds)/duration:1;
const clock=()=>clockSource?clockSource.currentTime:performance.now()/1000;
const title=()=>external?(book.track||'自选配乐'):(book.music?'逐日变奏':book.track||'我的 '+s.year+' · 逐日变奏');
function notice(message){
  $('notice').textContent=message;
  clearTimeout(noticeID); noticeID=setTimeout(()=>$('notice').textContent='',2700);
}
function update(){
  const start=!pos, end=pos===last;
  document.body.classList.toggle('running',running);
  if(readerMode){atlasControls(list[pos],start,end);return}
  $('play').innerHTML=icon(running?'pause':'play');
  $('play').setAttribute('aria-label',running?'暂停':'播放');
  $('mute').textContent=muted?'开声音':'静音';
  $('mute').setAttribute('aria-pressed',String(muted));
  $('auto').textContent=auto?'自动翻页':'手动翻页';
  $('auto').setAttribute('aria-pressed',String(auto));
  $('auto').title=auto?'改成手动翻页，音乐继续':'跟随配乐翻页';
  $('track').hidden=!book.music; $('trackLabel').hidden=!!book.music;
  $(book.music?'track':'trackLabel').textContent=title();
  $('track').title='从这里切换配乐';
  $('prev').disabled=start;
  $('next').setAttribute('aria-label',end?'从头播放':'下一页');
  $('next').innerHTML=icon(end?'play':'next');
  $('go').textContent=start?(running?'暂停播放':time>0?'继续播放':'播放我的 '+s.year):
    end?'保存年度海报':list[pos].quiz?'猜一猜':list[pos].items?'展开看详情':'翻看记录';
  $('read').textContent=start?(running?'直接翻页':'静音翻阅'):end?'再听一遍':list[pos].quiz?'揭晓答案':'下一页';
  wave();
}
function draw(n){
  if(n===pos)return;
  pos=n;
  const t=list[n],coverPage=!n||n===last;
  document.body.style.setProperty('--tint',coverPage?'#fff3d9':['#ffbf51','#c9f668','#bfaafa','#92cdff','#ffc3d7','#8adfc7'][(n-1)%6]);
  $('part').textContent=!n?(book.tagline||'我的 Vibe Coding 年报'):n===last?summary:t.section;
  $('tag').textContent=!n?(book.theme==='album'?'SIDE A':'VIBE '+s.year):n===last?'END':pad(n);
  $('title').textContent=t.title;
  $('title').classList.toggle('long',Array.from(t.title).length>20);
  $('body').textContent=t.body;
  $('pull').hidden=!t.quote||t.art==='voice';
  $('pull').textContent=t.quote?'「'+t.quote+'」':'';
  if(readerMode)atlasPage(t,n);
  else{
    // art() escapes all text values and emits only known inline shapes.
    $('art').innerHTML='<svg viewBox="0 0 440 350" aria-hidden="true">'+art(t)+'</svg>';
    $('art').setAttribute('aria-label',({record:summary,folio:'作品档案夹，'+summary,calendar:'有消息的日子共 '+s.activeDays+' 天',
      mix:'各助手逐月消息数，详见统计',ticket:'下方可展开证据',voice:t.quote||t.title,
      shelf:t.items?.map(i=>i.name).join('，'),compare:t.items?.map(i=>i.name+' '+i.detail).join('，'),quiz:'猜一猜',
      persona:t.persona&&(t.persona.code+' '+t.persona.name),records:t.items?.map(i=>i.name+' '+i.value).join('，'),stat:t.items?.[0]&&(t.items[0].name+' '+t.items[0].value),agents:t.items?.map(i=>i.name+' '+i.value).join('，')})[t.art]);
    $('count').textContent=pad(n+1)+' / '+pad(list.length);
    [...$('rail').children].forEach((b,i)=>{b.className=i<n?'past':i===n?'now':'';b.setAttribute('aria-current',String(i===n))});
  }
  for(const node of stage.children){node.classList.remove('enter');void node.offsetWidth;node.classList.add('enter')}
  if(window.scrollY)window.scrollTo(0,0);
  update();
}
let waves=[],lastPaint=-1;
function resize(){
  const w=el.width=Math.max(2,Math.round(el.clientWidth*2)),h=el.height=60;
  const count=Math.min(series.length,Math.max(1,Math.floor(w/8)));
  waves=Array.from({length:count},(_,i)=>{
    const k=Math.floor(i*series.length/count), l=Math.floor((i+1)*series.length/count);
    const d=4+norm(Math.max(...series.slice(k,l)))*(h-6);
    return [i*w/count,(h-d)/2,Math.max(2,Math.min(7,w/count*.72)),d]
  });
  wave();
}
function wave(){
  const ctx=el.getContext('2d'),w=el.width,h=el.height,x=time/duration*w;
  ctx.clearRect(0,0,w,h);
  for(const [a,b,c,d] of waves){ctx.fillStyle=a<x?ink:'#19181555';ctx.fillRect(a,b,c,d)}
  ctx.fillStyle=red;ctx.fillRect(clamp(x,0,w-4),0,4,h);
  $('counter').textContent=seconds(time*ratio())+' / '+seconds(duration*ratio());
  el.setAttribute('aria-valuemax',Math.round(duration*ratio()));
  el.setAttribute('aria-valuenow',Math.round(time*ratio()));
  el.setAttribute('aria-valuetext',$('counter').textContent+'，第 '+(pos+1)+' 页');
}
function tick(){
  if(!running)return;
  time=clamp((clock()-anchor)/ratio(),0,duration);
  if(auto)draw(scenes.reduce((j,v,i)=>time>=v.start?i:j,0));
  if(time>=duration){stop();if(readerMode&&!muted)play();return}
  if(!readerMode&&Math.floor(time*20)!==lastPaint){lastPaint=Math.floor(time*20);wave()}
  frame=requestAnimationFrame(tick);
}
function stop(){
  ++seq; cancelAnimationFrame(frame);
  running=false; score?.stop();
  if(mp3){mp3.stop();mp3.disconnect();mp3=null}
  update();
}
function bytes(){return Uint8Array.from(atob(book.music.data),v=>v.charCodeAt(0))}
async function play(){
  if(running||modal.open)return;
  if(time>=duration){time=0;if(auto)draw(0)}
  const token=++seq;
  running=true;update();
  if(!muted){
    try{
      audio ||= new (window.AudioContext||window.webkitAudioContext)();
      await audio.resume();
      if(token!==seq)return;
      if(external&&!buffer){
        try{
          decoding ||= audio.decodeAudioData(bytes().buffer);
          buffer=await decoding;
        }catch(e){
          if(token!==seq)return;
          external=false;notice('这台设备无法解码 MP3，已改用逐日变奏。');
        }
      }
      if(token!==seq)return;
      if(external){
        mp3=audio.createBufferSource();mp3.buffer=buffer;mp3.connect(audio.destination);mp3.start(0,time*ratio());
      }else{
        score ||= createYearbookScore(audio,s,scenes);
        score.play(time);
      }
    }catch(e){
      if(token!==seq)return;
      muted=true;notice('未能播放声音，请点声音按钮重试。');
      if(readerMode){stop();return}
    }
  }
  if(token!==seq)return;
  clockSource=muted?null:audio;
  anchor=clock()-time*ratio();update();tick();
}
function change(fn){
  const was=running;stop();fn();update();if(was)play();
}
function toggle(){if(running)stop();else play()}
function go(n){
  n=clamp(n,0,last);
  if(auto)change(()=>{time=scenes[n].start;draw(n)});
  else draw(n);
}
function replay(){stop();auto=true;time=0;draw(0);play()}
function sheet(name){
  if(!modal.open){resumeAfter=running;stop()}
  $('sheet').replaceChildren();$('sheetTitle').textContent=name;
  if(!modal.open)modal.showModal();modal.scrollTop=0;
}
function add(tag,text,cls=''){
  const node=document.createElement(tag);node.textContent=text;node.className=cls;$('sheet').append(node);return node;
}
function action(label,fn){const node=add('button',label,'btn');node.onclick=fn;return node}
function detail(){
  const t=list[pos];
  sheet(t.section);
  add('h3',t.title);
  if(t.persona){add('h3',t.persona.code+' · '+t.persona.name);add('p',t.persona.line)}
  if(t.items)for(const item of t.items){add('h3',item.value?item.name+' · '+item.value:item.name);add('p',item.detail)}
  if(t.quote)add('p','「'+t.quote+'」');
  if(t.quiz)add('p',t.quiz.explain);
  if(!readerMode)for(const ev of t.evidence){add('time',ev.date);add('p',ev.fact)}
  if(t.note)add('p',t.note,'sub');
  if(pos===last)action('返回人格卡',()=>modal.close());
  else action('继续读',()=>{modal.close();go(pos+1)});
}
function quiz(){
  const q=list[pos].quiz;
  sheet('猜一猜');add('h3',list[pos].title);
  q.options.forEach((option,i)=>{
    const b=add('button','ABCD'[i]+'　'+option,'pick');
    b.onclick=()=>{
      sheet(q.answer===i?'猜对了':'答案是 '+ 'ABCD'[q.answer]);
      add('h3',q.options[q.answer]);add('p',q.explain);
      if(!readerMode)action('翻看记录',detail);
      action('继续读',()=>{modal.close();go(pos+1)});
      $('sheet').querySelector('button').focus();
    }
  });
}
function menu(){
  sheet(list.length+' 页 · '+seconds(duration*ratio()));
  let previous;
  list.forEach((t,i)=>{
    if(!i||previous!==t.section)add('h3',t.section);
    previous=t.section;
    const b=add('button','','pick');
    for(const [tag,str] of [['b',pad(i+1)],['span',t.title.replace(/\n/g,'')],['time',seconds(scenes[i].start*ratio())]]){
      const node=document.createElement(tag);node.textContent=str;b.append(node)
    }
    b.setAttribute('aria-current',String(i===pos));b.onclick=()=>{modal.close();go(i)};
  });
}
let wav=null;
function download(blob,ext){
  const url=URL.createObjectURL(blob),link=document.createElement('a');
  link.href=url;link.download='vibe-'+s.year+'.'+ext;link.click();setTimeout(()=>URL.revokeObjectURL(url),60000);
}
function stats(){
  sheet('这份年报怎么算');
  if(book.demo)add('p','所有数据和故事均为虚构示例。');
  add('h3',summary);add('p','记录从 '+s.first+' 到 '+s.last+'。'+(s.devices?'可识别 '+s.devices+' 台设备。':'设备数量未知。'));
  add('p',book.scope);
  add('h3','配乐 · '+title());
  add('p','逐日变奏把首末记录之间的 '+series.length+' 天写进伴奏。'+s.activeDays+' 天各有一个音，消息量影响音高。没有消息的那天，伴奏里就空出一格。钢琴和鼓照常演奏。');
  if(book.music){
    add('p','另有一首内嵌曲目，点左下角曲名即可在同一页切换。','sub');
    action('保存 MP3',()=>download(new Blob([bytes()],{type:'audio/mpeg'}),'mp3'));
  }
  const save=action('保存逐日变奏 WAV',async()=>{
    save.disabled=true;save.textContent='正在合奏…';
    try{
      wav ||= createYearbookScore(null,s,scenes).renderWav();
      download(await wav,'wav');save.textContent='再次保存 WAV';
    }catch(e){wav=null;save.textContent='生成失败，点此重试'}
    finally{save.disabled=false}
  });
  add('h3','发给哪些助手');
  for(const [name,n] of nums){const row=add('div',name,'row'),v=document.createElement('b');v.textContent=fmt(n);row.append(v)}
  add('h3','每个月的消息');
  for(let i=0;i<12;i++){
    const rows=nums.filter(([name])=>s.monthly[name][i]);
    if(rows.length)add('p',(i+1)+' 月　'+rows.map(([name])=>name+' '+fmt(s.monthly[name][i])).join(' · '),'sub')
  }
  add('p','只计可识别的本人输入。空白日可能缺少记录。消息量无法换算成工时或作品数。','sub');
}
function poster(){
 sheet('我的年度海报');const status=add('p','正在绘制海报…');const c=document.createElement('canvas');c.width=1200;c.height=1680;const ctx=c.getContext('2d');
 ctx.fillStyle='#fff0c8';ctx.fillRect(0,0,1200,1680);ctx.strokeStyle=ink;ctx.lineWidth=6;ctx.strokeRect(30,30,1140,1620);
 const msg=(text,y,size)=>{ctx.fillStyle=ink;ctx.textAlign='center';ctx.font='900 '+size+'px Arial, sans-serif';ctx.fillText(text,600,y,1010)};
 msg('VIBE YEARBOOK   /   '+s.year+(book.demo?'   •   虚构示例':''),126,42);
 const img=new Image(),artwork='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 440 350" width="1100" height="875">'+art(list[0])+'</svg>';
 img.onload=()=>{
   if(!$('dialog').open||!$('sheet').contains(status))return;
   status.remove();
   ctx.drawImage(img,128,151,944,751);
   const lines=book.title.includes('\n')&&book.title.split('\n').length<=3?book.title.split('\n'):breakLines(book.title,14,4);
   const size=lines.length>3?66:80;
   lines.forEach((v,i)=>msg(v,1090+(i-(lines.length-1)/2)*size*1.19,size));
   ctx.fillStyle=ink;ctx.fillRect(88,1256,1024,4);
   ctx.textAlign='left';ctx.font='bold 44px Arial, sans-serif';
   ctx.fillText(summary,96,1334,640);
   ctx.font='35px monospace';ctx.fillText(s.first+'  —  '+s.last,96,1390,640);
   drawCourseQR(ctx,ink,red);
 const poster=add('img','');poster.alt='我的年度海报，做一本自己的 AI 使用年鉴，右下角为 BotLearn 网站二维码';poster.src=c.toDataURL('image/png');const dl=add('a','保存 PNG 海报','btn');dl.href=poster.src;dl.download='vibe-'+s.year+'.png';add('p','也可长按保存。','sub')};
 img.onerror=()=>{status.textContent='此浏览器不支持海报导出，请用系统截图。'};
 img.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(artwork)
}
modal.addEventListener('close',()=>{
  if(modal.open)return;
  const resume=resumeAfter;resumeAfter=false;
  if((resume||readerMode&&!muted)&&!document.hidden)play();
});
$('close').onclick=()=>modal.close();modal.onclick=e=>{if(e.target===modal)modal.close()};
$('go').onclick=()=>{
  if($('go').hidden)return;
  if(!pos)toggle();
  else if(!readerMode&&pos===last)poster();
  else if(list[pos].quiz)quiz();
  else detail();
};
if(readerMode)bindAtlasControls();else bindPlayerControls();
function bindPlayerControls(){
  $('menu').onclick=menu;$('stats').onclick=stats;$('poster').onclick=poster;
  $('play').onclick=toggle;
  $('track').onclick=()=>change(()=>{external=!external;notice(title())});
  $('mute').onclick=()=>change(()=>{muted=!muted});
  $('auto').onclick=()=>{
    if(auto){auto=false;update();notice('手动翻页，配乐可继续播放')}
    else{auto=true;go(pos);notice('播放时跟着音乐翻页')}
  };
  $('prev').innerHTML=icon('prev');$('prev').onclick=()=>go(pos-1);
  $('next').onclick=()=>pos===last?replay():go(pos+1);
  $('read').onclick=()=>{
    if(pos===last){replay();return}
    if(!pos&&!running){auto=false;muted=true}
    if(list[pos].quiz){detail();return}
    go(pos+1);
  };
}
function seek(t){
  time=clamp(t,0,duration);
  draw(scenes.reduce((j,v,i)=>time>=v.start?i:j,0));wave();
}
function scrub(e){
  const rect=el.getBoundingClientRect();seek((e.clientX-rect.left)/rect.width*duration)
}
let dragging=false,continueDrag=false;
if(el){
  el.onpointerdown=e=>{
    if(e.button!==0||!e.isPrimary)return;
    dragging=true;continueDrag=running;stop();el.setPointerCapture(e.pointerId);scrub(e);
  };
  el.onpointermove=e=>{if(dragging&&e.isPrimary)scrub(e)};
  el.onlostpointercapture=()=>{if(dragging&&continueDrag&&time<duration&&!document.hidden)play();dragging=false};
}
let swipe;
stage.addEventListener('touchstart',e=>{
  swipe=e.touches.length===1&&!e.target.closest('button,a')?[e.touches[0].clientX,e.touches[0].clientY]:null
},{passive:true});
stage.addEventListener('touchcancel',()=>{swipe=null});
stage.addEventListener('touchend',e=>{
  if(!swipe||modal.open)return;
  const x=swipe[0]-e.changedTouches[0].clientX,y=swipe[1]-e.changedTouches[0].clientY;swipe=null;
  if(Math.abs(x)>42&&Math.abs(x)>Math.abs(y)*1.2)go(pos+Math.sign(x))
},{passive:true});
window.addEventListener('keydown',e=>{
  if(modal.open||e.metaKey||e.altKey||e.ctrlKey)return;
  if(e.code==='Space'&&!e.target.closest('button,a,input')){e.preventDefault();if(readerMode)go(pos+1);else toggle();return}
  if(e.key==='Home'||e.key==='End'){e.preventDefault();go(e.key==='Home'?0:last);return}
  const d={ArrowRight:1,ArrowLeft:-1,PageUp:-1,PageDown:1}[e.key];
  if(d){e.preventDefault();if(e.target===el)change(()=>seek(time+d*3/ratio()));else go(pos+d)}
});
document.addEventListener('visibilitychange',()=>{if(document.hidden){resumeAfter=false;stop()}});
if(el)window.addEventListener('resize',resize);
document.title=readerMode?'bot learn '+s.year+' AI 年度报告':book.title.replace(/\n/g,'')+' · '+s.year+' Vibe Yearbook';
document.body.classList.toggle('demo',book.demo);$('year').textContent=s.year;
if(!readerMode)list.forEach((t,i)=>{
  const b=document.createElement('button');b.setAttribute('aria-label',t.title);b.title=t.title;
  b.onclick=()=>go(i);$('rail').append(b)
});
draw(0);if(el)resize();
