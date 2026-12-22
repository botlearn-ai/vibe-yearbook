// Cover animation uses only the projected first chapter and the public activity totals.
(function(){
const q=sel=>document.querySelector(sel);
function atlasStamp(){
 const shape=q('.atlas'),color={n:'#1e2451',w:'#fff',o:'#ff9423',y:'#ffc434',p:'#fa5451'};
 const box=(x,y,w,h,c='n')=>{
   const r=document.createElementNS('http://www.w3.org/2000/svg','rect');
   for(const [k,v] of Object.entries({x,y,width:w,height:h,fill:color[c]}))r.setAttribute(k,v);
   shape.append(r);
 };
 const twin=(x,y,w,h,c)=>{box(x,y,w,h,c);box(36-x-w,y,w,h,c)};
 box(2,10,32,15);box(4,24,28,4);box(7,27,22,3);box(10,29,16,2);
 twin(2,8,4,4);twin(3,7,2,1);twin(5,9,2,3);
 box(3,11,30,14,'o');twin(3,9,2,4,'o');twin(5,10,2,4,'o');box(5,24,26,3,'o');box(8,26,20,3,'o');box(10,29,16,1,'o');
 box(15,4,6,3);box(15,5,6,1,'y');
 twin(7,3,10,5);twin(9,1,6,9);twin(8,2,8,7);
 twin(8,3,8,5,'y');twin(9,2,6,7,'y');twin(9,4,6,3);twin(10,3,4,5);twin(10,4,2,1,'w');
 twin(9,11,5,2);twin(8,15,9,5,'w');twin(9,14,7,7,'w');
 twin(11,15,5,5);twin(12,15,1,1,'w');twin(5,20,5,3,'y');twin(6,19,3,5,'y');
 box(13,21,10,4);box(15,24,6,3);box(14,21,8,2,'w');box(15,25,6,1,'p');
}
atlasStamp();
const intro=list[1], count=s.messages, firstQuote=intro.quote||intro.body;
$('pressYear').textContent=s.year;
const name=book.displayName||book.owner?.name;
q('.recipient').textContent=name ? name+'，' : '';
if(book.tagline && Array.from(book.tagline).length<=18 && !book.tagline.includes('\n'))$('greeting').textContent=book.tagline;
else if(book.epithet)$('greeting').textContent='今年的你是「'+book.epithet.zh+'」';
if(book.owner?.photo){
 const portrait=new Image();
 portrait.id='portrait';
 portrait.src=book.owner.photo;
 portrait.alt=book.owner.name;
 q('.recipient').before(portrait);
}
q('.period').textContent=[s.first,s.last].map(x=>x.slice(5).replace('-','.')).join(' – ');
q('.tally strong').textContent=fmt(count);
q('.message-label time').textContent=intro.evidence[0].date.slice(5).replace('-','.');
q('.message-label span').textContent=intro.section.slice(0,12);
const text=Array.from(firstQuote.trim()),cut=Math.min(10,Math.ceil(text.length/2));
q('.snippet span').textContent=text.slice(0,cut).join('');
q('.continuation').textContent=text.slice(cut).join('');
const weeks=[];
series.forEach((n,i)=>{const j=Math.floor(i/7);weeks[j]=(weeks[j]||0)+n});
const max=Math.max(1,...weeks);
for(const n of weeks){
 const bar=document.createElement('i');
 bar.style.height=Math.max(1,Math.round(Math.sqrt(n/max)*7))/7*100+'%';
 q('.activity').append(bar);
}
const press=q('.press'),desk=q('.desk'),plates=[...q('.rig').querySelectorAll('.plate')],under=q('.underlay'),ext=q('.extension'),paper=q('.imprint'),hit=q('.hit'),story=q('.opening');
const copyPlate=(plate,cls)=>{const img=plate.cloneNode();img.className=cls;img.alt='';return img};
under.append(copyPlate(plates[0],'plate'));
paper.prepend(copyPlate(plates[2],'paper'));
const meter=document.createElement('div');meter.className='meter';q('.rig').append(meter);
q('.rig').setAttribute('aria-hidden','true');
const reduced=matchMedia('(prefers-reduced-motion: reduce)');
const end=2260;
let elapsed=0,anim=0,offset=0,cameraScale=1,stacked=false,wideMask=true;
function measure(){
 const w=press.clientWidth,h=press.clientHeight;
 if(!w||!h)return;
 stacked=w<=1.2*h;wideMask=w>.9*h;
 offset=stacked?0:Math.min(.214*w,.407*h);
 cameraScale=stacked?Math.min(1,1.01*h/desk.offsetWidth):Math.min(.913,.918*w/desk.offsetWidth);
 draw(elapsed)
}
const clamp=x=>Math.min(1,Math.max(0,x));
function draw(t){
 elapsed=t;
 const ramp=(a,b)=>clamp((t-a)/(b-a));
 const smooth=(a,b)=>{const x=ramp(a,b);return x*x*(3-2*x)};
 const out=(a,b)=>1-(1-ramp(a,b))**3;
 const pan=smooth(150,1570),reveal=smooth(80,780);
 desk.style.transform='translateX(calc(-50% + '+(offset*pan)+'px)) scale('+(1-(1-cameraScale)*pan)+')';
 ext.style.opacity=reveal;
 under.style.opacity=wideMask?1-reveal:1;
 plates[1].style.opacity=smooth(75,170);
 plates[2].style.opacity=smooth(1550,1650);
 const travel=ramp(270,1970);
 const teeth=travel*15;
 const feed=(Math.floor(teeth)+1-(1-teeth%1)**3)/15;
 paper.style.transform='translateY('+(91.1*(1-feed))+'%)';
 paper.style.opacity=smooth(180,260);
 meter.style.opacity=smooth(135,190)*(1-smooth(1550,1650));
 meter.style.setProperty('--fill',Math.min(1,feed*1.28));
 desk.style.setProperty('--printing',smooth(190,300)*(1-smooth(1820,1970)));
 story.style.opacity=t>0?1:0;
 [...story.children].forEach((el,i)=>{
   const start=[820,1080,1320,1590][i],x=out(start,start+630);
   el.style.opacity=x;
   el.style.translate=stacked?'0 '+((1-x)*16)+'px':((x-1)*4)+'vw 0'
 });
}
function phase(n){
 press.dataset.phase=n;
 document.body.classList.toggle('printed', n===2);
 story.inert=n!==2;
 hit.setAttribute('aria-label',n===2?'翻开我的年报':'跳过打印动画');
 q('.status').textContent=['','正在打印','今年发了'+count+'条消息。'+q('.snippet span').textContent+'……翻开年报，读完这句话。'][n];
}
function settle(){
 cancelAnimationFrame(anim);phase(2);draw(end);
}
const hold=600;
function startPrint(){
 cancelAnimationFrame(anim);
 if(reduced.matches){settle();return}
 phase(0);draw(0);
 let start;
 function update(now){
   start??=now;
   const t=now-start-hold;
   if(t>=end){
     settle();
   }else{
     if(t>=0){if(press.dataset.phase==='0')phase(1);draw(t)}
     anim=requestAnimationFrame(update)
   }
 }
 anim=requestAnimationFrame(update)
}
function advance(){
 if(press.dataset.phase==='2')$('read').click();else settle()
}
hit.onclick=advance;

press.onclick=e=>{if(!e.target.closest('button,.opening')&&press.dataset.phase!=='2')settle()};
new ResizeObserver(measure).observe(press);
measure();
if(reduced.matches)settle();
else {
 phase(0);draw(0);
 Promise.allSettled(plates.map(el=>el.decode())).then(()=>{
  if(!pos&&press.dataset.phase==='0')startPrint()
 });
}

window.addEventListener('keydown',e=>{
 if(pos||modal.open||e.altKey||e.ctrlKey||e.metaKey||e.repeat||e.target.closest('button'))return;
 if(e.key==='Enter'){e.preventDefault();advance()}
 if(e.key==='Escape')settle();
});
window.addEventListener('atlas-return',()=>{settle();measure()});
})();
