"""Check public Atlas fixtures in an isolated Chrome via CDP, never a personal report."""
import json
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import render


def sample(name):
    return json.loads((ROOT / "examples" / (name + ".json")).read_text(encoding="utf-8"))


def fixture(name):
    raw = sample("show")
    raw["epithet"].update(zh=name, en="The Edge Inspector")
    page = next(c for c in raw["chapters"] if c["art"] == "epithet")
    page.update(title="你总要再看一眼画面外面", body="年初，你让 AI 把一句话变成规则。到了年底，轮到你指给它看，规则究竟该算到图上的哪一根线。",
                quote="其他的指标计算呢")
    stat = sample("persona-story")["chapters"][1]
    stat["evidence"] = page["evidence"]
    stat["items"][0]["value"] = "9,999,999"
    raw["chapters"] = [page, dict(page, headline=name), dict(page, title="今年的我\n"+name, headline=name),
                       stat, dict(stat, headline="AI 与我的年度计划", body="反复修改后再交付。" * 9),
                       dict(stat, headline="改完再发", section="我给作品定下的标准",
                            title="工具能做完，交不交仍由我决定",
                            body="先看成片的节奏，再核对字幕，最后请同伴看一遍。" * 7,
                            quote="把难懂的地方再讲一遍，先让第一次看到的人也能看懂。" * 3)]
    stats = render.validate_stats(sample("show-stats"))
    story = render.validate_story(raw, stats["year"])
    return render.assemble(render.select_template(story, "atlas"), stats, story)


CHECK = """() => {
  const errors = [];
  for (const id of ['copy','metric','title','body','pull']) {
    const el = document.getElementById(id);
    if (el.scrollWidth > el.clientWidth + 1) errors.push(id+' overflow');
  }
  const copy = document.querySelector('#copy');
  if (copy.scrollHeight > copy.clientHeight || getComputedStyle(copy).overflowY !== 'clip')
    errors.push('copy scroll');
  for (const id of ['body','pull']) {
    const el = document.getElementById(id);
    if (getComputedStyle(el).fontWeight !== '400') errors.push(id+' weight');
    if (!el.hidden && el.getBoundingClientRect().bottom > copy.getBoundingClientRect().bottom + 1)
      errors.push(id+' clipped');
  }
  if (document.body.dataset.kind === 'epithet') {
    const metric = document.querySelector('#metric'), title = document.querySelector('#title');
    const name = book.epithet.zh;
    if ((metric.innerText + title.innerText).split(name).length !== 2) errors.push('name count');
    const el = metric.hidden ? title.querySelector('.name') : metric;
    const css = getComputedStyle(el);
    if (css.color !== 'rgb(255, 222, 118)' || parseFloat(css.webkitTextStrokeWidth) ||
        css.filter !== 'none' || !css.textShadow.includes('rgb(12, 22, 71)')) errors.push('name style');
    if (!metric.hidden && metric.getBoundingClientRect().bottom > title.getBoundingClientRect().top)
      errors.push('heading overlap');
    if (!document.querySelector('.slate')?.textContent.includes(name)) errors.push('slate');
  }
  return errors;
}"""


def check(browser, out):
    out.mkdir(parents=True, exist_ok=True)
    ctx = browser.new_context(offline=True, reduced_motion="reduce")
    errors = []
    try:
        tab = ctx.new_page()
        tab.on("pageerror", lambda error: errors.append(str(error)))
        with tempfile.TemporaryDirectory() as work:
            for name in ("舵手", "边界巡查员", "深夜灵感捕手"):
                path = Path(work) / "sample.html"
                path.write_text(fixture(name), encoding="utf-8")
                tab.goto(path.as_uri())
                for width, height in [(1536, 700), (1366, 768), (390, 844), (320, 568)]:
                    tab.set_viewport_size(dict(width=width, height=height))
                    for index in range(1, 7 if len(name) == 5 else 4):
                        tab.evaluate("i => draw(i)", index)
                        tab.evaluate("() => document.fonts.ready.then(() => true)")
                        key = f"{len(name)}-{width}-{index}"
                        for reason in tab.evaluate(CHECK):
                            errors.append(f"{key}: {reason}")
                        tab.screenshot(path=out / (key+".png"), animations="disabled")
                        if index <= 2:
                            crop = tab.locator("#metric").screenshot(animations="disabled")
                            if index == 1:
                                baseline = crop
                            elif crop != baseline:
                                errors.append(f"{key}: legacy headline differs")
    finally:
        ctx.close()
    if errors:
        raise ValueError("\n".join(errors))


if __name__ == "__main__":
    with sync_playwright() as p:
        check(p.chromium.connect_over_cdp(sys.argv[1]), Path(sys.argv[2]))
