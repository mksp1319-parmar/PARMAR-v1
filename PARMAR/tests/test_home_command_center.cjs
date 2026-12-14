const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const staticDir = path.join(__dirname, '..', 'interface', 'static');
const html = fs.readFileSync(path.join(staticDir, 'index.html'), 'utf8');
const appSource = fs.readFileSync(path.join(staticDir, 'app.js'), 'utf8');
const homeCss = fs.readFileSync(path.join(staticDir, 'home-command-hall.css'), 'utf8');
const sceneSource = fs.readFileSync(path.join(staticDir, 'home-command-hall.js'), 'utf8');
const buildSource = fs.readFileSync(path.join(__dirname, '..', 'interface', 'build-vendor.cjs'), 'utf8');

function homeSection() {
  const start=html.indexOf('<section class="section-view active" data-section="home"');
  assert.notEqual(start,-1,'Home section must exist in the PARMAR workspace.');
  const tags=/<\/?section\b[^>]*>/g;
  tags.lastIndex=start;
  let depth=0, match;
  while((match=tags.exec(html))){
    if(match[0].startsWith('</section')) depth--;
    else depth++;
    if(depth===0) return html.slice(start,tags.lastIndex);
  }
  assert.fail('Home section must close.');
}

test('Latest Command Hall is the actual PARMAR Home surface, not a separate prototype',()=>{
  const home=homeSection();
  assert.match(home,/class="parmar-command-hall"/);
  assert.match(home,/id="command-hall-canvas"/);
  assert.match(home,/id="home-core-state"/);
  assert.match(home,/class="hero-header"/);
  assert.match(home,/class="left-hud desktop-only"/);
  assert.match(home,/class="right-hud desktop-only"/);
  assert.match(home,/class="bottom-dock desktop-only"/);
  assert.doesNotMatch(home,/home-5000|home-presence|home-exploration|home-mission|home-knot-object/);
  assert.doesNotMatch(html,/home-experience\.css/);
  assert.match(html,/home-command-hall\.css/);
  assert.match(html,/vendor\/home-command-hall\.js/);
  assert.doesNotMatch(html,/importmap|unpkg\.com\/three/);
});

test('Home composer preserves the existing PARMAR chat submission and search wiring',()=>{
  const home=homeSection();
  for(const id of ['home-chat-composer','home-chat-input','home-command-plus','home-command-menu','home-command-search-panel','home-command-search-input','home-command-search-results','home-command-search-status','home-command-voice','home-command-status']) {
    assert.equal((home.match(new RegExp('id="'+id+'"','g'))||[]).length,1,'Expected exactly one '+id);
  }
  assert.match(appSource,/function sendHomeChatMessage\(event\)/);
  assert.match(appSource,/dom\.chatInput\.value = message/);
  assert.match(appSource,/submitChatMessage\(\)/);
  assert.match(appSource,/truncateChatPrompt\(candidate\)/);
  assert.match(appSource,/dom\.homeChatComposer\?\.addEventListener\('submit', sendHomeChatMessage\)/);
});

test('New Home controls route into existing sections without introducing a second navigation system',()=>{
  const home=homeSection();
  for(const section of ['voki','aether','memory','approvals','system','audit','customize']) {
    assert.match(home,new RegExp('data-command-route="'+section+'"'));
  }
  assert.match(home,/data-command-new-chat/);
  assert.match(home,/data-home-search/);
  assert.match(sceneSource,/\.nav-item\[data-section=/);
  assert.match(sceneSource,/sidebar-new-chat-button/);
  assert.doesNotMatch(sceneSource,/triggerHudToast|cycleVokkiPersona|data-nav=/);
  assert.match(html,/data-primary-navigation="home"/);
  assert.match(html,/data-primary-navigation="chats"/);
  assert.match(html,/data-primary-navigation="voki"/);
  assert.match(html,/data-primary-navigation="aether"/);
  assert.match(html,/data-primary-navigation="marketplace"/);
  assert.match(html,/data-primary-navigation="logout"/);
});

test('Command Hall styling is scoped and includes mobile/tablet fallbacks',()=>{
  assert.match(homeCss,/#section-home \.parmar-command-hall/);
  assert.match(homeCss,/@media\(max-width:960px\)/);
  assert.match(homeCss,/webgl-unavailable/);
  assert.match(homeCss,/webgl-ready/);
  assert.match(homeCss,/\.command-hall-fallback/);
  assert.match(sceneSource,/new THREE\.WebGLRenderer/);
  assert.match(sceneSource,/ResizeObserver/);
  assert.match(sceneSource,/sceneStatus = 'ready'/);
  assert.match(buildSource,/home-command-hall\.js/);
  assert.match(buildSource,/format: 'iife'/);
});
