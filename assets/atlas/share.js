// The picker and exported PNG share the same order, artwork and public copy.
const entries=list.slice(1,-2);
const palette={
  work:['#c6eaff','#123675'],launch:['#b3ebff','#103566'],calendar:['#bff6e1','#104c45'],
  talk:['#ffaacc','#661c44'],daily:['#ffe0a9','#73273d'],night:['#141844','#fff3de'],
  clock:['#e3d5ff','#421e71'],phrase:['#95e8d7','#16395b'],threads:['#bfdcff','#13376b'],
  switch:['#c4f3fa','#123557'],revise:['#ffc9b9','#68273a'],agents:['#c8dcff','#153878'],
  assistant:['#ffdfb9','#70263d'],growth:['#e4d5ff','#392562'],epithet:['#202054','#fff1d0'],
  promises:['#ffd4d2','#681e44'],thanks:['#ffd2df','#6e2639'],project:['#ffe596','#552248'],
  first:['#d3ebff','#183867']
};
function paperColors(t){
  if(t.scene==='assistant'&&t.section==='Codex')return ['#b0f0e1','#174542'];
  return palette[t.scene]||palette.first;
}
const priorities=['calendar','talk','daily','night','clock','phrase','revise','agents','growth','epithet'];
const eligible=entries.filter(t=>t.scene!=='work'&&t.shareDefault!==false);
const recommended=eligible.filter(t=>t.shareDefault);
if(!recommended.length){
  const safe=eligible.filter(t=>!t.quote&&!['growth','promises','epithet','assistant','phrase'].includes(t.scene));
  for(const key of priorities){
    const hit=safe.find(t=>t.scene===key);
    if(hit)recommended.push(hit);
  }
  for(const t of safe)if(!recommended.includes(t))recommended.push(t);
  recommended.splice(5);
}
const picked=new Set(recommended);
let printURL='',choiceScroll=0;
function sectionName(t){return t.section.replace(/^你的特别之处\s*·\s*/,'')||t.title.replace(/\n/g,'')}
function highlight(t){
  if(t.art==='stat'||t.scene==='assistant')return t.items[0].value;
  if(t.art==='epithet')return book.epithet.zh;
  return '';
}
function showChoices(prop){
  const panel=$('customize'),count=element('strong','picked-count'),reset=element('button','restore','恢复推荐');
  const cards=element('div','choices');
  if(!recommended.length)reset.hidden=true;
  count.setAttribute('aria-live','polite');
  panel.append(count,reset);
  cards.setAttribute('role','group');cards.setAttribute('aria-label','选择长图内容');
  prop.append(cards);
  function refresh(){
    count.textContent='已选 '+picked.size+' / '+entries.length+' 页';
    $('read').disabled=!picked.size;
    reset.disabled=picked.size===recommended.length&&recommended.every(t=>picked.has(t));
    [...cards.children].forEach((card,i)=>card.querySelector('input').checked=picked.has(entries[i]));
  }
  reset.onclick=()=>{picked.clear();for(const t of recommended)picked.add(t);refresh()};
  entries.forEach(t=>{
    const card=element('label','choice'),input=element('input',''),img=document.createElement('canvas');
    const [bg,color]=paperColors(t);
    card.style.setProperty('--stock',bg);card.style.color=color;
    input.type='checkbox';input.setAttribute('aria-label',sectionName(t)+'，'+t.title);
    input.onchange=()=>{if(input.checked)picked.add(t);else picked.delete(t);refresh()};
    img.width=img.height=400;img.setAttribute('aria-hidden','true');
    const title=element('strong','',highlight(t)||t.title.replace(/\n/g,''));
    if(!highlight(t)||highlight(t).length>7)title.className='wordy';
    const name=element('span','',sectionName(t));
    card.append(img,name,title,input);
    if(highlight(t))card.append(element('small','',t.scene==='work'?'含作品截图':t.title.replace(/\n/g,'')));
    cards.append(card);
    loadIllustration(t).then(pic=>paintArt(img.getContext('2d'),t,pic)).catch(()=>img.hidden=true);
  });
  refresh();
  prop.scrollTop=choiceScroll;
  prop.onscroll=()=>{choiceScroll=prop.scrollTop};
}
function savePrint(){
  if(!printURL)return;
  const a=document.createElement('a');
  a.download='botlearn-'+s.year+'-年度长图.png';
  a.href=printURL;a.click();
}
async function showPrint(prop){
  const chosen=entries.filter(t=>picked.has(t));
  const edit=element('button','restore','重新选择');
  edit.onclick=()=>go(last-1);
  $('customize').append(element('strong','picked-count','已选 '+chosen.length+' 页'),edit);
  const status=element('p','printing','正在排版…');
  status.setAttribute('role','status');
  prop.append(status);prop.scrollTop=0;
  try{
    const blob=await makePrint(chosen,()=>status.isConnected);
    if(!status.isConnected)return;
    const image=new Image();
    image.alt='我的 '+s.year+' AI 年度长图，包含'+chosen.map(sectionName).join('、');
    printURL=URL.createObjectURL(blob);
    image.src=printURL;
    await image.decode();
    if(!status.isConnected)return;
    status.replaceWith(image);
    $('read').disabled=false;
  }catch(e){
    if(status.isConnected)status.textContent='长图生成失败，请返回调整选择后重试。';
  }
}
const images=new Map();
function getPicture(src){
  if(!src)return Promise.resolve(null);
  if(!images.has(src)){
    const img=new Image();img.src=src;
    images.set(src,img.decode().then(()=>img));
  }
  return images.get(src);
}
const customArt=new Set(['switch','threads','assistant','growth']);
function loadIllustration(t){
  if(customArt.has(t.scene))return Promise.resolve(null);
  const src=t.scene==='work'?firstWork:t.scene==='promises'?props.thanks:props[t.scene]||plates[t.backdrop];
  return getPicture(src||mascot().src);
}
const family='"Avenir Next","PingFang SC","Microsoft YaHei",sans-serif';
function lettering(ctx,str,x,y,size,color,width,weight=800,align='left'){
  ctx.fillStyle=color;ctx.textAlign=align;ctx.font=weight+' '+size+'px '+family;
  ctx.fillText(str,x,y,width);
}
function drawMiniature(ctx,t,color){
  const kind=t.scene;
  ctx.save();
  ctx.translate(200,200);ctx.rotate(-.07);ctx.translate(-200,-200);
  if(kind==='assistant'){
    const bars=s.monthly[t.section]||[],max=Math.max(1,...bars);
    round(ctx,24,70,350,275,35,'#20296030');
    round(ctx,24,60,350,275,35,pap);
    lettering(ctx,t.section,53,117,35,color,252);
    lettering(ctx,fmt(s.runtimes[t.section])+' 条消息',54,156,23,color,290,700);
    bars.forEach((v,i)=>{
      const h=Math.max(6,108*v/max);
      round(ctx,53+i*25,302-h,16,h,8,v===max?red:color);
    });
  }else if(kind==='threads'){
    for(let i=0;i<4;i++){
      const left=i%2===0,x=left?38:132,y=42+i*79;
      const fill=left?'#fffdf5':'#4775dc';
      round(ctx,x,y+5,218,64,26,'#19426932');
      round(ctx,x,y,218,64,26,fill);
      ctx.beginPath();
      ctx.moveTo(x+(left?32:160),y+55);ctx.lineTo(x+(left?3:217),y+76);
      ctx.lineTo(x+(left?12:202),y+40);ctx.fill();
      if(i===3)for(let j=0;j<3;j++)round(ctx,x+63+36*j,y+25,15,15,8,pap);
      else round(ctx,x+24,y+25,117+(i%3)*24,14,7,left?'#93beff':'#bbdbff');
    }
  }else if(kind==='switch'){
    const names=nums.filter(([,n])=>n>0).slice(0,3);
    names.forEach(([name,n],i)=>{
      const x=26+26*i,y=49+76*i;
      round(ctx,x,y,289,101,20,['#ffad83','#8acfb7','#ffda7a'][i]);
      lettering(ctx,name,x+20,y+53,30,ink,248);
    });
    round(ctx,77,291,240,64,19,ink);
    lettering(ctx,'⌘   +   TAB',197,336,33,pap,200,900,'center');
  }else if(kind==='growth'){
    const labels=t.growth.map(g=>g.area);
    round(ctx,55,42,294,330,25,'#9369d4');
    round(ctx,55,32,294,327,25,pap);
    for(let j=0;j<6;j++)round(ctx,87+j*43,15,14,45,7,color);
    labels.forEach((label,i)=>{
      round(ctx,86,93+62*i,35,35,10,'#c6efcd');
      lettering(ctx,'✓',103,122+i*62,28,'#166155',31,850,'center');
      lettering(ctx,label,138,122+i*62,28,color,179);
    });
  }
  ctx.restore();
}

// All chapter art uses a 400 × 400 local space, including the small selection thumbnails.
function paintArt(ctx,t,img){
  const k=t.scene,[bg,color]=paperColors(t);
  if(customArt.has(k))return drawMiniature(ctx,t,color);
  ctx.save();
  if(['talk','night','phrase','epithet'].includes(k)){
    const w=400*img.width/img.height;
    ctx.beginPath();ctx.rect(0,0,400,400);ctx.clip();
    ctx.drawImage(img,400-w,0,w,400);
    const fade=ctx.createLinearGradient(0,0,125,0);
    fade.addColorStop(0,bg);fade.addColorStop(1,bg+'00');
    ctx.fillStyle=fade;ctx.fillRect(0,0,125,400);
    if(k==='epithet'){
      lettering(ctx,book.epithet.zh,212,301,39,ink,230,900,'center');
      lettering(ctx,book.epithet.en,212,332,18,ink,228,700,'center');
    }
    if(k==='phrase')lettering(ctx,t.quote?.length<=12&&t.shareText?.includes(t.quote)?t.quote:highlight(t),207,79,32,ink,176,900,'center');
  }else if(k==='work'){
    ctx.translate(200,200);ctx.rotate(.07);
    const scale=Math.min(359/img.width,333/img.height),w=img.width*scale,h=img.height*scale;
    round(ctx,-w/2-10,-h/2-10,w+20,h+20,16,'#fff8ef');
    ctx.drawImage(img,-w/2,-h/2,w,h);
  }else{
    ctx.translate(200,200);ctx.rotate(.055);ctx.translate(-174,-174);ctx.scale(.87,.87);
    const h=400*img.height/img.width;
    ctx.drawImage(img,0,(400-h)/2,400,h);
    if(k==='calendar'){
      lettering(ctx,t.evidence[0].date.slice(0,7).replace('-',' / '),200,165,26,'white',228,900,'center');
      const month=Number(t.evidence[0].date.slice(5,7));
      const start=new Date(Date.UTC(s.year,month-1,1));
      const offset=(start-Date.UTC(s.year,0,1))/86400000;
      const total=new Date(Date.UTC(s.year,month,0)).getUTCDate();
      for(let day=1;day<=total;day++){
        const i=day-1+start.getUTCDay(),x=65+i%7*45,y=216+Math.floor(i/7)*24;
        const count=s.days[offset+day-1];
        if(count)round(ctx,x-18,y-17,36,22,7,'rgba(255,143,42,'+(.25+.75*count/peak)+')');
        lettering(ctx,day,x,y,16,ink,35,800,'center');
      }
    }else if(k==='daily'){
      const date=new Date(t.evidence[0].date+'T00:00:00Z');
      const day=s.days[(date-Date.UTC(s.year,0,1))/86400000]===peak?date:new Date(Date.UTC(s.year,0,1+s.days.indexOf(peak)));
      lettering(ctx,(day.getUTCMonth()+1)+' 月',200,153,35,color,220,850,'center');
      lettering(ctx,day.getUTCDate(),200,289,121,color,223,950,'center');
    }else if(k==='clock'){
      const time=highlight(t).match(/(\d\d?):(\d\d)/);
      ctx.translate(200,218);
      if(time){
        for(const [angle,len,w] of [[+time[1]*30+time[2]/2,52,12],[time[2]*6,79,8]]){
          ctx.save();ctx.rotate(angle*Math.PI/180);round(ctx,-w/2,-len,w,len+9,w/2,ink);ctx.restore();
        }
        round(ctx,-9,-9,18,18,9,red);
      }else lettering(ctx,'✦',0,28,82,color,120,800,'center');
    }
  }
  ctx.restore();
}

function wrapCopy(ctx,str,width,size,weight){
  ctx.font=weight+' '+size+'px '+family;
  const result=[];
  let line='';
  for(const ch of str.replace(/\s+/g,' ').trim()){
    if(line&&ctx.measureText(line+ch).width>width&&!/[。，、！？：」”）]/.test(ch)){
      result.push(line);line='';
    }
    line+=ch;
  }
  if(line)result.push(line);
  return result;
}
function layoutChapter(ctx,t){
  const metric=highlight(t);
  const title=t.title.replace(/\n/g,'');
  const heading=wrapCopy(ctx,title,606,54,900);
  if(heading.length===2&&heading[1].length<5){
    const mid=title.search(/[，。？！]/);
    if(mid>1&&mid<title.length-3&&Math.max(mid+1,title.length-mid-1)<=12){
      heading.splice(0,2,title.slice(0,mid+1),title.slice(mid+1));
    }else if(title.length<=13)heading.splice(0,2,title);
  }
  const body=wrapCopy(ctx,t.shareText||t.body,615,39,600);
  let extra=[];
  if(t.scene==='agents')extra=t.items.map(x=>x.name+'   '+x.value);
  if(t.scene==='assistant')extra=t.items.slice(1,4).map(x=>x.name+'  '+x.value);
  if(!t.shareText&&t.promises)extra=t.promises.map(x=>x.text);
  if(!t.shareText&&t.growth)extra=t.growth.map(x=>x.area+' · '+x.before+' → '+x.after);
  if(t.art==='records'&&t.scene!=='assistant')extra=t.items.map(x=>x.name+'  '+x.value);
  const rows=t.scene==='agents'?extra:extra.flatMap(v=>wrapCopy(ctx,v,1000,37,750));
  const base=105+(metric?112:0)+heading.length*67+21+body.length*55+60;
  return {t,heading,metric,body,rows,base:Math.max(base,462),h:Math.max(base,462)+(rows.length?rows.length*56+89:0)};
}
function drawChapter(ctx,block,img,index){
  const {t,heading,metric,body,rows,base,h}=block;
  const [bg,color]=paperColors(t);
  ctx.fillStyle=bg;ctx.fillRect(0,0,1200,h+1);
  const edge=['talk','night','phrase','epithet'].includes(t.scene);
  const size=edge?Math.min(base,505):485;
  ctx.save();
  ctx.translate(1200-size,edge?base-size:(base-size)/2);
  ctx.scale(size/400,size/400);
  paintArt(ctx,t,img);
  ctx.restore();
  const left=68;
  round(ctx,left,53,77,51,16,color);
  lettering(ctx,pad(index+1),left+38,91,35,bg,65,900,'center');
  lettering(ctx,sectionName(t),left+97,91,36,color,488,750);
  let y=115;
  if(metric){
    y+=100;
    lettering(ctx,metric,left,y,104,color,580,1000);
    y+=12;
  }
  for(const line of heading)lettering(ctx,line,left,y+=67,54,color,625,900);
  y+=21;
  for(const line of body)lettering(ctx,line,left,y+=55,39,color,637,600);
  if(rows.length){
    round(ctx,64,base-14,1072,h-base-30,30,'#ffffffa6');
    rows.forEach((line,i)=>{
      const y=base+43+56*i;
      lettering(ctx,line,92,y,37,color,t.scene==='agents'?505:1016,750);
      if(t.scene==='agents'){
        const pct=clamp(parseFloat(t.items[i]?.value)||0,0,100);
        round(ctx,635,y-27,450,25,12,'#d4e1f6');
        if(pct)round(ctx,635,y-27,4.5*pct,25,12,['#ff8957','#5774f4','#18a789'][i%3]);
      }
    });
  }
}
function printCover(ctx,plate){
  ctx.fillStyle='#78caff';ctx.fillRect(0,0,1200,690);
  ctx.drawImage(plate,0,48,1200,675);
  const wash=ctx.createLinearGradient(0,0,0,370);
  wash.addColorStop(0,'#9bdcff');wash.addColorStop(.6,'#9bdcfff5');wash.addColorStop(1,'#9bdcff00');
  ctx.fillStyle=wash;ctx.fillRect(0,0,1200,370);
  const name=book.displayName||book.owner?.name;
  lettering(ctx,'bot learn',64,81,50,ink,245,1000);
  lettering(ctx,(name?name+' 的':'我的')+' Vibe Coding 年报'+(book.demo?' · 虚构示例':''),1136,78,35,ink,780,800,'right');
  lettering(ctx,s.year+' Vibe Coding 年度总结',600,215,106,ink,1060,1000,'center');
  ctx.fillStyle=pap;ctx.fillRect(0,675,1200,239);
  [[s.messages,'条消息'],[s.sessions,'场对话'],[s.activeDays,'个活跃日']].forEach(([num,label],i)=>{
    const x=232+i*368;
    lettering(ctx,fmt(num),x,795,87,ink,330,1000,'center');
    lettering(ctx,label,x,859,39,ink,325,700,'center');
    if(i)round(ctx,x-185,745,3,112,1,'#dfd9cb');
  });
}
async function makePrint(chapters,active){
  const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');
  const layout=chapters.map(t=>layoutChapter(ctx,t));
  const height=914+layout.reduce((n,block)=>n+block.h,0)+490;
  // Keep one PNG, even on phones with lower canvas dimension and area limits.
  const scale=Math.min(1,15500/height,Math.sqrt(15000000/(height*1200)));
  canvas.width=Math.floor(1200*scale);canvas.height=Math.floor(height*scale);
  ctx.scale(canvas.width/1200,canvas.height/height);
  const plate=document.querySelector('.plate');
  await plate.decode();
  printCover(ctx,plate);
  ctx.translate(0,914);
  for(const [i,block] of layout.entries()){
    if(!active())return;
    const img=await loadIllustration(block.t);
    drawChapter(ctx,block,img,i);
    ctx.translate(0,block.h);
  }
  const footer=document.createElement('canvas');footer.width=1200;footer.height=490;
  const c=footer.getContext('2d');c.fillStyle=pap;c.fillRect(0,0,1200,490);
  lettering(c,'bot learn',94,151,62,ink,500,950);
  drawCourseQR(c,ink,red,false,true);
  ctx.drawImage(footer,0,0);
  return new Promise((resolve,reject)=>canvas.toBlob(blob=>blob?resolve(blob):reject(),'image/png'));
}
