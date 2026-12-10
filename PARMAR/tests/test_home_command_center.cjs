const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const staticDir = path.join(__dirname, '..', 'interface', 'static');
const html = fs.readFileSync(path.join(staticDir, 'index.html'), 'utf8');
const appSource = fs.readFileSync(path.join(staticDir, 'app.js'), 'utf8');
const styles = fs.readFileSync(path.join(staticDir, 'styles.css'), 'utf8');
const premiumStyles = fs.readFileSync(path.join(staticDir, 'premium.css'), 'utf8');
const homeStyles = fs.readFileSync(path.join(staticDir, 'home-experience.css'), 'utf8');

function functionSource(name) {
  const match = appSource.match(new RegExp(`function ${name}\\([^\\n]*\\) \\{[\\s\\S]*?\\n\\}`));
  assert.ok(match, `Expected ${name} to exist in app.js`);
  return match[0];
}

function homeSection() {
  const section = html.match(
    /<section class="section-view active home-5000" data-section="home"[\s\S]*?(?=<section class="section-view" data-section="voki")/,
  );
  assert.ok(section, 'Expected the Home section to precede the dedicated VOKKI section.');
  return section[0];
}

test('Home uses a 5000 AD spatial architecture while Core and VOKKI remain separate', () => {
  const home = homeSection();
  assert.match(home, /class="section-view active home-5000"/);
  assert.match(home, /class="home-5000-masthead"/);
  assert.match(home, /class="home-spatial-world"/);
  assert.match(home, /SPATIAL INTELLIGENCE ENVIRONMENT/);
  assert.match(home, /Intelligence<\/span><br \/>\s*<span[^>]+>in<\/span>\s*<span[^>]+>motion\.<\/span>/);
  assert.match(home, /id="home-readiness-state"/);
  assert.match(home, /id="home-date"/);
  assert.match(home, /id="home-clock"/);
  assert.match(home, /id="home-continue-list"/);
  assert.match(home, /id="home-activity-title">Recent activity/);
  assert.match(home, /id="home-memory-highlights"/);
  assert.match(home, /class="home-command-constellation"/);
  assert.match(home, /class="home-chat-composer"/);
  assert.match(home, /A governed review is waiting/);
  for (const action of ['Ask Anything', 'Research Chat', 'AETHER', 'Memory', 'Talk to VOKKI', 'Scenario Room', 'Approvals', 'Settings']) {
    assert.match(home, new RegExp(`>${action}<`));
  }
  assert.equal((home.match(/data-action="research-chat"/g) || []).length, 1);
  assert.match(home, /data-section="voki"><i>03<\/i>/);
  assert.match(home, /data-section="marketplace"><i>09<\/i>/);
  assert.equal((home.match(/class="home-command-node home-command-action"/g) || []).length, 10);
  assert.doesNotMatch(home, /class="home-dashboard|class="home-quote-card|class="home-command-stage|class="home-command-spine|Weather<br \/>not connected/);
  assert.match(home, /id="home-recent-conversations"/);
  assert.match(home, /id="home-recent-research"/);
  assert.match(home, /id="home-recent-simulations"/);
  assert.match(home, /id="home-recent-decisions"/);
  assert.match(homeStyles, /@media \(max-width: 760px\)/);
  assert.match(homeStyles, /@media \(max-width: 1180px\) and \(min-width: 761px\)/);
  assert.match(homeStyles, /@media \(min-width: 1900px\)/);
  assert.match(homeStyles, /@media \(prefers-reduced-motion: reduce\)/);
  assert.match(html, /id="global-search-input"/);
  assert.match(appSource, /No saved memories yet\./);
  assert.match(home, /data-voki-home-avatar/);
  assert.match(home, /data-voki-3d-canvas aria-label="VOKKI real-time 3D character"/);
  assert.doesNotMatch(home, /<img[^>]+(?:Vokki|voki)/i);
  assert.doesNotMatch(home, /data-voki-interface|parmar-core/);
  assert.equal((home.match(/class="home-welcome-line"/g) || []).length, 2);
  assert.equal((home.match(/class="home-welcome-word"/g) || []).length, 6);
  assert.equal((home.match(/class="home-kinetic-word"/g) || []).length, 3);
  assert.match(home, /parmar-emblem-transparent\.png/);

  assert.doesNotMatch(html, /data-section="core" data-nav-key="core" aria-label="Decision review"/);
  assert.match(html, /id="section-core" aria-labelledby="core-title"/);
  assert.match(html, /id="section-voki" aria-labelledby="voki-interface-title"/);
  assert.doesNotMatch(html, /data-voki-default-image|src="\/static\/assets\/voki\/Vokki-screen\.png"/);
  assert.match(html, /data-voki-character="riven"/);
  assert.match(html, /data-voki-character="nyra"/);
  assert.match(html, /data-voki-character="althea"/);
  assert.equal((html.match(/id="request-input"/g) || []).length, 1);
  assert.equal((html.match(/id="analyze-btn"/g) || []).length, 1);
  assert.match(html, /data-section="home" data-nav-key="home"/);
  assert.match(appSource, /selectSection\('home'\);[\s\S]*?refreshAuthenticationState\(\{ navigateToChat: false \}\)/);
});

test('Home search and composer use loaded data and the existing PARMAR chat flow', () => {
  const searchRecords = functionSource('homeSearchRecords');
  const openSearchResult = functionSource('openHomeSearchResult');
  const sendHomeChatMessage = functionSource('sendHomeChatMessage');
  const renderMemoryHighlights = functionSource('renderHomeMemoryHighlights');

  assert.match(searchRecords, /state\.sessions/);
  assert.match(searchRecords, /state\.memories/);
  assert.match(searchRecords, /researchHistoryRecords\(\)/);
  assert.match(searchRecords, /state\.audit/);
  assert.match(openSearchResult, /continueConversation\(record\.sessionId\)/);
  assert.match(openSearchResult, /selectSection\('memory'\)/);
  assert.match(sendHomeChatMessage, /dom\.chatInput\.value = message/);
  assert.match(sendHomeChatMessage, /submitChatMessage\(\)/);
  assert.match(renderMemoryHighlights, /state\.memories/);
  assert.match(functionSource('bindEvents'), /dom\.homeChatComposer\?\.addEventListener\('submit', sendHomeChatMessage\)/);
});

test('Home uses an animation-ready transparent derivative without changing official logo hashes', () => {
  const original = fs.readFileSync(path.join(staticDir, 'assets', 'parmar-emblem.png'));
  const derivative = fs.readFileSync(path.join(staticDir, 'assets', 'parmar-emblem-transparent.png'));
  const sha256 = (bytes) => crypto.createHash('sha256').update(bytes).digest('hex');
  assert.equal(sha256(original), 'd2327d8b5853a4c9dd5e43b8a776c3f91a962276b37cd1c8e136cab7db81c98d');
  assert.equal(sha256(derivative), 'de37e555b0f9111f36431ec2d2c6e43ba63eaa4341ae5bbab22eff12dc3b1d67');
  assert.equal(derivative.readUInt8(25), 6);
  assert.equal(derivative.readUInt32BE(16), 552);
  assert.equal(derivative.readUInt32BE(20), 548);
});

test('Home spatial engine uses a bounded welcome, device-aware particles and clean lifecycle', () => {
  assert.match(appSource, /function initializeHomeSpatialEngine\(\)/);
  assert.match(appSource, /parmar-home-welcome-v1/);
  assert.match(appSource, /const duration = reducedMotion \? 0 : visit\.seen \? 950 : 3000/);
  assert.match(appSource, /homeWelcomeState = 'active'/);
  assert.match(appSource, /homeWelcomeState = 'complete'/);
  assert.match(appSource, /hardwareConcurrency/);
  assert.match(appSource, /IntersectionObserver/);
  assert.match(appSource, /cancelAnimationFrame/);
  assert.match(appSource, /removeEventListener\('pointermove'/);
  assert.match(appSource, /window\.addEventListener\('pagehide', cleanup/);
});

test('The classic glass hamburger meets its size and line contract and toggles navigation', () => {
  const toggle = html.match(/<button class="sidebar-toggle"[^>]*>([\s\S]*?)<\/button>/);
  assert.ok(toggle, 'Expected the original sidebar toggle in the top navigation.');
  assert.equal((toggle[1].match(/<span><\/span>/g) || []).length, 2);
  assert.match(toggle[0], /aria-expanded="false" aria-controls="sidebar"/);
  assert.match(premiumStyles, /\.sidebar-toggle\s*\{[^}]*width:\s*35px;[^}]*height:\s*35px;[^}]*border-radius:\s*5px;/);
  assert.match(premiumStyles, /\.sidebar-toggle span\s*\{[^}]*width:\s*14px;[^}]*background:\s*#d3c9b9;/);
  assert.match(premiumStyles, /\.sidebar-toggle:hover\s*\{[^}]*border-color:\s*rgba\(200, 157, 105, 0\.4\);[^}]*background:\s*#1b1916;/);
  assert.doesNotMatch(premiumStyles, /\.sidebar-toggle\[aria-expanded="true"\]\s+span/);
  assert.match(
    premiumStyles,
    /@media \(max-width: 640px\)[\s\S]*?\.sidebar-toggle \{\s*width: 34px;\s*height: 34px;/,
  );
  assert.doesNotMatch(styles, /\.topbar-left \.sidebar-toggle[^{}]*\{[^}]*display:\s*none/);
  assert.match(
    functionSource('bindEvents'),
    /dom\.sidebarToggle\.addEventListener\('click', \(\) => toggleWorkspacePanel\('left', dom\.sidebarToggle\)\)/,
  );
  assert.match(functionSource('toggleWorkspacePanel'), /workspacePanels\[side\]/);
});

test('Primary navigation exposes the required six destinations and keeps modules accessible outside it', () => {
  const sidebar = html.match(/<aside class="sidebar" id="sidebar"[\s\S]*?<\/aside>/)?.[0];
  assert.ok(sidebar, 'Expected the original sidebar navigation.');
  const primaryNav = sidebar.match(/<nav class="nav" aria-label="Primary navigation">([\s\S]*?)<\/nav>/)?.[1];
  assert.ok(primaryNav, 'Expected the primary navigation rail.');
  const options = [
    ['Home', 'home'],
    ['Chats', 'chats'],
    ['VOKKI', 'voki'],
    ['AETHER', 'aether'],
    ['Marketplace', 'marketplace'],
    ['Logout', 'logout'],
  ];
  const entries = [...primaryNav.matchAll(/<button class="nav-item[^"]*"([^>]*)>([\s\S]*?)<\/button>/g)];
  assert.equal(entries.length, options.length);

  for (const [index, [label, section]] of options.entries()) {
    const escapedLabel = label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const [, attributes, content] = entries[index];
    assert.match(content, new RegExp(`<span>${escapedLabel}</span>`), `Missing sidebar label ${label}`);
    assert.match(attributes, new RegExp(`data-primary-navigation="${section}"`), `Incorrect primary order for ${label}`);
    if (section !== 'logout') {
      const expectedSection = section === 'chats' ? 'chat' : section;
      assert.match(attributes, new RegExp(`data-section="${expectedSection}"`), `Incorrect destination for ${label}`);
    } else {
      assert.doesNotMatch(attributes, /data-section=/);
      assert.match(attributes, /\bhidden\b/);
    }
    assert.match(attributes, /\btitle="/, `Missing tooltip for ${label}`);
    assert.match(content, /class="nav-mark nav-icon" aria-hidden="true"><svg/, `Missing icon for ${label}`);
  }

  const secondaryNav = sidebar.match(/<details class="sidebar-workspaces" id="sidebar-workspaces">([\s\S]*?)<\/details>/)?.[1] || '';
  assert.match(secondaryNav, /data-section="learning"/);
  assert.match(secondaryNav, /data-section="settings"/);
  assert.match(secondaryNav, /data-section="customize"/);
  assert.doesNotMatch(secondaryNav, /data-section="core"/);
  assert.match(html, /id="section-core"/);
  assert.match(html, /id="new-session-btn"[^>]*aria-label="New Chat"[^>]*title="New Chat"/);
  assert.match(html, /data-customize-category="integrations"/);
  assert.doesNotMatch(sidebar, /data-section="integrations"/);
  assert.match(styles, /body\.sidebar-collapsed \.nav-item > span:not\(\.nav-mark\)/);
  const redesignStyles = styles.slice(styles.indexOf('/* Reference-led PARMAR Home command center */'));
  assert.doesNotMatch(redesignStyles, /\.(?:nav-label|sidebar-section-label|nav-item > span:not\(\.nav-mark\))[^{}]*\{\s*display:\s*none/);
});

test('Home actions navigate to the existing workflows', () => {
  const navigations = [];
  const calls = [];
  const chatInput = { focus() { calls.push('focus-chat'); } };
  const requestInput = { focus() { calls.push('focus-request'); } };
  const context = vm.createContext({
    dom: {
      newSessionBtn: { click() { calls.push('new-session'); } },
      chatInput,
      requestInput,
      vokiInput: { focus() { calls.push('focus-voki'); } },
      approvalActions: { querySelector() { return { focus() { calls.push('focus-approval'); } }; } },
    },
    state: { selectedChatTools: new Set() },
    renderChatToolChips() { calls.push('render-chat-tools'); },
    setChatControlStatus() { calls.push('set-chat-tool-status'); },
    selectSection: (...args) => navigations.push(args),
    closeWorkspacePanel() {},
  });
  vm.runInContext(functionSource('navigateWorkspaceAction'), context);
  const navigate = context.navigateWorkspaceAction;

  navigate({ dataset: { action: 'new-chat' } });
  assert.deepEqual(calls.splice(0), ['new-session']);
  assert.deepEqual(navigations.pop(), ['chat', 'new-chat']);

  navigate({ dataset: { action: 'research-chat' } });
  assert.equal(context.state.selectedChatTools.has('web-search'), true);
  assert.deepEqual(calls.splice(0), ['render-chat-tools', 'set-chat-tool-status', 'focus-chat']);
  assert.deepEqual(navigations.pop(), ['chat']);

  navigate({ dataset: { section: 'core', homeFocus: 'request' } });
  assert.deepEqual(calls.splice(0), ['focus-request']);
  assert.deepEqual(navigations.pop(), ['core', 'core']);

  navigate({ dataset: { section: 'simulator' } });
  assert.deepEqual(navigations.pop(), ['simulator', 'simulator']);
  navigate({ dataset: { section: 'safety' } });
  assert.deepEqual(navigations.pop(), ['safety', 'safety']);

  navigate({ dataset: { section: 'voki' } });
  assert.deepEqual(calls.splice(0), ['focus-voki']);
  assert.deepEqual(navigations.pop(), ['voki', 'voki']);

  navigate({ dataset: { section: 'approvals', navKey: 'approvals', homeFocus: 'approval' } });
  assert.deepEqual(calls.splice(0), ['focus-approval']);
  assert.deepEqual(navigations.pop(), ['approvals', 'approvals']);

  assert.match(functionSource('bindEvents'), /dom\.analyzeBtn\.addEventListener\('click', analyzeRequest\)/);
  assert.match(functionSource('analyzeRequest'), /apiRequest\('\/api\/analyze'/);
  assert.match(functionSource('evaluateScenario'), /apiRequest\('\/api\/scenarios\/evaluate'/);
  assert.match(html, /id="section-safety"/);
  assert.match(homeSection(), /<strong>AETHER<\/strong><small>Open browser workspace<\/small>/);
  assert.match(html, /UNAVAILABLE IN THIS BUILD/);
});

test('Continue and Recent Work use persisted conversations, actual research, and existing audit entries', () => {
  const renderHome = functionSource('renderHome');
  const researchHistoryRecords = functionSource('researchHistoryRecords');
  const renderHistory = functionSource('renderHistory');
  const continueConversation = functionSource('continueConversation');
  const addAuditEntry = functionSource('addAuditEntry');
  const updateState = functionSource('updateState');

  assert.match(renderHome, /state\.sessions\.filter/);
  assert.match(renderHome, /state\.serverConversationIds\.has\(session\.id\)/);
  assert.match(researchHistoryRecords, /message\.analysis\?\.research/);
  assert.match(renderHome, /entry\.kind === 'simulation'/);
  assert.match(renderHome, /entry\.kind === 'decision'/);
  assert.match(renderHistory, /renderHome\(\)/);
  assert.match(continueConversation, /selectServerConversation\(selected\.id\)/);
  assert.match(continueConversation, /renderSessionMessages\(\)/);
  assert.match(addAuditEntry, /localStorage\.setItem\(STORAGE_KEYS\.audit, JSON\.stringify\(state\.audit\)\)/);
  assert.match(updateState, /scenarioSimulation \? 'simulation' : 'decision'/);
  assert.match(appSource, /STORAGE_KEYS = \{[\s\S]*?localDemoSessions: 'parmar-sessions-v1'[\s\S]*?audit: 'parmar-audit-v1'/);
  assert.doesNotMatch(appSource, /home-work-history|home-activity-history|home-recent-storage/);
});

test('Needs Attention is gated by a genuine pending approval and returns to its existing controls', () => {
  const renderHome = functionSource('renderHome');
  const navigate = functionSource('navigateWorkspaceAction');
  assert.match(renderHome, /state\.pendingApprovalId/);
  assert.match(renderHome, /readinessState === 'WAITING_FOR_HUMAN'/);
  assert.match(renderHome, /!dom\.approvalActions\.hidden/);
  assert.match(homeSection(), /data-home-focus="approval"/);
  assert.match(navigate, /dom\.approvalActions\?\.querySelector\('button\[data-decision\]'\)\?\.focus\(\)/);
  assert.match(appSource, /apiRequest\('\/api\/approval'/);
});

test('proactive VOKKI events originate from accepted chat results, not scenario or phone simulations', () => {
  const publish = functionSource('publishVerifiedVokiEvent');
  const chat = functionSource('submitChatMessage');
  const scenario = functionSource('evaluateScenario');
  const phone = functionSource('runPhoneSimulation');

  assert.match(publish, /PARMARVOKKISpeech\?\.createProactiveEvent\(result\)/);
  assert.match(publish, /parmar-verified-voki-event/);
  assert.match(chat, /publishVerifiedVokiEvent\(result\)/);
  assert.doesNotMatch(scenario, /publishVerifiedVokiEvent|parmar-verified-voki-event/);
  assert.doesNotMatch(phone, /publishVerifiedVokiEvent|parmar-verified-voki-event/);
});

test('Home motion is reduced with the user preference and follows real review state', () => {
  assert.match(homeStyles, /\.home-stage-avatar\[data-lifecycle-state="THINKING"\] \.home-avatar-orbit-two/);
  assert.match(homeStyles, /\.home-stage-avatar\[data-lifecycle-state="WAITING_FOR_HUMAN"\] \.home-avatar-orbit/);
  assert.match(
    homeStyles,
    /@media \(prefers-reduced-motion: reduce\)[\s\S]*?\.home-stage-avatar\[data-lifecycle-state="RISK_CHECK"\] \.home-avatar-orbit-two\s*\{\s*animation:\s*none;/,
  );
  assert.match(html, /id="settings-reduced-motion"/);
});

test('Home and dedicated VOKKI render local 3D characters without a static portrait fallback', () => {
  const avatarSource = fs.readFileSync(path.join(staticDir, 'voki-avatar.js'), 'utf8');
  const premiumStyles = fs.readFileSync(path.join(staticDir, 'premium.css'), 'utf8');
  const designStyles = fs.readFileSync(path.join(staticDir, 'design-system.css'), 'utf8');
  const appInitialize = functionSource('initialize');
  const setVokiState = functionSource('setVokiState');
  const avatarAsset = fs.readFileSync(path.join(staticDir, 'assets', 'voki', 'Vokki-screen.png'));
  const originalAsset = fs.readFileSync(path.join(staticDir, 'assets', 'voki', 'Vokki.png'));
  const provenance = JSON.parse(fs.readFileSync(
    path.join(staticDir, 'assets', 'voki', 'Vokki-screen.provenance.json'),
    'utf8',
  ));
  const suppliedReference = fs.readFileSync(path.join(__dirname, '..', '..', 'Vokki.png'));
  const sha256 = (bytes) => crypto.createHash('sha256').update(bytes).digest('hex');
  assert.match(avatarSource, /source: 'local-character-catalog'/);
  assert.match(avatarSource, /reference: 'characters\.json'/);
  assert.match(avatarSource, /sourceAsset: 'riven\/RIVEN\.glb'/);
  assert.match(avatarSource, /asset: '\/static\/assets\/voki\/riven\/RIVEN\.glb'/);
  assert.doesNotMatch(avatarSource, /data-voki-default-image|Vokki-screen\.png/);
  assert.deepEqual(avatarAsset.subarray(0, 8), Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]));
  assert.deepEqual(originalAsset, suppliedReference);
  assert.equal(avatarAsset.readUInt32BE(16), 1097);
  assert.equal(avatarAsset.readUInt32BE(20), 615);
  assert.equal(sha256(avatarAsset), provenance.sha256);
  assert.equal(sha256(originalAsset), provenance.sourceSha256);
  assert.deepEqual(provenance.crop, { x: 125, y: 83, width: 1097, height: 615 });
  assert.equal(provenance.opaque, true);
  assert.equal((html.match(/data-voki-3d-canvas/g) || []).length, 2);
  const homeAvatar = html.match(/<div class="home-stage-avatar"[\s\S]*?<\/div>/)?.[0];
  const workspaceAvatar = html.match(/<div class="voki-avatar"[\s\S]*?<\/div>/)?.[0];
  assert.match(homeAvatar || '', /data-voki-3d-canvas/);
  assert.match(workspaceAvatar || '', /data-voki-3d-canvas/);
  assert.doesNotMatch(homeAvatar || '', /<img\b/);
  assert.doesNotMatch(workspaceAvatar || '', /<img\b/);
  const homeComposer = html.match(/<form class="home-chat-composer"[\s\S]*?<\/form>/)?.[0];
  assert.ok(homeComposer);
  assert.doesNotMatch(homeComposer, /<img\b/);
  assert.match(homeStyles, /\.home-avatar-canvas\s*\{/);
  assert.match(premiumStyles, /\.voki-avatar\s*\{\s*width:\s*min\(100%, 620px\);/);
  assert.match(premiumStyles, /body\[data-active-section="voki"\] \.voki-avatar\s*\{\s*width:\s*100%;/);
  assert.match(appInitialize, /state\.homeVokiAvatar = new window\.PARMARVOKKIAvatar\.VOKKIAvatarPresentation/);
  assert.match(setVokiState, /state\.homeVokiAvatar\?\.setLifecycle/);
  assert.match(setVokiState, /dom\.homeVokiStatus\.textContent = presentation\.label/);
  assert.match(html, /id="home-voki-status">STATE UNAVAILABLE<\/small>/);
  for (const lifecycle of ['LISTENING', 'THINKING', 'ANALYZING', 'RISK_CHECK', 'WAITING_FOR_HUMAN', 'RESPONSE_SAFETY', 'RELEASED', 'WITHHELD', 'BLOCKED', 'PROVIDER_FAILED']) {
    assert.match(avatarSource, new RegExp(`\\b${lifecycle}:`));
  }
  assert.match(html, /id="section-chat"/);
  assert.match(html, /id="section-core"/);
});

test('PARMAR logo variants are available at their responsive app entry points', () => {
  const logo = fs.readFileSync(path.join(staticDir, 'assets', 'parmar-logo.png'));
  const emblem = fs.readFileSync(path.join(staticDir, 'assets', 'parmar-emblem.png'));
  const wordmark = fs.readFileSync(path.join(staticDir, 'assets', 'parmar-wordmark.png'));
  const premiumStyles = fs.readFileSync(path.join(staticDir, 'premium.css'), 'utf8');
  assert.deepEqual(logo.subarray(0, 8), Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]));
  assert.deepEqual(emblem.subarray(0, 8), Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]));
  assert.deepEqual(wordmark.subarray(0, 8), Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]));
  assert.match(html, /rel="icon" type="image\/png" href="\/static\/assets\/parmar-emblem\.png"/);
  assert.match(html, /class="sidebar-brand-emblem" src="\/static\/assets\/parmar-emblem\.png"/);
  assert.match(html, /class="sidebar-brand-wordmark" src="\/static\/assets\/parmar-wordmark\.png"/);
  assert.match(html, /class="mobile-brand-emblem" src="\/static\/assets\/parmar-emblem\.png"/);
  assert.match(html, /class="mobile-brand-wordmark" src="\/static\/assets\/parmar-wordmark\.png"/);
  assert.equal((html.match(/src="\/static\/assets\/parmar-wordmark\.png"/g) || []).length, 3);
  assert.doesNotMatch(html, /chat-brand-logo/);
  assert.doesNotMatch(html.match(/<a class="brand-block sidebar-brand"[\s\S]*?<\/a>/)?.[0] || '', /parmar-logo\.png/);
  assert.match(premiumStyles, /\.sidebar-brand-lockup\s*\{[^}]*display:\s*inline-flex;[^}]*align-items:\s*center;/s);
  assert.match(premiumStyles, /\.sidebar-brand-emblem\s*\{[^}]*width:\s*34px;[^}]*height:\s*34px;/s);
  assert.match(premiumStyles, /\.sidebar-brand-wordmark\s*\{[^}]*width:\s*min\(100px,/s);
  assert.match(premiumStyles, /\.mobile-brand-emblem\s*\{[^}]*width:\s*25px;[^}]*height:\s*25px;/s);
  assert.match(premiumStyles, /body\.sidebar-collapsed \.sidebar-brand-wordmark\s*\{\s*display:\s*none;/);
});
