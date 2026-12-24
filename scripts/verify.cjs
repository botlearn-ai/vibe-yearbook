#!/usr/bin/env node
// Optional smoke test for a trusted, locally generated yearbook. No persistent profile.
'use strict';
const fs = require('node:fs');
const assert = require('node:assert/strict');

function fail(message) {
  console.error(message);
  process.exitCode = 1;
}

// Sample the signal feeding the output. An advancing clock alone cannot prove audio.
function meter() {
  const connect = AudioNode.prototype.connect;
  const samples = new Float32Array(2048);
  let probe;
  AudioNode.prototype.connect = function (destination, ...args) {
    const result = connect.call(this, destination, ...args);
    if (destination === this.context.destination) {
      probe = this.context.createAnalyser();
      connect.call(this, probe);
    }
    return result;
  };
  window.hasSignal = () => {
    if (!probe) return false;
    probe.getFloatTimeDomainData(samples);
    return samples.some(x => Math.abs(x) > 0.00001);
  };
}

// Walk the actual controls inside the page to avoid one browser round trip per button.
function inspectSlides() {
  const atlas = typeof readerMode !== 'undefined' && readerMode;
  for (let i = 0; i < list.length; i++) {
    if (atlas && i === last) continue; // Exercise the async preview with the download test.
    if (atlas) go(i);
    else $('rail').children[i].click();
    if (atlas && (!$('course').hidden || $('course').hasAttribute('href'))) return [i,'课程入口只应显示在末页'];
    const illustration = atlas ? (!i || $('prop').firstElementChild) : $('art').querySelector('svg');
    const note = atlas && list[i].tokenChart ? list[i].tokenNote : '';
    if (note && ($('body').querySelector('.token-note')?.textContent !== note || !$('pull').hidden))
      return [i, 'Token 估算说明'];
    if (pos !== i || !illustration ||
        $('title').textContent !== list[i].title || $('body').textContent !== list[i].body + (note || ''))
      return [i, '页面内容'];
    const tooWide = node => node.scrollWidth > node.clientWidth + 1;
    if (tooWide(document.documentElement) || ['title','body','pull'].some(id => tooWide($(id))))
      return [i, '正文横向溢出'];
    if (atlas && i) {
      const t = list[i];
      const copy = $('copy');
      if (copy.scrollHeight > copy.clientHeight + 1 || tooWide(copy))
        return [i, '正文未适配可用空间'];
      if (t.headline && ($('metric').hidden || $('metric').textContent !== t.headline || tooWide($('metric'))))
        return [i, '章节大字'];
      if (t.headline && t.quote === t.headline && (!$('pull').hidden || document.querySelector('.speech')))
        return [i, '原话重复展示'];
      if (t.scene === 'epithet' && t.headline) {
        const style = getComputedStyle($('metric'));
        if (parseFloat(style.webkitTextStrokeWidth) || style.filter !== 'none' ||
            style.color !== 'rgb(255, 222, 118)') return [i, '称号大字颜色或重影'];
      }
      if (t.scene === 'epithet' && !document.querySelector('.slate')?.textContent.includes(book.epithet.zh))
        return [i, '场记板称号'];
      const rows = {growth:['.pair', t.growth], promises:['.plan', t.promises], agents:['.share-line', t.items]}[t.scene];
      if (rows && $('prop').querySelectorAll(rows[0]).length !== rows[1].length)
        return [i, '章节条目数量'];
      if (t.scene === 'assistant' && s.monthly[t.section] && $('prop').querySelectorAll('.activity-chart i').length !== 12)
        return [i, '助手月度图'];
    }
    if (i === 0 || i === last) continue;
    const q = list[i].quiz;
    if (atlas && !q && !list[i].persona && !(list[i].items?.length > 1)) {
      if (!$('go').hidden || $('go').textContent || document.querySelector('.enlarge'))
        return [i, '正文多余操作'];
      continue;
    }
    $('go').click();
    if (q) {
      const options = $('sheet').querySelectorAll('.pick');
      if (options.length !== q.options.length) return [i, '小测选项'];
      options[q.answer].click();
      if (!$('sheet').textContent.includes(q.explain)) return [i, '小测结果'];
      if (atlas) {
        const actions = $('sheet').querySelectorAll('button');
        if (actions.length !== 1 || actions[0].textContent !== '继续读') return [i, '小测操作'];
        actions[0].click();
        if (modal.open || pos !== i + 1) return [i, '小测翻页'];
        continue;
      }
      $('sheet').querySelector('button').click();
    }
    if (!modal.open || $('sheet').querySelectorAll('time').length !== (atlas ? 0 : list[i].evidence.length) ||
        tooWide($('sheet'))) return [i, '展开记录'];
    $('close').click();
  }
  if (atlas) go(0);
  else $('rail').firstElementChild.click();
  return null;
}

async function verify(browser, html, mobile) {
  const viewport = mobile ? {width:390,height:844} : {width:1366,height:800};
  let step = '加载网页';
  try {
    const page = await browser.newPage({viewport, offline:true, serviceWorkers:'block',
      isMobile:mobile, hasTouch:mobile, reducedMotion:mobile?'reduce':'no-preference'});
    page.setDefaultTimeout(4500);
    let error = false;
    page.on('pageerror', () => { error = true; });
    page.on('console', message => { if (message.type() === 'error') error = true; });
    await page.route('**/*', route => { error = true; return route.abort(); });
    await page.evaluate(meter);
    await page.setContent(html);
    const check = async test => assert(await page.evaluate(test));
    const click = selector => page.locator(selector).click();
    step = '封面与控件初始化';
    await check(() => !running && !audio && pos === 0 && (typeof readerMode !== 'undefined' && readerMode ? last : list.length) === $('rail').children.length);
    await check(() => typeof readerMode === 'undefined' || !readerMode || $('jumpResult').hidden);
    const inspect = async () => {
      step = '逐页排版、依据与小测';
      const problem = await page.evaluate(inspectSlides);
      if (problem) {
        step = '第 ' + (problem[0] + 1) + ' 页的' + problem[1];
        throw new Error();
      }
    };
    const compact = await page.evaluate(() => typeof readerMode !== 'undefined' && readerMode);
    if (!compact) await inspect();
    if (compact) {
      step = '封面小票和页眉共用内嵌的 BotLearn 标志';
      await check(() => {
        const src=$('brandIcon').href;
        return src.startsWith('data:image/png;base64,') &&
          ['.ticket-header','.brand'].every(selector=>{
            const img=document.querySelector(selector+' .brand-mark');
            return img.src===src && img.naturalWidth>0;
          });
      });
      step = '封面预告与消息总数';
      await check(() => document.querySelector('.tally strong').textContent === fmt(s.messages) &&
        (!book.tagline || Array.from(book.tagline).length > 18 || book.tagline.includes('\n') ||
          $('greeting').textContent === book.tagline));
      step = '单一声音开关和正文翻页';
      const press = mobile ? selector => page.tap(selector) : click;
      await check(() => !muted && !auto && !audio && !document.querySelector('footer,#play,#wave,#next,#track,#auto,#menu,#poster,#stats,#rail button')
        && document.querySelectorAll('#mute').length === 1 && $('mute').title === '静音');
      step = '翻开年报默认播放配乐';
      await press('#read');
      await check(() => pos === 1 && !muted && $('jumpResult').hidden);
      await page.waitForFunction(() => running && !muted && time > 0);
      if (await page.evaluate(() => !!book.music && !hasSignal())) {
        await page.evaluate(() => change(() => { time = duration * 0.4; }));
      }
      await page.waitForFunction(() => hasSignal());
      await check(() => pos === 1 && $('mute').title === '静音');
      await press('#mute');
      await page.waitForFunction(() => muted && !running && !hasSignal());
      if (await page.evaluate(() => !!firstWork)) {
        step = '首章作品截图和原图预览';
        await check(async () => {
          const img = $('prop').querySelector('.frame img');
          if (list[1].scene !== 'work' || !img || img.src !== firstWork) return false;
          await img.decode();
          return img.naturalWidth > 0;
        });
        await press('#prop .frame');
        await check(() => modal.open && $('sheet').querySelector('img.full')?.src === firstWork);
        await press('#close');
        await check(() => !modal.open && pos === 1);
      }
      await press('#prev');
      // Quiz continuation turns a page, so exercise it after the first sound check.
      await inspect();
      step = '回到封面再翻开仍保留静音';
      await check(() => pos === 0 && muted && $('mute').title === '取消静音');
      await press('#read');
      await check(() => pos === 1 && muted && !running);
      step = '取消静音后保持当前页';
      await press('#mute');
      await page.waitForFunction(() => running && !muted && hasSignal());
      await check(() => pos === 1 && $('mute').title === '静音');
      await press('#mute');
      await page.waitForFunction(() => muted && !running && !hasSignal());
      step = '固定位置连续翻页和正文进度';
      const count = await page.evaluate(() => last - 1);
      const button = await page.locator('#read').boundingBox();
      const x = button.x + button.width / 2, y = button.y + button.height / 2;
      for (let i = 1; i <= count; i++) {
        const current = await page.evaluate(() => {
          const progress = $('rail'), r = $('read').getBoundingClientRect();
          return [pos, Number(progress.getAttribute('aria-valuenow')), progress.querySelectorAll('.filled').length,
            progress.getBoundingClientRect().bottom <= $('title').getBoundingClientRect().top, r.left, r.top];
        });
        assert.deepEqual(current.slice(0,4), [i,i,i,true]);
        assert(Math.abs(current[4]-button.x) < 1 && Math.abs(current[5]-button.y) < 1);
        if (i === count) break;
        if (mobile) await page.touchscreen.tap(x,y);
        else await page.mouse.click(x,y);
      }
      step = '年度结果、打印动画与分享弹窗';
      await press('#read');
      await page.locator('.receipt').waitFor();
      await check(() => pos === last && last===book.chapters.length+1 && !modal.open && !printURL &&
        !book.chapters.some(t=>t.persona) && !document.querySelector('#customize,.choice,input[type=checkbox],.poster-paper') &&
        (!!props.portrait===!!book.epithet) && printFacts().length>=3 && printFacts().length<=5 &&
        document.querySelector('.receipt').getAttribute('aria-label')===printDescription(printFacts()) &&
        $('read').textContent===(matchMedia('(max-aspect-ratio:6/5)').matches?'保存海报':'保存分享海报'));
      await page.waitForFunction(()=>getComputedStyle(document.querySelector('.buttons')).opacity==='1' &&
        getComputedStyle(document.querySelector('.buttons')).visibility==='visible' &&
        document.querySelector('.receipt').getBoundingClientRect().top < document.querySelector('.feed').getBoundingClientRect().bottom-50);
      step = '自动完整出纸、桌面分栏、手机居中与可选退纸';
      const initial = await page.locator('.receipt').boundingBox();
      const title = await page.locator('#title').boundingBox();
      const cta = await page.locator('#read').boundingBox();
      await check(() => {
        const link=$('course');
        return !link.hidden && link.href==='https://course.botlearn.com.cn/?utm_source=yearbook_final' && link.target==='_blank' &&
          link.relList.contains('noopener') && link.relList.contains('noreferrer');
      });
      const course = await page.locator('#course').boundingBox();
      const replay = await page.locator('#go').boundingBox();
      assert(course.x>=cta.x+cta.width && course.x+course.width<=viewport.width);
      assert(Math.abs(course.y-cta.y)<1 && Math.abs(course.height-cta.height)<1);
      const mute = await page.locator('#mute').boundingBox();
      assert(replay.x+replay.width<mute.x && Math.abs(replay.y-mute.y)<1);
      assert(mobile ? replay.y+replay.height<title.y : course.x+course.width<initial.x);
      await check(() => ['read','course'].every(id => {
        const icon=$(id).firstElementChild;
        return icon.matches('svg[aria-hidden=true]') && icon.getBoundingClientRect().width>0;
      }));
      const lip = await page.locator('.feed').evaluate(node=>node.getBoundingClientRect().bottom);
      assert(initial.x>0 && initial.x+initial.width<viewport.width && initial.y>0);
      assert(Math.abs(initial.y+initial.height-lip)<1 && lip>viewport.height*.84 && lip<viewport.height);
      if(mobile) {
        assert(Math.abs(initial.x+initial.width/2-viewport.width/2)<1);
        assert(title.y+title.height<initial.y && cta.y>lip);
      } else {
        const summary=await page.locator('#body').boundingBox();
        assert(initial.x>viewport.width/2);
        assert([title,summary,cta].every(r=>r.x+r.width<initial.x));
        assert(title.y+title.height<summary.y && summary.y+summary.height<cta.y);
      }
      assert(!await page.locator('.feed-guide').isVisible());
      await page.keyboard.press('ArrowUp');
      await page.waitForFunction(y=>document.querySelector('.receipt').getBoundingClientRect().top>y+10,initial.y);
      if(mobile) {
        await page.keyboard.press('ArrowUp');
        await press('.feed-guide');
      } else {
        await page.mouse.move(viewport.width*.5,viewport.height*.45);
        await page.mouse.wheel(0,1600);
      }
      await page.waitForFunction(y=>Math.abs(document.querySelector('.receipt').getBoundingClientRect().top-y)<1,initial.y);
      assert.deepEqual(await page.locator('#read').boundingBox(),cta);
      step = '分享弹窗与单据内容';
      await press('#read');
      await page.locator('.poster-paper img').waitFor();
      await check(()=>modal.open && $('sheet').querySelector('img').src===printURL &&
        $('sheet').querySelector('img').alt===document.querySelector('.receipt').getAttribute('aria-label') &&
        (!book.epithet || [book.epithet.zh,book.epithet.en].every(text=>$('sheet').querySelector('img').alt.includes(text))) &&
        document.querySelector('.copy-png').textContent==='复制图片');
      await press('.poster-paper');
      await check(()=>document.querySelector('.poster-paper').getAttribute('aria-pressed')==='true');
      await press('#close');
      await press('#prev');
      await check(()=>pos===last-1 && $('course').hidden && !$('course').hasAttribute('href'));
      await press('#read');
      await check(()=>pos===last && !modal.open);
    } else if (mobile) {
      step = '静音翻阅、手动翻页和目录';
      await page.tap('#read');
      await check(() => !running && muted && !auto && pos === 1);
      await page.tap('#next');
      await check(() => pos === 2);
      await page.tap('#menu');
      await check(() => modal.open && $('sheet').querySelectorAll('.pick').length === list.length);
      await page.tap('#close');
    } else {
      step = '音频输出，请确认音轨可解码且有声';
      await click('#play');
      await page.waitForFunction(() => running && !muted && time > 0);
      // Some embedded tracks have an intentionally silent lead-in.
      if (await page.evaluate(() => !!book.music && !hasSignal())) {
        await page.evaluate(() => change(() => seek(duration * 0.4)));
      }
      await page.waitForFunction(() => hasSignal());
      if (await page.evaluate(() => !!book.music)) {
        await check(() => external && !!buffer);
        await click('#track');
        await page.waitForFunction(() => !external && !!score && hasSignal());
      }
      step = '弹层暂停与恢复';
      await click('#menu');
      await check(() => modal.open && !running);
      await click('#close');
      await page.waitForFunction(() => running && !modal.open);
      step = '静音、暂停和拖动';
      await click('#mute');
      await page.waitForFunction(() => muted && running && !hasSignal());
      await click('#play');
      await check(() => !running);
      const box = await page.locator('#wave').boundingBox();
      await page.mouse.move(box.x + 2, box.y + 4);
      await page.mouse.down();
      await page.mouse.move(box.x + box.width * 0.65, box.y + 4);
      await page.mouse.up();
      await check(() => !running && Math.abs(time / duration - 0.65) < 0.03);
      step = '配乐自动翻页';
      // Jump just before a real transition and wait only for that transition.
      await page.evaluate(() => seek(scenes[1].start - 0.2));
      await check(() => pos === 0 && auto);
      await click('#play');
      await page.waitForFunction(() => pos === 1 && running);
      await click('#play');
    }
    if (compact || !mobile) {
      step = '海报保存';
      if (!compact) await page.keyboard.press('End');
      await check(() => pos === last);
      await click(compact ? '#read' : '#poster');
      const [file] = await Promise.all([page.waitForEvent('download'), click('#sheet a[download]')]);
      if (compact) assert(file.suggestedFilename().endsWith('年度小票.png'));
      const png = fs.readFileSync(await file.path());
      assert(png.length > 100 && png.subarray(0,8).toString('hex') === '89504e470d0a1a0a');
      await file.delete();
      step = '海报右下角的年鉴二维码';
      await check(async () => {
        const img = document.querySelector('#sheet img');
        await img.decode();
        const canvas = document.createElement('canvas');
        canvas.width = img.naturalWidth;
        canvas.height = img.naturalHeight;
        const ctx = canvas.getContext('2d');
        // Compare the complete QR including the four-module white margin.
        const large = typeof readerMode !== 'undefined' && readerMode;
        ctx.drawImage(img, 0, 0);
        const ref = document.createElement('canvas');
        ref.width=canvas.width;ref.height=canvas.height;
        const reference=ref.getContext('2d');
        if(large){
          if(canvas.width!==1200 || canvas.height!==(book.epithet?2885:2555)+(printFacts().length-3)*55+(topAgent?220:0))return false;
          // The PNG and the live ticket have the same 1,000 px paper width.
          if(document.querySelector('.receipt').width!==1000)return false;
          if([104,1096].some(x=>ctx.getImageData(x,605,1,1).data[0]<240))return false;
          // Red shield to the left of the BotLearn wordmark above the invitation.
          const shield=ctx.getImageData(194,canvas.height-795,66,66).data;
          if(!shield.some((v,i)=>i%4===0&&v>200&&shield[i+1]<100&&shield[i+2]<100))return false;
          if(topAgent){
            if(!img.alt.includes(topAgent.name)||!img.alt.includes(topAgent.share))return false;
            if(toolSymbol(topAgent.name)){
              const logo=ctx.getImageData(216,1042,78,78).data;
              if(!logo.some((v,i)=>i%4!==3&&v<190))return false;
            }
          }
        }
        drawCourseQR(reference, ink, red, false, large ? {right:996,centerY:ref.height-691} : null);
        const size=37*(large?6:8), x=large?760:ref.width-107-size, y=large?ref.height-802:ref.height-81-size;
        const expected=reference.getImageData(x,y,size,size).data;
        const exported=ctx.getImageData(x,y,size,size).data;
        return expected[3]===255 && expected.some(v=>v<64) && exported.every((v,i)=>v===expected[i]);
      });
      await click('#close');
      step = '从头重播';
      await click(compact ? '#go' : '#next');
      await check(() => pos === 0 && (typeof readerMode !== 'undefined' && readerMode ? !auto && muted && !running : running && auto));
      if (compact) {
        step = '重看时从封面和正文直达完整单据';
        const jump = async () => {
          await check(() => !$('jumpResult').hidden && $('jumpResult').textContent.trim()==='查看结果');
          await click('#jumpResult');
          await page.locator('.receipt').waitFor();
          await check(() => {
            const paper=document.querySelector('.receipt'), lip=document.querySelector('.feed');
            return pos===last && $('jumpResult').hidden && !modal.open &&
              !paper.getAnimations().length && getComputedStyle($('read').parentElement).opacity==='1' &&
              Math.abs(paper.getBoundingClientRect().bottom-lip.getBoundingClientRect().bottom)<1;
          });
        };
        await jump();
        await click('#go');
        await click('#read');
        await jump();
        await click('#read');
        await page.locator('.poster-paper img').waitFor();
        await check(() => modal.open && $('sheet').querySelector('img').src===printURL);
        await click('#close');
        await click('#go');
      }
    }
    step = '脚本错误或尝试读取外部资源';
    assert(!error);
    return await page.evaluate(() => list.length);
  } catch {
    // Playwright exception strings can contain original story text and local paths.
    throw new Error(viewport.width + 'px 检查未通过，请核对' + step + '。');
  }
}

function browsers() {
  if (process.env.YEARBOOK_BROWSER_PATH) return [process.env.YEARBOOK_BROWSER_PATH];
  const local = process.env.LOCALAPPDATA || '';
  const known = {
    darwin: ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
      '/Applications/Chromium.app/Contents/MacOS/Chromium',
      '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge'],
    linux: ['/usr/bin/google-chrome', '/usr/bin/google-chrome-stable', '/usr/bin/chromium',
      '/usr/bin/chromium-browser', '/snap/bin/chromium', '/usr/bin/microsoft-edge'],
    win32: ['C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
      'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
      local + '\\Google\\Chrome\\Application\\chrome.exe',
      'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe'],
  }[process.platform] || [];
  return [undefined, ...known.filter(p => { try { return fs.statSync(p).isFile(); } catch { return false; } })];
}

async function main() {
  const file = process.argv[2];
  if (!file || !/\.html$/i.test(file)) return fail('用法 node scripts/verify.cjs OUTPUT/report.html');
  let html, chromium, browser;
  try {
    if (!fs.lstatSync(file).isFile()) throw new Error();
    html = fs.readFileSync(file, 'utf8');
  } catch { return fail('请提供可读的本地 HTML 文件。'); }
  if (!html.includes('function createYearbookScore(') || !html.includes('function replay('))
    return fail('此检查适用于 show、album 或 atlas 成品。其他模板请在浏览器中单独验收。');
  for (const name of ['playwright', 'playwright-core']) {
    try { ({chromium} = require(name)); break; } catch {}
  }
  if (!chromium) return fail('未找到 Playwright，已跳过自动验收。不必为此安装依赖，改用浏览器手动验收即可。');
  const started = Date.now();
  // Try the bundled Chromium first, then a browser already installed on this machine.
  for (const executablePath of browsers()) {
    try { browser = await chromium.launch({executablePath, timeout:7000}); break; } catch {}
  }
  if (!browser) return fail('无法启动 Chromium 或本机 Chrome，已跳过自动验收。可用 YEARBOOK_BROWSER_PATH 指定可执行文件，或改为手动验收。');
  let timer;
  try {
    const deadline = new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error('验收超时，请单独检查浏览器或页面脚本。')), 16000);
    });
    const tests = Promise.all([false, true].map(m => verify(browser, html, m)));
    const [count] = await Promise.race([tests, deadline]);
    console.log('离线检查通过，桌面和手机尺寸各 ' + count + ' 页，用时 ' + (Date.now()-started) + ' 毫秒。');
  } catch (e) { fail(e.message); }
  finally { clearTimeout(timer); await browser.close(); }
}

// Bound the process even if the browser itself stops responding during shutdown.
setTimeout(() => { fail('关闭浏览器超时。'); process.exit(1); }, 28000).unref();
main().catch(() => fail('验收中断，请检查本地浏览器环境。'));
