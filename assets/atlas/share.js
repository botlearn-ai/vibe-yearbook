// The same print is shown, enlarged and saved. Only public, bounded facts reach the paper.
let printURL='',printBlob;
const receiptInk='#202852';
function printFacts(){
  const facts=[];
  const stats=book.chapters.filter(c=>c.art==='stat'&&c.shareDefault!==false);
  // Current drafts headline the phrase and put its count in the title.
  // Older drafts put the count directly in the metric.
  function metricValue(c){
    const value=c.items[0].value;
    if(c.scene!=='phrase'||value!==c.quote)return value;
    const counts=c.title.match(/[0-9][0-9,]*\s*次/g);
    return counts?.length===1?counts[0]:'';
  }
  const metrics=[
    ['calendar','连续活跃',/^[\d,]+\s*天$/,'calendar'],
    ['night','最晚发消息',/^(?:[01]?\d|2[0-3]):[0-5]\d$/,'moon'],
    ['phrase','常说的话',/^[\d,]+\s*次$/,'bubble'],
    ['talk','最长的一场对话',/^[\d,]+\s*轮$/,'star'],
    ['thanks','说过「谢谢」',/^[\d,]+\s*次$/,'heart'],
    ['clock','最活跃的时段',/^(?:[01]?\d|2[0-3]):[0-5]\d$/,'clock'],
    ['daily','单日最多消息',/^[\d,]+\s*条$/,'star']
  ];
  for(const [scene,label,pattern,icon] of metrics){
    const chapter=stats.find(c=>c.scene===scene&&pattern.test(metricValue(c)));
    if(!chapter)continue;
    let name=label;
    if(scene==='phrase'){
      // Never publish arbitrary quotes or a user's private identifiers.
      if(!/^(hi|hello|ok|你好|继续|谢谢|好的|好了|在吗|还在吗|可以|好|辛苦了)$/i.test(chapter.quote))continue;
      name='说过「'+chapter.quote+'」';
    }
    if(facts.some(row=>row[0]===icon))continue;
    facts.push([icon,name,metricValue(chapter)]);
    if(facts.length===3)return facts;
  }
  const months=Array(12).fill(0);
  for(const counts of Object.values(s.monthly))counts.forEach((v,i)=>months[i]+=v);
  const day=new Date(Date.UTC(s.year,0,s.days.indexOf(peak)+1));
  const high=Math.max(...months);
  const fallback=[
    ['star','单日最多消息',fmt(peak)+' 条'],
    ['calendar','有对话的月份',months.filter(Boolean).length+' 个月'],
    ['clock','记录跨度',1+(Date.parse(s.last)-Date.parse(s.first))/86400000+' 天'],
    ['heart','周末活跃',s.days.filter((v,i)=>v&&[0,6].includes(new Date(Date.UTC(s.year,0,i+1)).getUTCDay())).length+' 天']
  ];
  if(s.days.filter(x=>x===peak).length===1)
    fallback.unshift(['calendar','最忙的一天',(day.getUTCMonth()+1)+' 月 '+day.getUTCDate()+' 日']);
  if(months.filter(x=>x===high).length===1)
    fallback.unshift(['clock','最活跃的月份',(months.indexOf(high)+1)+' 月']);
  for(const row of fallback){
    if(!facts.some(f=>f[0]===row[0]))facts.push(row);
    if(facts.length===3)break;
  }
  return facts;
}
function printLine(){
  if(book.posterLine)return book.posterLine.replace(/\s+/g,' ');
  const first=Number(s.first.slice(5,7))+' 月 '+Number(s.first.slice(8))+' 日';
  return first+'，这份记录从这里开始。';
}
function pixel(ctx,kind,x,y,size){
  const icons={
    calendar:['#fb674b','0100010','1111111','1111111','1000001','1010101','1000001','1111111'],
    moon:['#8151d8','0011000','0110001','1110000','1110000','1111011','0111110','0011100'],
    bubble:['#3188e9','0111110','1111111','1010101','1111111','0111110','0011000','0010000'],
    heart:['#fc4f65','0110110','1111111','1111111','0111110','0011100','0001000'],
    star:['#ff9022','0001000','0011100','1111111','0111110','0011100','0110110','0100010'],
    clock:['#3188e9','0011100','0100010','1001001','1001101','1000001','0100010','0011100']
  };
  const [color,...rows]=icons[kind];ctx.fillStyle=color;
  rows.forEach((r,i)=>[...r].forEach((bit,j)=>{if(+bit)ctx.fillRect(x+j*size,y+i*size,size,size)}));
}
// Both surfaces use the same artwork coordinates. The live roller casts its
// own shadow, so only the static export needs the desk and baked-in shading.
function drawPrint(facts,portrait,scene){
  const canvas=document.createElement('canvas');
  // Give the title its own five rows of perforations, leaving the rest of the paper intact.
  const extra=portrait?5*55:0;
  canvas.width=1200;canvas.height=2500+extra;
  const c=canvas.getContext('2d'),navy=receiptInk;
  const face='"Avenir Next","PingFang SC","Microsoft YaHei",sans-serif';
  const mono='Menlo,"Courier New","PingFang SC",monospace';
  function type(text,x,y,size,max,weight=900,align='left',color=navy,font=face){
    c.font=weight+' '+size+'px '+font;c.textAlign=align;c.fillStyle=color;c.fillText(text,x,y,max);
  }
  function rule(y){
    c.save();c.strokeStyle='#9f989b';c.lineWidth=3;c.setLineDash([14,12]);
    c.beginPath();c.moveTo(241,y);c.lineTo(959,y);c.stroke();c.restore();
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
    c.drawImage(desk,desk.width*.86,desk.height*.5,desk.width*.14,desk.height*.32,1032,600,168,384);
    blendEdge(1032,644,168,46,0,-45);
    blendEdge(1032,944,168,42,0,40);
    const scale=920/324;
    const top=roller-237*scale;
    c.drawImage(plate,600-450*scale,top,900*scale,507*scale);
    const blend=c.createLinearGradient(0,top+20,0,top+400);
    blend.addColorStop(0,'#6bc5fb');blend.addColorStop(1,'#6bc5fb00');
    c.fillStyle=blend;c.fillRect(0,top-2,1200,410);
  }
  c.save();
  c.beginPath();c.moveTo(140,roller-2);c.lineTo(140,432);
  for(let x=140;x<1060;x+=20){c.lineTo(x+10,422);c.lineTo(x+20,432)}
  c.lineTo(1060,roller-2);c.closePath();
  const stock=c.createLinearGradient(146,455,1050,roller-30);
  stock.addColorStop(0,'#fffdf0');stock.addColorStop(.52,'#fff6e8');stock.addColorStop(1,'#f9e6da');
  if(scene){c.shadowColor='#20457745';c.shadowOffsetY=16;c.shadowOffsetX=14;c.shadowBlur=33}
  c.fillStyle=stock;c.fill();c.restore();
  if(scene){
    const shade=c.createLinearGradient(0,roller-88,0,roller);
    shade.addColorStop(0,'#69434600');shade.addColorStop(1,'#58384469');
    c.fillStyle=shade;c.fillRect(140,roller-88,920,86);
  }
  for(let i=0;i<28+extra/55;i++)for(const x of [172,1028]){
    const y=469+i*55;
    c.beginPath();c.arc(x,y,10,0,Math.PI*2);
    c.fillStyle=!scene||y<roller-170?'#6ac4fa':'#edcebd';c.fill();
    c.beginPath();c.arc(x,y,10,Math.PI,2*Math.PI);c.strokeStyle='#48396133';c.lineWidth=3;c.stroke();
  }
  if(scene){
    const {atlas}=scene;
    c.save();c.translate(140,255);c.rotate(-.088);
    type(s.year,0,0,203,462,1000,'left','#fff9ee');
    type('Vibe Coding 年度总结',0,105,65,460,1000,'left',ink);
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
  type((who?who+' ':'我')+'的年度打印单',237,551,47,447);
  type(book.demo?'虚构示例':[s.first,s.last].map(x=>x.slice(5).replace('-','.')).join('—'),960,548,34,260,700,'right',navy,mono);
  rule(598);
  type(fmt(s.messages),234,802,181,520,1000);
  type('条消息',957,796,54,179,900,'right');
  type(fmt(s.sessions)+' 场对话',242,915,52,343,850);
  type(fmt(s.activeDays)+' 个活跃日',958,915,52,350,850,'right');
  rule(971);
  facts.forEach(([icon,label,value],i)=>{
    const y=1083+i*119;
    pixel(c,icon,241,y-43,7);
    type(label,317,y,45,336,800);
    const start=317+Math.min(336,c.measureText(label).width)+23;
    type(value,958,y+2,54,270,900,'right');
    const end=958-Math.min(270,c.measureText(value).width)-22;
    c.fillStyle='#978f96';
    for(let x=start;x<end;x+=16)c.fillRect(x,y-10,5,5);
  });
  rule(1382);
  const line=printLine(),chars=Array.from(line);
  let cut=chars.length;
  if(cut>14){
    const stops=chars.map((ch,i)=>/[，。！？、；]/.test(ch)?i+1:0).filter(i=>i>=chars.length-15&&i<=15&&i>=4&&i<=chars.length-4);
    cut=stops.sort((a,b)=>Math.abs(a-chars.length/2)-Math.abs(b-chars.length/2))[0]||Math.ceil(cut/2);
  }
  const lines=[chars.slice(0,cut).join(''),chars.slice(cut).join('')].filter(Boolean);
  c.save();c.translate(600,1513);c.rotate(-.025);
  lines.forEach((l,i)=>{
    const y=(i-(lines.length-1)/2)*74+16;
    c.font='900 54px '+face;
    const w=Math.min(718,c.measureText(l).width);
    if(i===lines.length-1)round(c,-w/2-8,y-16,w+16,25,4,'#ffd464');
    type(l,0,y,54,718,900,'center');
  });
  c.restore();
  rule(1644);
  if(portrait){
    // Commemorative stamp with a tilted perforated edge and a cancellation.
    const {zh,en}=book.epithet,cy=1644+extra/2;
    c.save();c.translate(852,cy);c.rotate(.082);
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
    c.save();c.translate(720,cy+58);c.rotate(-.16);
    c.beginPath();c.arc(0,0,45,0,Math.PI*2);c.fillStyle='#fff4e5c7';c.fill();c.strokeStyle='#172e69';c.lineWidth=3.4;c.globalAlpha=.8;
    for(const r of [46,37]){c.beginPath();c.arc(0,0,r,0,Math.PI*2);c.stroke()}
    for(let y=-11;y<19;y+=11){
      c.beginPath();c.moveTo(43,y);c.bezierCurveTo(65,y-21,76,y+19,105,y-2);c.stroke();
    }
    type(s.year,0,9,24,64,900,'center','#172e69',mono);
    c.restore();
    pixel(c,'star',242,cy-98,5.5);
    type('年 度 称 号',298,cy-64,36,194,800,'left','#855130');
    // Leave a clear gutter before the postmark. Wrap unusually long translations
    // inside the same five rows, without changing the length of the receipt.
    const measure=text=>c.measureText(text).width;
    c.font='650 33px '+face;
    const wrap=measure(en)>412;
    type(zh,238,cy+(wrap?17:36),wrap?74:89,415,1000);
    if(wrap){
      const words=en.split(' ');
      c.font='650 33px '+face;
      const pairs=words.slice(1).map((_,i)=>[words.slice(0,i+1).join(' '),words.slice(i+1).join(' ')]);
      const widest=pair=>Math.max(...pair.map(measure));
      const lines=pairs.sort((a,b)=>widest(a)-widest(b))[0];
      lines.forEach((text,i)=>type(text,241,cy+62+38*i,33,412,650,'left','#5d5971'));
    }else{
      type(en,241,cy+98,39,412,650,'left','#5d5971');
    }
    rule(1644+extra);
  }
  if(!scene)return canvas;
  // 2/3 of the 9 px QR module is 6 whole pixels, including its quiet zone.
  c.save();c.translate(200,roller-30);c.scale(2/3,2/3);c.translate(0,-canvas.height);
  type('bot learn',96,canvas.height-289,65,480,1000,'left',ink);
  drawCourseQR(c,ink,red,false,true);
  c.restore();
  return canvas;
}
function printDescription(facts){
  return [s.year+' Vibe Coding 年度总结',book.displayName||book.owner?.name,s.first,s.last,summary,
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
  if(portrait)await portrait.decode();
  if(!pending.isConnected)return;
  const artwork=drawPrint(facts,portrait);
  // Crop from the serrated edge to the lip of the roller in poster coordinates.
  // Stop below the last rule. The invitation and QR belong only on the shared PNG.
  receipt.width=920;receipt.height=artwork.height-2500+1644+55-422;
  prop.parentElement.style.setProperty('--paper-ratio',receipt.width/receipt.height);
  receipt.getContext('2d').drawImage(artwork,-140,-422);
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
  scroll.setAttribute('aria-label','年度打印单，上下滚动可收回或送出单据');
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
      const desk=new Image(),atlas=new Image(),plate=document.querySelectorAll('#intro .rig > .plate')[2];
      atlas.src='__ART_peek__';
      desk.src=getComputedStyle(document.body).getPropertyValue('--desktop-art').match(/data:image\/webp;base64,[\w+/=]+/)[0];
      const portrait=titlePortrait();
      await Promise.all([desk.decode(),plate.decode(),atlas.decode(),portrait?.decode()]);
      if(!status.isConnected||!modal.open)return;
      const canvas=drawPrint(facts,portrait,{desk,plate,atlas});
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
    save.href=printURL;save.download='botlearn-'+s.year+'-年度打印单.png';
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
