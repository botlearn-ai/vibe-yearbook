// The same print is shown, enlarged and saved. Only public, bounded facts reach the paper.
let printURL='',printBlob;
const posterTitle='AI 年度回忆录';
const receiptInk='#202852';
// Use the full message totals, independent of which agents made the story.
function mostUsedAgent(ranked,total){
  const [name,count]=ranked[0];
  if(name==='Other'||ranked[1]?.[1]===count)return null;
  return {name,share:(100*count/total).toFixed(1).replace(/\.0$/,'')+'%'};
}
const topAgent=book.chapters.some(c=>c.shareDefault===false&&
  (c.scene==='agents'||(c.scene==='assistant'&&[c.section,c.items[0].name].includes(nums[0][0]))))?null:mostUsedAgent(nums,s.messages);
// Render the very same offline SVG symbol used by the comparison board.
async function agentLogo(){
  const symbol=topAgent&&toolSymbol(topAgent.name);
  if(!symbol)return null;
  const svg=document.createElementNS(symbol.namespaceURI,'svg');
  svg.setAttribute('width','192');svg.setAttribute('height','192');
  svg.setAttribute('viewBox',symbol.getAttribute('viewBox'));
  const use=document.createElementNS(svg.namespaceURI,'use');
  use.setAttribute('href','#'+symbol.id);
  svg.append(symbol.cloneNode(true),use);
  const image=new Image();
  image.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(new XMLSerializer().serializeToString(svg));
  try{await image.decode();return image}catch{return null}
}
const logoReady=agentLogo();
function printFacts(){
  const facts=[];
  const stats=book.chapters.filter(c=>c.art==='stat'&&c.shareDefault!==false);
  // The receipt leads with the year's "most" lines, in the order a reader would retell them.
  // Habits and plain totals only fill the rows that are left.
  const metrics=[
    ['phrase','说得最多的话',/^[\d,]+\s*次$/,'bubble'],
    ['project','陪你最久的项目',/^[\d,]+\s*天$/,'heart'],
    ['calendar','连续使用 AI 最久的一次',/^[\d,]+\s*天$/,'calendar'],
    ['talk','最长的一场对话',/^[\d,]+\s*轮$/,'star'],
    ['night','最晚的一条消息',/^(?:[01]?\d|2[0-3]):[0-5]\d$/,'moon'],
    ['daily','消息最多的一天',/^[\d,]+\s*条$/,'ruler'],
    ['clock','最常开口的时段',/^(?:[01]?\d|2[0-3]):[0-5]\d$/,'clock']
  ];
  // Current drafts headline the phrase and put its count in the title.
  // Older drafts put the count directly in the metric.
  function metricValue(c){
    const value=c.items[0].value;
    // The headline may wrap the phrase in corner brackets.
    if(c.scene!=='phrase'||value.replace(/^「|」$/g,'')!==c.quote)return value;
    const counts=c.title.match(/[0-9][0-9,]*\s*次/g);
    return counts?.length===1?counts[0]:'';
  }
  // Only use fixed, reviewed labels for habits. Never copy a free-form item or quote.
  const publicChapters=book.chapters.filter(c=>c.shareDefault===true);
  const habits=[
    ['bubble','以「hi」开头的对话','场'],
    ['ping','问 AI 在不在','次','checkIn'],
    ['heart','写下「谢谢」','条'],
    ['ruler','提到「间距」','条','spacing'],
    ['pair','同一天用多款 AI','天','multiToolDays']
  ];
  for(const [icon,label,unit,key] of habits){
    const count=key&&publicChapters.find(c=>c.shareCounts?.[key])?.shareCounts[key];
    if(Number.isSafeInteger(count)&&count>0){
      facts.push([icon,label,fmt(count)+' '+unit]);
      continue;
    }
    const c=stats.find(c=>{
      if(!c.shareDefault)return false;
      const {name,value}=c.items[0];
      if(!/^[\d,]+\s*[场条次天]$/.test(value)||!value.endsWith(unit))return false;
      return name===label || (icon==='bubble'&&name==='先打招呼') || (icon==='ping'&&name==='问 AI 在吗');
    });
    if(c){
      const legacy=icon==='bubble'&&c.items[0].name==='先打招呼'&&!/^hi$/i.test(c.headline||c.quote);
      facts.push([icon,legacy?'用问候语开场':label,c.items[0].value]);
    }
  }
  // Up to four "most" lines. Habits only complete a sparse receipt, or add one closing row.
  const habitRows=facts.splice(0);
  for(const [scene,label,pattern,icon] of metrics){
    const chapter=stats.find(c=>c.scene===scene&&pattern.test(metricValue(c)));
    if(!chapter)continue;
    let name=label;
    if(scene==='phrase'){
      // Never publish arbitrary quotes or a user's private identifiers.
      if(!/^(hi|hello|ok|你好|继续|谢谢|好的|好了|在吗|还在吗|可以|好|辛苦了)$/i.test(chapter.quote))continue;
      name='说得最多的话「'+chapter.quote+'」';
    }
    if(facts.some(row=>row[0]===icon))continue;
    facts.push([icon,name,metricValue(chapter)]);
    if(facts.length===4)break;
  }
  const limit=facts.length<3?3:Math.min(5,facts.length+1);
  for(const row of habitRows){
    if(facts.length===limit)break;
    if(!facts.some(f=>f[0]===row[0]))facts.push(row);
  }
  if(facts.length>=3)return facts;
  const months=Array(12).fill(0);
  for(const counts of Object.values(s.monthly))counts.forEach((v,i)=>months[i]+=v);
  const day=new Date(Date.UTC(s.year,0,s.days.indexOf(peak)+1));
  const high=Math.max(...months);
  let streak=0,run=0;
  for(const n of s.days){
    run=n?run+1:0;
    streak=Math.max(streak,run);
  }
  const fallback=[
    ['star','一天最多发的消息',fmt(peak)+' 条'],
    ['calendar','有对话的月份',months.filter(Boolean).length+' 个月'],
    ['clock','记录跨度',1+(Date.parse(s.last)-Date.parse(s.first))/86400000+' 天'],
    ['heart','周末用 AI',s.days.filter((v,i)=>v&&[0,6].includes(new Date(Date.UTC(s.year,0,i+1)).getUTCDay())).length+' 天']
  ];
  if(s.days.filter(x=>x===peak).length===1)
    fallback.unshift(['calendar','发消息最多的一天',(day.getUTCMonth()+1)+' 月 '+day.getUTCDate()+' 日']);
  if(months.filter(x=>x===high).length===1)
    fallback.unshift(['clock','发消息最多的月份',(months.indexOf(high)+1)+' 月']);
  if(streak>=3&&!book.chapters.some(c=>c.scene==='calendar'))
    fallback.unshift(['calendar','连续使用 AI 最久',streak+' 天']);
  for(const row of fallback){
    if(!facts.some(f=>f[0]===row[0]))facts.push(row);
    if(facts.length===limit)break;
  }
  return facts;
}
function printLine(){
  if(book.posterLine)return book.posterLine.replace(/\s+/g,' ');
  const first=Number(s.first.slice(5,7))+' 月 '+Number(s.first.slice(8))+' 日';
  return first+'，你发了今年的第一条消息。';
}
function printLines(){
  const line=printLine(),chars=Array.from(line);
  let cut=chars.length;
  if(cut>14){
    const stops=chars.map((ch,i)=>/[，。！？、；]/.test(ch)?i+1:ch==='「'?i:0).filter(i=>i>=chars.length-15&&i<=15&&i>=4&&i<=chars.length-4);
    cut=stops.sort((a,b)=>Math.abs(a-chars.length/2)-Math.abs(b-chars.length/2))[0]||Math.ceil(cut/2);
  }
  return [chars.slice(0,cut).join(''),chars.slice(cut).join('')].filter(Boolean);
}
function pixel(ctx,kind,x,y,size){
  const icons={
    calendar:['#fb674b','0100010','1111111','1111111','1000001','1010101','1000001','1111111'],
    moon:['#8151d8','0011000','0110001','1110000','1110000','1111011','0111110','0011100'],
    bubble:['#3188e9','0111110','1111111','1010101','1111111','0111110','0011000','0010000'],
    ping:['#8551dc','0111110','1100011','0000011','0001110','0001000','0000000','0001000'],
    ruler:['#0baf96','1000001','1001001','1011101','1111111','1011101','1001001','1000001'],
    pair:['#ea9129','1111100','1000100','1011111','1010101','1111101','0010001','0011111'],
    heart:['#fc4f65','0110110','1111111','1111111','0111110','0011100','0001000'],
    star:['#ff9022','0001000','0011100','1111111','0111110','0011100','0110110','0100010'],
    clock:['#3188e9','0011100','0100010','1001001','1001101','1000001','0100010','0011100']
  };
  const [color,...rows]=icons[kind];ctx.fillStyle=color;
  rows.forEach((r,i)=>[...r].forEach((bit,j)=>{if(+bit)ctx.fillRect(x+j*size,y+i*size,size,size)}));
}
// Both surfaces use the same artwork coordinates. The live roller casts its
// own shadow, so only the static export needs the desk and baked-in shading.
const slip={left:100,width:1000,top:422,footer:1699,baseHeight:2555};
function drawPrint(facts,portrait,logo,scene){
  const canvas=document.createElement('canvas');
  // Extend the paper by whole perforations. The live slip uses the same crop.
  const more=(facts.length-3)*55,stamp=portrait?6*55:0,agentHeight=topAgent?4*55:0;
  const extra=more+stamp+agentHeight;
  const {left,width,top:edge,footer}=slip,right=left+width;
  const startX=left+104,endX=right-104,inner=endX-startX;
  canvas.width=1200;canvas.height=slip.baseHeight+extra;
  const c=canvas.getContext('2d'),navy=receiptInk;
  const face='"Avenir Next","PingFang SC","Microsoft YaHei",sans-serif';
  const mono='Menlo,"Courier New","PingFang SC",monospace';
  function type(text,x,y,size,max,weight=900,align='left',color=navy,font=face){
    c.font=weight+' '+size+'px '+font;c.textAlign=align;c.fillStyle=color;c.fillText(text,x,y,max);
  }
  function rule(y){
    c.save();c.strokeStyle='#9f989b';c.lineWidth=3;c.setLineDash([14,12]);
    c.beginPath();c.moveTo(startX,y);c.lineTo(endX,y);c.stroke();c.restore();
  }
  const roller=canvas.height-490;
  if(scene){
    const {desk,plate}=scene;
    // Extend the cover's desk and let one continuous strip run into its roller.
    c.fillStyle='#6bc5fb';c.fillRect(0,0,1200,canvas.height);
    // Keep the coffee, clips and pencil at the edges of the blue desk.
    function blendEdge(x,y,w,h,dx,dy){
      const fade=c.createLinearGradient(x,y,x+dx,y+dy);
      fade.addColorStop(0,'#6bc5fb00');fade.addColorStop(1,'#6bc5fb');
      c.fillStyle=fade;c.fillRect(x+Math.min(0,dx),y+Math.min(0,dy),w,h);
    }
    c.drawImage(desk,0,0,desk.width*.8,desk.height*.5,0,0,744,465);
    blendEdge(340,0,405,466,400,0);
    blendEdge(0,260,746,207,0,200);
    c.drawImage(desk,desk.width*.86,desk.height*.5,desk.width*.14,desk.height*.32,1053,600,168,384);
    blendEdge(1053,644,168,46,0,-45);
    blendEdge(1053,944,168,42,0,40);
    // The roller is wider than the old paper. Keep the keyboard and wordmark in frame.
    const scale=920/324;
    const top=roller-237*scale;
    c.drawImage(plate,600-450*scale,top,900*scale,507*scale);
    const blend=c.createLinearGradient(0,top+20,0,top+400);
    blend.addColorStop(0,'#6bc5fb');blend.addColorStop(1,'#6bc5fb00');
    c.fillStyle=blend;c.fillRect(0,top-2,1200,410);
  }
  c.save();
  c.beginPath();c.moveTo(left,roller-2);c.lineTo(left,edge+10);
  for(let x=left;x<right;x+=20){c.lineTo(x+10,edge);c.lineTo(x+20,edge+10)}
  c.lineTo(right,roller-2);c.closePath();
  const stock=c.createLinearGradient(left,455,right,roller-30);
  stock.addColorStop(0,'#fffdf0');stock.addColorStop(.52,'#fff6e8');stock.addColorStop(1,'#f9e6da');
  if(scene){c.shadowColor='#20457745';c.shadowOffsetY=16;c.shadowOffsetX=14;c.shadowBlur=33}
  c.fillStyle=stock;c.fill();c.restore();
  if(scene){
    const shade=c.createLinearGradient(0,roller-88,0,roller);
    shade.addColorStop(0,'#69434600');shade.addColorStop(1,'#58384469');
    c.fillStyle=shade;c.fillRect(left,roller-88,width,86);
  }
  for(let i=0;i<29+extra/55;i++)for(const x of [left+32,right-32]){
    const y=469+i*55;
    c.beginPath();c.arc(x,y,10,0,Math.PI*2);
    c.fillStyle=!scene||y<roller-170?'#6ac4fa':'#edcebd';c.fill();
    c.beginPath();c.arc(x,y,10,Math.PI,2*Math.PI);c.strokeStyle='#48396133';c.lineWidth=3;c.stroke();
  }
  if(scene){
    const {atlas}=scene;
    c.save();c.translate(155,249);c.rotate(-.088);
    type(s.year,0,0,185,434,700,'left',ink);
    type(posterTitle,0,105,47,445,700,'left',ink);
    c.restore();
    // The chin rests at the paper edge. Only the fingers cast shadows onto the slip.
    c.save();
    c.imageSmoothingQuality='high';
    c.beginPath();c.rect(0,0,1200,510);
    c.moveTo(740,432);
    for(let x=740;x<860;x+=20){c.lineTo(x+10,422);c.lineTo(x+20,432)}
    c.lineTo(860,490);c.lineTo(740,490);c.closePath();
    c.clip('evenodd');
    c.shadowColor='#24396b26';c.shadowOffsetY=10;c.shadowBlur=17;
    c.drawImage(atlas,560,20,500,500);
    c.restore();
  }
  const who=book.displayName||book.owner?.name;
  type((who?who+' ':'我')+'的年度小票',startX,550,43,482,700);
  type(book.demo?'虚构示例':[s.first,s.last].map(x=>x.slice(5).replace('-','.')).join('—'),endX,547,33,260,700,'right',navy,mono);
  rule(598);
  type(fmt(s.messages),startX-6,798,164,563,700);
  type('条消息',endX,792,49,180,700,'right');
  type(fmt(s.sessions)+' 场对话',startX,911,48,370,700);
  type(fmt(s.activeDays)+' 个活跃日',endX,911,48,370,700,'right');
  if(s.tokens)type('已记录 '+s.tokenLabels[s.tokens.total]+' Token',startX,955,32,endX-startX,600,'left','#696075');
  rule(971);
  c.save();
  if(topAgent){
    round(c,startX,1030,102,102,24,'#fff','#ecded4',3);
    if(logo)c.drawImage(logo,startX+12,1042,78,78);
    else type(topAgent.name[0],startX+51,1101,56,80,700,'center');
    type('最常用的 Agent',startX+134,1064,36,390,600,'left','#696075');
    type('消息占比',endX,1064,36,200,600,'right','#696075');
    type(topAgent.name,startX+134,1130,50,420,700);
    type(topAgent.share,endX,1130,50,204,700,'right');
    c.translate(0,agentHeight);
    rule(971);
  }
  const step=(360+more)/facts.length;
  facts.forEach(([icon,label,value],i)=>{
    const y=Math.round(1033+(i+.5)*step);
    pixel(c,icon,startX,y-39,6.5);
    type(label,startX+78,y,42,436,600);
    const start=startX+78+Math.min(436,c.measureText(label).width)+26;
    type(value,endX,y+2,48,275,700,'right');
    const end=endX-Math.min(275,c.measureText(value).width)-26;
    c.fillStyle='#aca2a6';
    for(let x=start;x<end;x+=16)c.fillRect(x,y-10,5,5);
  });
  c.translate(0,more);
  rule(1421);
  const lines=printLines();
  c.save();c.translate(600,1560);c.rotate(-.025);
  lines.forEach((l,i)=>{
    const y=(i-(lines.length-1)/2)*80+16;
    c.font='600 49px '+face;
    const w=Math.min(inner,c.measureText(l).width);
    if(i===lines.length-1)round(c,-w/2-8,y-16,w+16,25,4,'#ffd464');
    type(l,0,y,49,inner,600,'center');
  });
  c.restore();
  rule(footer);
  if(portrait){
    // Commemorative stamp with a tilted perforated edge and a cancellation.
    const {zh,en}=book.epithet,cy=footer+stamp/2;
    c.save();c.translate(endX-119,cy);c.rotate(.082);
    c.beginPath();c.moveTo(-109,-109);
    for(let i=0;i<4;i++){
      for(let j=0;j<10;j++){
        const x=-109+(j+.5)*21.8;
        c.arc(x,-109,5.7,Math.PI,0,true);
      }
      c.lineTo(109,-109);c.rotate(Math.PI/2)
    }
    c.closePath();c.save();c.shadowColor='#77483261';c.shadowOffsetY=6;c.shadowOffsetX=3;c.shadowBlur=9;
    c.fillStyle='#fffef6';c.fill();c.restore();
    c.strokeStyle='#c0987a';c.lineWidth=1.7;c.stroke();
    c.beginPath();c.rect(-92,-92,184,184);c.clip();
    c.drawImage(portrait,-146,-99,292,292);c.restore();
    c.save();c.translate(endX-251,cy+58);c.rotate(-.16);
    c.beginPath();c.arc(0,0,45,0,Math.PI*2);c.fillStyle='#fff4e5c7';c.fill();c.strokeStyle='#172e69';c.lineWidth=3.4;c.globalAlpha=.8;
    for(const r of [46,37]){c.beginPath();c.arc(0,0,r,0,Math.PI*2);c.stroke()}
    for(let y=-11;y<19;y+=11){
      c.beginPath();c.moveTo(43,y);c.bezierCurveTo(65,y-21,76,y+19,105,y-2);c.stroke();
    }
    type(s.year,0,9,24,64,900,'center','#172e69',mono);
    c.restore();
    pixel(c,'star',startX,cy-101,5.25);
    type('年 度 称 号',startX+55,cy-69,34,194,700,'left','#855130');
    // Leave a clear gutter before the postmark. Wrap unusually long translations
    // inside the same six rows, without changing the length of the receipt.
    const measure=text=>c.measureText(text).width;
    c.font='650 33px '+face;
    const wrap=measure(en)>466;
    type(zh,startX-2,cy+(wrap?18:32),wrap?70:80,466,900);
    if(wrap){
      const words=en.split(' ');
      c.font='650 33px '+face;
      const pairs=words.slice(1).map((_,i)=>[words.slice(0,i+1).join(' '),words.slice(i+1).join(' ')]);
      const widest=pair=>Math.max(...pair.map(measure));
      const lines=pairs.sort((a,b)=>widest(a)-widest(b))[0];
      lines.forEach((text,i)=>type(text,startX,cy+69+43*i,33,466,650,'left','#5d5971'));
    }else{
      type(en,startX,cy+102,37,466,650,'left','#5d5971');
    }
    rule(footer+stamp);
  }
  c.restore();
  if(!scene)return canvas;
  // Match the visible edge of the shield (its source has transparent side bearings)
  // to the text above. Centre the two columns between the last rule and the roller.
  const centerY=roller-201;
  c.save();c.translate(startX,centerY);
  c.drawImage(scene.brand,-10,-104,66,66);
  type('BotLearn',67,-53,49,380,700,'left',ink);
  type('做一本自己的',0,23,37,400,600,'left',ink);
  c.font='700 51px '+face;
  const titleWidth=Math.min(360,c.measureText(posterTitle).width);
  round(c,-3,81,titleWidth+8,18,4,'#ffda58');
  type(posterTitle,0,92,51,360,700,'left',ink);
  c.strokeStyle=red;c.lineWidth=7;c.lineCap=c.lineJoin='round';
  c.beginPath();c.moveTo(titleWidth+33,77);
  c.bezierCurveTo(369,81,421,44,384,33);
  c.bezierCurveTo(348,23,359,98,496,2);
  c.moveTo(462,2);c.lineTo(496,2);c.lineTo(486,35);c.stroke();
  c.restore();
  drawCourseQR(c,ink,red,false,{right:endX,centerY});
  return canvas;
}
function printDescription(facts){
  return [s.year+' '+posterTitle,book.displayName||book.owner?.name,s.first,s.last,summary,
    s.tokens&&("已记录 "+s.tokenLabels[s.tokens.total]+" Token"),
    topAgent&&('最常用的 Agent '+topAgent.name+'，消息占比 '+topAgent.share),
    ...facts.map(([,k,v])=>k+' '+v),printLine(),book.epithet?.zh,book.epithet?.en].filter(Boolean).join('，');
}
function titlePortrait(){
  if(!props.portrait)return null;
  const image=new Image();image.src=props.portrait;return image;
}

async function showResult(prop){
  const desk=element('div','desk finish-desk'),rig=element('div','rig');
  for(const plate of document.querySelectorAll('#intro .rig > .plate')){
    const copy=plate.cloneNode();
    copy.removeAttribute('style');copy.alt='';
    rig.append(copy);
  }
  rig.append(element('div','meter'));
  const base=element('div','machine-wrap'),slot=element('div','feed');
  const receipt=element('canvas','receipt'),facts=printFacts(),portrait=titlePortrait();
  receipt.setAttribute('role','img');
  receipt.setAttribute('aria-label',printDescription(facts));
  base.append(rig);desk.append(base,slot);
  // Mount the platen and the finished slip together so both start in the same frame.
  const pending=document.createComment('printing');
  prop.append(pending);
  const [logo]=await Promise.all([logoReady,portrait?.decode()]);
  if(!pending.isConnected)return;
  const artwork=drawPrint(facts,portrait,logo);
  // Crop from the serrated edge to the lip of the roller in poster coordinates.
  // Stop below the last rule. The invitation and QR belong only on the shared PNG.
  receipt.width=slip.width;receipt.height=artwork.height-slip.baseHeight+slip.footer+55-slip.top;
  prop.parentElement.style.setProperty('--paper-ratio',receipt.width/receipt.height);
  receipt.getContext('2d').drawImage(artwork,-slip.left,-slip.top);
  slot.append(receipt);pending.replaceWith(desk);
  bindPaperFeed(prop,desk);
  rememberResult();
}

// Start at the fully printed position. The entrance animation is decorative:
// no-motion readers get the entire ticket immediately. Rewind is optional.
function bindPaperFeed(prop,desk){
  const scroll=element('div','paper-scroll'),hint=element('button','feed-guide','重新出纸 ↓');
  scroll.tabIndex=0;
  scroll.setAttribute('role','region');
  scroll.setAttribute('aria-label','年度小票，上下滚动可收回或送出单据');
  hint.hidden=true;
  prop.append(scroll);scroll.append(hint);
  const range=()=>scroll.scrollHeight-scroll.clientHeight;
  scroll.scrollTop=range();
  function move(){
    const rewind=1-scroll.scrollTop/Math.max(1,range());
    desk.style.setProperty('--rewind',clamp(rewind,0,1));
    hint.hidden=rewind<.22;
  }
  scroll.addEventListener('scroll',move);
  hint.onclick=()=>{
    scroll.focus({preventScroll:true});
    scroll.scrollTo({top:range(),behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
  };
}

// Produce the original full-resolution poster only on request. Use the same PNG for
// preview, clipboard and download, including when returning to the modal.
async function openPoster(){
  sheet('我的年度海报');
  const status=add('p','正在生成海报…','print-status');
  status.setAttribute('role','status');
  const facts=printFacts();
  try{
    if(!printURL){
      const brand=document.querySelector('.brand-mark');
      const desk=new Image(),atlas=new Image(),plate=document.querySelectorAll('#intro .rig > .plate')[2];
      atlas.src='__ART_peek__';
      desk.src=getComputedStyle(document.body).getPropertyValue('--desktop-art').match(/data:image\/webp;base64,[\w+/=]+/)[0];
      const portrait=titlePortrait();
      const [logo]=await Promise.all([logoReady,brand.decode(),desk.decode(),plate.decode(),atlas.decode(),portrait?.decode()]);
      if(!status.isConnected||!modal.open)return;
      const canvas=drawPrint(facts,portrait,logo,{desk,plate,atlas,brand});
      const blob=await new Promise((resolve,reject)=>canvas.toBlob(blob=>blob?resolve(blob):reject(),'image/png'));
      if(!status.isConnected||!modal.open)return;
      printBlob=blob;
      printURL=URL.createObjectURL(blob);
    }
    const image=new Image();
    image.alt=printDescription(facts);
    image.src=printURL;await image.decode();
    if(!status.isConnected||!modal.open)return;
    const pane=element('button','poster-paper');
    pane.setAttribute('aria-label','放大海报');
    pane.setAttribute('aria-pressed','false');
    pane.onclick=()=>{
      const expand=pane.getAttribute('aria-pressed')!=='true';
      pane.setAttribute('aria-pressed',String(expand));
      pane.setAttribute('aria-label',expand?'缩小海报':'放大海报');
      pane.scrollTop=0;
    };
    pane.append(image);
    const actions=element('div','poster-actions');
    const copy=element('button','btn copy-png','复制图片'),save=element('a','btn','保存图片');
    copy.prepend(actionIcon('copy-icon'));
    save.prepend(actionIcon('download-icon'));
    save.href=printURL;save.download='botlearn-'+s.year+'-年度小票.png';
    copy.onclick=async()=>{
      copy.disabled=true;
      try{
        await navigator.clipboard.write([new ClipboardItem({'image/png':printBlob})]);
        status.textContent='图片已复制，可以直接粘贴。';
      }catch{
        status.textContent='浏览器未允许复制，请长按或右键复制图片，也可以保存到本地。';
      }finally{copy.disabled=false}
    };
    actions.append(copy,save);
    status.textContent='';
    status.before(pane);status.after(actions);
  }catch(e){
    if(status.isConnected)status.textContent='海报生成失败，请关闭后重试。';
  }
}
