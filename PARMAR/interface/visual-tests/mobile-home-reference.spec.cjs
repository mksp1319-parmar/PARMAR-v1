const fs = require('node:fs');
const path = require('node:path');
const { test, expect } = require('@playwright/test');

const screenshotDirectory = path.join(__dirname, 'artifacts', 'mobile-home-reference');

async function openMobileHome(page, width, height) {
  await page.setViewportSize({ width, height });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.route('**/static/vendor/voki-3d.js', (route) => route.fulfill({
    contentType: 'text/javascript', body: '',
  }));
  await page.addInitScript(() => { delete window.IntersectionObserver; });
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  const home = page.locator('#section-home');
  await expect(home).toBeVisible();
  await expect(home.locator('.parmar-command-hall')).toBeVisible();
  await expect(home.locator('.hero-header')).toBeVisible();
  await expect(home.locator('#command-hall-canvas')).toBeVisible();
  await expect(home.locator('#home-chat-composer')).toBeVisible();
  return home;
}

async function measure(home) {
  return home.evaluate((section) => {
    const root=section.querySelector('.parmar-command-hall');
    const rect=(selector)=>{
      const element=root.matches(selector) ? root : root.querySelector(selector);
      if (!element) throw new Error('Missing mobile Home layout element: '+selector);
      const box=element.getBoundingClientRect();
      const style=getComputedStyle(element);
      return {left:box.left,right:box.right,top:box.top,bottom:box.bottom,width:box.width,height:box.height,display:style.display,position:style.position};
    };
    const controls=['#home-command-plus','#home-chat-input','#home-command-voice','.send-btn'].map(rect);
    return {
      viewport:{width:document.documentElement.clientWidth,height:document.documentElement.clientHeight},
      document:{width:document.documentElement.scrollWidth,height:document.documentElement.scrollHeight},
      root:rect('.parmar-command-hall'),hero:rect('.hero-header'),canvas:rect('#command-hall-canvas'),
      composer:rect('.composer-wrap'),dock:rect('.bottom-dock'),left:rect('.left-hud'),right:rect('.right-hud'),
      controls,
      topbar:(()=>{const box=document.querySelector('.topbar').getBoundingClientRect();return {left:box.left,right:box.right,height:box.height,position:getComputedStyle(document.querySelector('.topbar')).position};})()
    };
  });
}

for (const viewport of [
  {name:'360x800',width:360,height:800},
  {name:'390x844',width:390,height:844},
  {name:'420x844',width:420,height:844},
]) {
  test('Mobile Command Hall layout fits '+viewport.name, async ({page},testInfo)=>{
    fs.mkdirSync(screenshotDirectory,{recursive:true});
    const home=await openMobileHome(page,viewport.width,viewport.height);
    const layout=await measure(home);
    expect(layout.document.width).toBeLessThanOrEqual(layout.viewport.width);
    expect(layout.root.width).toBeGreaterThan(260);
    expect(layout.canvas.width).toBeGreaterThan(0);
    expect(layout.composer.left).toBeGreaterThanOrEqual(0);
    expect(layout.composer.right).toBeLessThanOrEqual(viewport.width);
    expect(layout.left.display).toBe('none');
    expect(layout.right.display).toBe('none');
    expect(layout.dock.display).toBe('none');
    expect(layout.controls[0].width).toBeGreaterThanOrEqual(30);
    expect(layout.controls[2].width).toBeGreaterThanOrEqual(30);
    expect(layout.controls[3].width).toBeGreaterThanOrEqual(30);
    await page.screenshot({path:path.join(screenshotDirectory,viewport.name+'.png'),animations:'disabled'});
    await testInfo.attach(viewport.name+'-command-hall-layout',{body:Buffer.from(JSON.stringify(layout,null,2)),contentType:'application/json'});
  });
}

test('Mobile composer remains reachable at reduced keyboard viewport',async({page})=>{
  const home=await openMobileHome(page,390,844);
  const input=home.locator('#home-chat-input');
  await input.focus();
  await input.fill('Keyboard reachability check');
  await page.setViewportSize({width:390,height:560});
  const layout=await measure(home);
  expect(await input.evaluate(el=>document.activeElement===el)).toBe(true);
  expect(layout.composer.position).toBe('fixed');
  expect(layout.composer.bottom).toBeLessThanOrEqual(560);
  expect(layout.composer.bottom).toBeLessThanOrEqual(layout.root.bottom+1);
  expect(layout.composer.top).toBeGreaterThanOrEqual(layout.root.top-1);
  expect(layout.document.width).toBeLessThanOrEqual(390);
});
