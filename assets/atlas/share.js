// The poster uses the same bundled artwork as the final scene, never the private work screenshot.
async function drawAtlasCard(ctx, persona, name){
  const img = persona ? new Image() : mascot();
  if(persona) img.src = plates.finale;
  await img.decode();
  const write = (text,x,y,font,color,width,align='center')=>{
    ctx.textAlign=align;
    ctx.fillStyle=color;
    ctx.font=font+' "Avenir Next","PingFang SC","Microsoft YaHei",sans-serif';
    ctx.fillText(text,x,y,width);
  };
  ctx.fillStyle=pap;
  ctx.fillRect(0,0,1200,1680);
  if(persona){
    ctx.drawImage(img,0,0,1200,1200);
    write(persona.code,600,974,'1000 172px','#421668',830);
    write(persona.name,600,1072,'900 70px','#421668',815);
  }else{
    const sky=ctx.createLinearGradient(0,0,0,1200);
    sky.addColorStop(0,'#68bdff');sky.addColorStop(1,'#f5f6ff');
    ctx.fillStyle=sky;ctx.fillRect(0,0,1200,1200);
    ctx.drawImage(img,100,104,1000,1000);
    const lines=breakLines(book.title,13,2);
    lines.forEach((line,i)=>write(line,600,1013+i*88,'950 78px',ink,1050));
  }
  const shade=ctx.createLinearGradient(0,0,0,218);
  shade.addColorStop(0,'#111043c9');shade.addColorStop(1,'#11104300');
  ctx.fillStyle=shade;ctx.fillRect(0,0,1200,218);
  write('bot learn',64,88,'1000 54px','white',255,'left');
  write(s.year+' AI 年度报告'+(book.demo?' · 虚构示例':''),1136,86,'800 40px','white',700,'right');
  if(persona){
    const caption=(name?name+' 的':'我的')+' Vibe Coding 人格';
    write(caption,600,830,'800 38px','#692e83',780);
  }
  const figs=book.figures||[[s.messages,'条消息'],[s.sessions,'场对话'],[s.activeDays,'个活跃日']]
    .map(([value,label])=>({value:fmt(value),label}));
  const w=666/figs.length;
  figs.forEach(({value,label},i)=>{
    const x=74+(i+.5)*w;
    write(value,x,1306,'950 67px',ink,w-22);
    write(label,x,1358,'700 32px',ink,w-20);
    if(i){ctx.fillStyle='#dad1c8';ctx.fillRect(x-w/2,1253,3,100)}
  });
  ctx.fillStyle='#ded3c8';ctx.fillRect(94,1401,627,3);
}

async function atlasPoster(){
  sheet('分享年度海报');
  const persona=book.chapters.find(c=>c.persona)?.persona;
  const name=book.displayName||book.owner?.name||'';
  const choices=persona&&book.epithet?['人格海报','称号海报']:[book.epithet?'称号海报':persona?'人格海报':'年度海报'];
  const panel=add('div','','share-panel');
  const tabs=element('div','share-tabs'),preview=element('img','share-print');
  const actions=element('div','share-actions'),save=element('a','btn','保存图片'),send=element('button','btn','分享图片');
  const hint=element('p','sub');
  hint.setAttribute('role','status');
  actions.append(save,send);
  if(choices.length>1)panel.append(tabs);
  panel.append(preview,actions,hint);
  let version=0;
  async function render(label){
    const current=++version;
    for(const tab of tabs.children)tab.setAttribute('aria-pressed',String(tab.textContent===label));
    actions.hidden=preview.hidden=send.hidden=true;
    hint.textContent='正在生成海报…';
    const active=()=>current===version&&modal.open&&panel.isConnected;
    try{
      const canvas=document.createElement('canvas');
      canvas.width=1200;canvas.height=1680;
      const ctx=canvas.getContext('2d');
      const night=label==='称号海报';
      if(night){
        ctx.fillStyle=pap;ctx.fillRect(0,0,1200,1680);
        nightPoster(ctx,await portrait(),{...book.owner,name});
      }else await drawAtlasCard(ctx,persona,name);
      if(!active())return;
      drawCourseQR(ctx,ink,red,false,true);
      const png=canvas.toDataURL('image/png');
      preview.alt=s.year+' '+label+' · '+(night?book.epithet.zh:persona?.name||book.title)+'，含 BotLearn 课程二维码';
      preview.src=png;
      await preview.decode();
      if(!active())return;
      save.href=png;
      save.download='botlearn-'+s.year+'-'+label+'.png';
      actions.hidden=preview.hidden=false;
      hint.textContent=matchMedia('(pointer:coarse)').matches?'也可以长按海报保存到相册。':'分享前请确认海报上的个人信息。';
      // Prepare a single PNG before the click so the system share dialog keeps user activation.
      if(navigator.share&&navigator.canShare&&window.File){
        canvas.toBlob(blob=>{
          if(!blob||!active())return;
          const data={files:[new File([blob],save.download,{type:'image/png'})]};
          if(!navigator.canShare(data))return;
          send.hidden=false;
          send.onclick=async()=>{
            try{await navigator.share(data)}
            catch(err){if(active()&&err.name!=='AbortError')hint.textContent='分享未完成，可以先保存图片。'}
          };
        },'image/png');
      }
    }catch{
      if(active())hint.textContent='海报生成失败，请重新打开试试。';
    }
  }
  for(const label of choices){
    const tab=element('button','',label);
    tab.onclick=()=>render(label);
    tabs.append(tab);
  }
  await render(choices[0]);
}
