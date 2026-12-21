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
    const illustration = atlas ? (!i || $('prop').firstElementChild) : $('art').querySelector('svg');
    if (pos !== i || !illustration ||
        $('title').textContent !== list[i].title || $('body').textContent !== list[i].body)
      return [i, '页面内容'];
    const tooWide = node => node.scrollWidth > node.clientWidth + 1;
    if (tooWide(document.documentElement) || ['title','body','pull'].some(id => tooWide($(id))))
      return [i, '正文横向溢出'];
    if (atlas && i) {
      const t = list[i];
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
    step = '逐页排版、依据与小测';
    const problem = await page.evaluate(inspectSlides);
    if (problem) {
      step = '第 ' + (problem[0] + 1) + ' 页的' + problem[1];
      throw new Error();
    }
    const compact = await page.evaluate(() => typeof readerMode !== 'undefined' && readerMode);
    if (compact) {
      step = '单一声音开关和正文翻页';
      const press = mobile ? selector => page.tap(selector) : click;
      await check(() => muted && !auto && !document.querySelector('footer,#play,#wave,#next,#track,#auto,#menu,#poster,#stats,#rail button')
        && document.querySelectorAll('#mute').length === 1 && $('mute').title === '取消静音');
      await press('#read');
      await check(() => pos === 1 && muted && !running);
      await press('#prev');
      await check(() => pos === 0);
      await press('#read');
      step = '取消静音后保持当前页';
      await press('#mute');
      await page.waitForFunction(() => running && !muted && time > 0);
      if (await page.evaluate(() => !!book.music && !hasSignal())) {
        await page.evaluate(() => change(() => { time = duration * 0.4; }));
      }
      await page.waitForFunction(() => hasSignal());
      await check(() => pos === 1 && $('mute').title === '静音');
      await press('#mute');
      await page.waitForFunction(() => muted && !running && !hasSignal());
      step = '固定位置连续翻页和正文进度';
      const count = await page.evaluate(() => last - 2);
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
      step = '定制年报与重新选择';
      await press('#read');
      await check(() => pos === last-1 && !book.chapters.some(t=>t.persona) &&
        document.querySelectorAll('.choice').length === book.chapters.length &&
        !entries.some(t=>t.scene==='work' && picked.has(t)));
      await page.evaluate(()=>{
        for(const box of document.querySelectorAll('.choice input:checked'))box.click();
      });
      await check(() => $('read').disabled && !picked.size);
      const safe = await page.evaluate(()=>Math.max(0,entries.findIndex(t=>t.scene!=='work')));
      await page.locator('.choice input').nth(safe).check();
      await press('#read');
      await page.locator('#prop img').waitFor();
      await check(() => pos===last && picked.size===1 && $('read').textContent==='保存长图');
      await press('#customize .restore');
      await check(() => pos===last-1 && document.querySelectorAll('.choice input:checked').length===1);
      await page.evaluate(()=>{if(recommended.length)$('customize').querySelector('.restore').click()});
      await press('#read');
      await page.locator('#prop img').waitFor();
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
      if (!compact) await click('#poster');
      const [file] = await Promise.all([page.waitForEvent('download'), click(compact ? '#read' : '#sheet a[download]')]);
      if (compact) assert(file.suggestedFilename().endsWith('年度长图.png'));
      const png = fs.readFileSync(await file.path());
      assert(png.length > 100 && png.subarray(0,8).toString('hex') === '89504e470d0a1a0a');
      await file.delete();
      step = '海报右下角的年鉴二维码';
      await check(async () => {
        const img = document.querySelector(typeof readerMode !== 'undefined' && readerMode ? '#prop img' : '#sheet img');
        await img.decode();
        const canvas = document.createElement('canvas');
        canvas.width = img.naturalWidth;
        canvas.height = img.naturalHeight;
        const ctx = canvas.getContext('2d');
        // Compare the complete QR including the four-module white margin.
        const large = typeof readerMode !== 'undefined' && readerMode;
        ctx.drawImage(img, 0, 0);
        const ref = document.createElement('canvas');
        ref.width=large?1200:canvas.width;ref.height=large?490:canvas.height;
        drawCourseQR(ref.getContext('2d'), ink, red, false, large);
        const scale=canvas.width/ref.width;
        const unit=large?9:8, x=ref.width-(large?102:107)-37*unit, y=ref.height-81-37*unit;
        if (scale===1) {
          const size=37*unit;
          const expected=ref.getContext('2d').getImageData(x,y,size,size).data;
          const exported=ctx.getImageData(x,canvas.height-ref.height+y,size,size).data;
          return expected[3]===255 && expected.some(v=>v<64) && exported.every((v,i)=>v===expected[i]);
        }
        // Resampling changes edge pixels on scaled-down long images.
        for(let i=0;i<37;i++)for(let j=0;j<37;j++){
          const u=x+(i+.5)*unit,v=y+(j+.5)*unit;
          const dark=ref.getContext('2d').getImageData(u,v,1,1).data[0]<128;
          const px=ctx.getImageData(u*scale,canvas.height-(ref.height-v)*scale,1,1).data;
          if(px[3]!==255 || (px[0]<128)!==dark)return false;
        }
        return true;
      });
      if (!compact) await click('#close');
      step = '从头重播';
      await click(compact ? '#go' : '#next');
      await check(() => pos === 0 && (typeof readerMode !== 'undefined' && readerMode ? !auto : running && auto));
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
