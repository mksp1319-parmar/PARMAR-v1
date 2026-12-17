const { test, expect } = require('@playwright/test');

const viewports = [
  { name: 'desktop', width: 1440, height: 1000 },
  { name: 'desktop-1280', width: 1280, height: 900 },
  { name: 'tablet', width: 768, height: 1024 },
  { name: 'mobile-420', width: 420, height: 844 },
  { name: 'mobile-430', width: 430, height: 844 },
  { name: 'mobile', width: 390, height: 844 },
  { name: 'mobile-360', width: 360, height: 800 },
];

function localConversations() {
  const now = Date.now();
  return [
    {
      id: 'session-chat-a',
      title: 'Planning a careful release',
      createdAt: now - 60_000,
      updatedAt: now - 60_000,
      messages: [
        { role: 'user', text: 'How should I plan a careful release?' },
        { role: 'assistant', text: 'Local Demo is not a conversational model.' },
      ],
    },
    {
      id: 'session-chat-b',
      title: 'Comparing two approaches',
      createdAt: now,
      updatedAt: now,
      messages: [
        { role: 'user', text: 'Compare two approaches.' },
        { role: 'assistant', text: 'Local Demo is not a conversational model.' },
      ],
    },
  ];
}

async function openChat(page) {
  const navigationToggle = page.locator('#sidebar-toggle');
  if (await navigationToggle.getAttribute('aria-expanded') === 'false') {
    await navigationToggle.click();
  }
  await page.locator('#sidebar button.nav-item[data-section="chat"]').click();
  if (await page.evaluate(() => window.innerWidth <= 920)) {
    await expect(page.locator('body')).toHaveAttribute('data-left-panel-state', 'closed', { timeout: 10_000 });
  }
}

const markdownFixture = [
  '# Release summary',
  '',
  'PARMAR keeps **bold** and *italic* text, an [approved link](https://example.com/docs), and inline `release.ready` readable.',
  'This stored line should stay on its own line.',
  '',
  '## Checklist',
  '',
  '- Validate the response',
  '- Preserve the conversation',
  '',
  '1. Review the release',
  '2. Confirm the result',
  '',
  '> Human review remains in control.',
  '',
  '| Field | Value |',
  '| --- | --- |',
  '| Channel | Stable |',
  '| Owner | PARMAR |',
  '',
  '```js',
  `const release = "${'x'.repeat(220)}";`,
  '```',
  '',
  '[Unsafe](javascript:window.__markdownXss = true) [Data](data:text/html,blocked)',
  '',
  '<img src=x onerror="window.__markdownXss = true">',
  '<svg onload="window.__markdownXss = true"></svg>',
].join('\n');

function releasedChatResult(message) {
  return {
    status: 'RELEASED',
    message,
    lifecycle: { current_state: 'RELEASED' },
    response_safety: { status: 'PASS' },
    provider_status: 'COMPLETED',
    response_disposition: 'RELEASED',
    voki_contract: {
      lifecycle: { state: 'RELEASED' },
      provider: { status: 'COMPLETED' },
      response_safety: { status: 'PASS' },
      response_disposition: 'RELEASED',
    },
  };
}

for (const viewport of [
  { name: 'desktop', width: 1440, height: 1000 },
  { name: 'tablet', width: 768, height: 1024 },
  { name: 'mobile', width: 390, height: 844 },
]) {
  test(`Chat Markdown renders safely and fits ${viewport.name}`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.addInitScript((assistantText) => {
      localStorage.setItem('parmar-sessions-v1', JSON.stringify([{
        id: 'markdown-fixture',
        title: 'Markdown fixture',
        createdAt: Date.now(),
        updatedAt: Date.now(),
        messages: [
          { role: 'user', text: 'Question with **bold** and _italic_.\nSecond line.' },
          { role: 'assistant', text: assistantText },
        ],
      }]));
    }, markdownFixture);
    await page.goto('/');
    await openChat(page);
    if (viewport.width <= 900) await page.locator('#chat-history-toggle').click();
    await page.locator('#chat-history-list [data-session-id="markdown-fixture"]').click();

    const userMessage = page.getByRole('group', { name: 'PARMAR message' });
    const assistantMessage = page.getByRole('group', { name: 'YOU message' });
    const userBubble = userMessage.locator('.message-bubble');
    const assistantBubble = assistantMessage.locator('.message-bubble');
    await expect(userBubble.locator('strong')).toHaveText('bold');
    await expect(userBubble.locator('em')).toHaveText('italic');
    await expect(userBubble.locator('br')).toHaveCount(1);
    await expect(userBubble).toHaveCSS('background-color', 'rgb(36, 59, 67)');
    await expect(assistantMessage.locator('.message-meta')).toHaveCount(0);
    await expect(userMessage.locator('.message-meta')).toHaveCount(0);
    await expect(assistantMessage).toHaveAttribute('aria-label', 'YOU message');
    await expect(userMessage).toHaveAttribute('aria-label', 'PARMAR message');

    await expect(assistantBubble.locator('h1')).toHaveText('Release summary');
    await expect(assistantBubble.locator('h2')).toHaveText('Checklist');
    await expect(assistantBubble.locator('ul li')).toHaveCount(2);
    await expect(assistantBubble.locator('ol li')).toHaveCount(2);
    await expect(assistantBubble.locator('blockquote')).toContainText('Human review remains in control.');
    await expect(assistantBubble.locator('table tr')).toHaveCount(3);
    await expect(assistantBubble.locator('p > code')).toHaveText('release.ready');
    await expect(assistantBubble.locator('pre code')).toContainText('const release');
    await expect(assistantBubble.locator('a')).toHaveCount(1);
    await expect(assistantBubble.locator('a')).toHaveAttribute('href', 'https://example.com/docs');
    await expect(assistantBubble.locator('a')).toHaveAttribute('target', '_blank');
    await expect(assistantBubble.locator('a')).toHaveAttribute('rel', 'noopener noreferrer');
    await expect(assistantBubble.locator('img, svg, script')).toHaveCount(0);
    await expect(assistantBubble).toContainText('<img src=x onerror="window.__markdownXss = true">');

    const securityAndLayout = await page.evaluate(() => {
      const pre = document.querySelector('.message.assistant pre');
      const table = document.querySelector('.message.assistant table');
      const unsafeParagraph = Array.from(document.querySelectorAll('.message.assistant .message-bubble p'))
        .find((paragraph) => paragraph.textContent.includes('[Unsafe]'));
      const unsafeTextRange = document.createRange();
      unsafeTextRange.selectNodeContents(unsafeParagraph);
      return {
        xssExecuted: window.__markdownXss === true,
        unsafeLinks: document.querySelectorAll('.message-bubble a[href^="javascript:"], .message-bubble a[href^="data:"]').length,
        pageWidth: document.documentElement.scrollWidth,
        viewportWidth: window.innerWidth,
        preOverflow: getComputedStyle(pre).overflowX,
        preScrolls: pre.scrollWidth > pre.clientWidth,
        tableOverflow: getComputedStyle(table).overflowX,
        overflowingParagraphs: Array.from(document.querySelectorAll('.message.assistant .message-bubble p'))
          .filter((paragraph) => paragraph.scrollWidth > paragraph.clientWidth).length,
        unsafeParagraphText: unsafeParagraph.textContent,
        unsafeTextRects: Array.from(unsafeTextRange.getClientRects(), (rect) => ({
          left: rect.left,
          right: rect.right,
          width: rect.width,
        })),
        safeUrls: [
          window.PARMARChatMarkdown.safeHttpUrl('http://example.com'),
          window.PARMARChatMarkdown.safeHttpUrl('https://example.com/path'),
          window.PARMARChatMarkdown.safeHttpUrl('javascript:alert(1)'),
          window.PARMARChatMarkdown.safeHttpUrl('data:text/html,blocked'),
          window.PARMARChatMarkdown.safeHttpUrl('https://user:pass@example.com'),
        ],
      };
    });
    expect(securityAndLayout.xssExecuted).toBe(false);
    expect(securityAndLayout.unsafeLinks).toBe(0);
    expect(securityAndLayout.pageWidth).toBeLessThanOrEqual(securityAndLayout.viewportWidth);
    expect(securityAndLayout.preOverflow).toBe('auto');
    expect(securityAndLayout.preScrolls).toBe(true);
    expect(securityAndLayout.tableOverflow).toBe('auto');
    expect(securityAndLayout.overflowingParagraphs).toBe(0);
    expect(securityAndLayout.unsafeParagraphText).toContain('[Unsafe](javascript:window.__markdownXss = true)');
    expect(securityAndLayout.unsafeTextRects.every(({ left, right }) => left >= 0 && right <= securityAndLayout.viewportWidth), JSON.stringify(securityAndLayout)).toBe(true);
    expect(securityAndLayout.safeUrls).toEqual([true, true, false, false, false]);

    const screenshotPath = testInfo.outputPath(`chat-markdown-${viewport.name}.png`);
    await page.screenshot({ path: screenshotPath });
    await testInfo.attach(`chat-markdown-${viewport.name}`, {
      path: screenshotPath,
      contentType: 'image/png',
    });
  });
}

for (const viewport of [
  { name: 'desktop-1440', width: 1440, height: 1000 },
  { name: 'desktop-1920', width: 1920, height: 1080 },
  { name: 'tablet-768', width: 768, height: 1024 },
  { name: 'mobile-390', width: 390, height: 844 },
  { name: 'mobile-420', width: 420, height: 844 },
]) {
  test(`Chat fills the available viewport and aligns composer controls at ${viewport.name}`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.addInitScript(() => {
      localStorage.setItem('parmar-sessions-v1', JSON.stringify([{
        id: 'layout-regression',
        title: 'Layout regression',
        createdAt: Date.now(),
        updatedAt: Date.now(),
        messages: [
          { role: 'user', text: 'Keep this conversation readable and within the available workspace.' },
          { role: 'assistant', text: 'Local Demo is deterministic safety review, not conversational AI.' },
        ],
      }]));
    });
    await page.goto('/');
    await openChat(page);
    if (viewport.width <= 900) await page.locator('#chat-history-toggle').click();
    await page.locator('#chat-history-list [data-session-id="layout-regression"]').click();

    const screenshotPath = testInfo.outputPath(`chat-layout-${viewport.name}.png`);
    await page.screenshot({ path: screenshotPath });
    await testInfo.attach(`chat-layout-${viewport.name}`, {
      path: screenshotPath,
      contentType: 'image/png',
    });

    const layout = await page.evaluate(() => {
      const bounds = (selector) => document.querySelector(selector).getBoundingClientRect().toJSON();
      const chatMain = document.querySelector('.chat-main');
      const chatMainStyle = getComputedStyle(chatMain);
      const send = document.querySelector('#chat-submit');
      const sendStyle = getComputedStyle(send);
      const attachment = document.querySelector('#chat-attachment-button');
      const attachmentStyle = getComputedStyle(attachment);
      const microphone = document.querySelector('#chat-microphone-button');
      const microphoneStyle = getComputedStyle(microphone);
      const arrow = getComputedStyle(send.querySelector('svg path'));
      const thread = document.querySelector('#chat-thread');
      const threadStyle = getComputedStyle(thread);
      const mainPanel = document.querySelector('.main-panel');
      const panelBefore = getComputedStyle(mainPanel, '::before');
      const messageVisibility = Array.from(thread.querySelectorAll('.message-bubble'), (bubble) => {
        const range = document.createRange();
        range.selectNodeContents(bubble);
        const textRects = Array.from(range.getClientRects());
        return {
          text: bubble.innerText,
          bubble: bubble.getBoundingClientRect().toJSON(),
          textVisible: textRects.length > 0 && textRects.every((textRect) => {
            const hit = document.elementFromPoint(textRect.left + textRect.width / 2, textRect.top + textRect.height / 2);
            return Boolean(hit && bubble.contains(hit));
          }),
        };
      });
      const positionedOverlaps = Array.from(document.querySelectorAll('body *'))
        .map((element) => {
          const style = getComputedStyle(element);
          const elementBounds = element.getBoundingClientRect();
          return {
            selector: element.id ? `#${element.id}` : `${element.tagName.toLowerCase()}.${String(element.className).replaceAll(' ', '.')}`,
            position: style.position,
            zIndex: style.zIndex,
            opacity: style.opacity,
            background: style.backgroundColor,
            pointerEvents: style.pointerEvents,
            bounds: elementBounds.toJSON(),
          };
        })
        .filter((element) => ['absolute', 'fixed', 'sticky'].includes(element.position)
          && element.bounds.width > 0 && element.bounds.height > 0
          && messageVisibility.some(({ bubble }) => element.bounds.left < bubble.right && element.bounds.right > bubble.left
            && element.bounds.top < bubble.bottom && element.bounds.bottom > bubble.top));
      return {
        viewport: { width: innerWidth, height: innerHeight },
        page: { width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight },
        shell: bounds('.app-shell'),
        panel: bounds('.main-panel'),
        workspace: bounds('.workspace'),
        surface: bounds('.conversation-surface'),
        chatMain: bounds('.chat-main'),
        chatMainContentWidth: chatMain.clientWidth
          - parseFloat(chatMainStyle.paddingLeft)
          - parseFloat(chatMainStyle.paddingRight),
        thread: bounds('#chat-thread'),
        threadMaxHeight: threadStyle.maxHeight,
        messageContents: Array.from(document.querySelectorAll('#chat-thread .message-content'), (element) => element.getBoundingClientRect().toJSON()),
        messageVisibility,
        positionedOverlaps,
        composer: bounds('.chat-composer'),
        note: bounds('.composer-note'),
        attachment: bounds('#chat-attachment-button'),
        attachmentIcon: bounds('#chat-attachment-button svg'),
        attachmentBackground: attachmentStyle.backgroundColor,
        attachmentBorderStyle: attachmentStyle.borderTopStyle,
        microphone: bounds('#chat-microphone-button'),
        send: bounds('#chat-submit'),
        sendColor: sendStyle.backgroundColor,
        sendBorderRadius: sendStyle.borderRadius,
        arrowFill: arrow.fill,
        arrowStroke: arrow.stroke,
        microphoneBackground: microphoneStyle.backgroundColor,
        microphoneBorderStyle: microphoneStyle.borderTopStyle,
        workspaceBackground: getComputedStyle(mainPanel).backgroundColor,
        surfaceBackground: getComputedStyle(document.querySelector('.conversation-surface')).backgroundColor,
        panelBefore: {
          content: panelBefore.content,
          position: panelBefore.position,
          zIndex: panelBefore.zIndex,
          opacity: panelBefore.opacity,
          background: panelBefore.backgroundColor,
          backgroundImage: panelBefore.backgroundImage,
          pointerEvents: panelBefore.pointerEvents,
        },
        labels: Array.from(document.querySelectorAll('#chat-thread .message-meta'))
          .filter((element) => element.getClientRects().length > 0).length,
      };
    });

    expect(layout.page.width).toBeLessThanOrEqual(layout.viewport.width);
    expect(layout.page.height).toBeLessThanOrEqual(layout.viewport.height + 1);
    expect(layout.shell.height).toBeCloseTo(layout.viewport.height, 0);
    expect(layout.panel.top).toBeGreaterThanOrEqual(-1);
    expect(layout.panel.bottom).toBeLessThanOrEqual(layout.viewport.height + 1);
    expect(Math.abs(layout.panel.height - layout.viewport.height)).toBeLessThanOrEqual(1);
    expect(layout.surface.left).toBeCloseTo(layout.workspace.left, 0);
    expect(layout.surface.width).toBeCloseTo(layout.workspace.width, 0);
    expect(Math.abs(layout.surface.bottom - layout.viewport.height)).toBeLessThanOrEqual(1);
    expect(layout.workspaceBackground).toBe('rgb(16, 18, 20)');
    expect(layout.surfaceBackground).toBe(layout.workspaceBackground);
    expect(layout.thread.width).toBeCloseTo(layout.chatMainContentWidth, 0);
    expect(layout.threadMaxHeight).toBe('none');
    expect(layout.thread.bottom).toBeLessThanOrEqual(layout.composer.top);
    expect(layout.messageVisibility).toHaveLength(2);
    expect(layout.messageVisibility.every(({ textVisible }) => textVisible)).toBe(true);
    expect(layout.positionedOverlaps).toEqual([]);
    expect(layout.panelBefore.content).toBe('""');
    expect(layout.panelBefore.opacity).toBe('1');
    expect(layout.panelBefore.pointerEvents).toBe('none');
    expect(Math.abs((layout.composer.left + layout.composer.width / 2) - (layout.chatMain.left + layout.chatMain.width / 2))).toBeLessThanOrEqual(1);
    expect(layout.messageContents.every(({ width }) => width <= 720)).toBe(true);
    expect(layout.messageContents.every(({ left, width }) => Math.abs((left + width / 2) - (layout.thread.left + layout.thread.width / 2)) <= 1)).toBe(true);
    expect(layout.composer.bottom).toBeLessThanOrEqual(layout.viewport.height);
    expect(layout.note.bottom).toBeLessThanOrEqual(layout.viewport.height);
    expect(layout.attachment.left).toBeGreaterThanOrEqual(layout.composer.left);
    expect(layout.microphone.right).toBeLessThanOrEqual(layout.composer.right);
    expect(layout.send.right).toBeLessThanOrEqual(layout.composer.right);
    expect([layout.attachment, layout.microphone, layout.send]
      .every(({ top, bottom }) => top >= layout.composer.top && bottom <= layout.composer.bottom)).toBe(true);
    expect(layout.attachment.width).toBe(40);
    expect(layout.attachment.height).toBe(40);
    expect(layout.attachmentIcon.width).toBe(20);
    expect(layout.attachmentBackground).toBe('rgba(0, 0, 0, 0)');
    expect(layout.attachmentBorderStyle).toBe('none');
    expect(layout.microphone.width).toBe(40);
    expect(layout.microphone.height).toBe(40);
    expect(layout.send.width).toBe(40);
    expect(layout.send.height).toBe(40);
    expect(layout.sendBorderRadius).toBe('50%');
    expect(layout.sendColor).toBe('rgb(242, 233, 216)');
    expect(layout.microphone.right).toBeLessThan(layout.send.left);
    expect(layout.send.left - layout.microphone.right).toBeLessThanOrEqual(12);
    expect(layout.attachment.left).toBeLessThan(layout.microphone.left);
    expect(layout.microphoneBackground).toBe('rgba(0, 0, 0, 0)');
    expect(layout.microphoneBorderStyle).toBe('none');
    expect(layout.arrowFill).toBe('none');
    expect(layout.arrowStroke).not.toBe('none');
    expect(layout.labels).toBe(0);

    const sendButton = page.locator('#chat-submit');
    await sendButton.hover();
    await expect(sendButton).toHaveCSS('background-color', 'rgb(255, 247, 233)');
    await page.locator('#chat-microphone-button').focus();
    await page.keyboard.press('Tab');
    await expect(sendButton).toBeFocused();
    await expect(sendButton).toHaveCSS('outline-width', '2px');
  });
}

test('Chat progressive response reveal finishes as sanitized Markdown', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/');
  await openChat(page);
  const answer = 'A streamed **released answer** with a [safe link](https://example.com/release).';
  await page.route('**/api/chat', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(releasedChatResult(answer)),
  }));

  await page.locator('#chat-input').fill('Test progressive rendering');
  await page.locator('#chat-submit').click();
  const bubble = page.locator('.message.assistant .message-bubble');
  const visibleReveal = bubble.locator('.message-bubble-visual');
  await expect.poll(() => visibleReveal.textContent()).not.toBe('');
  await expect(bubble.locator('strong')).toHaveText('released answer');
  await expect(bubble.locator('a')).toHaveAttribute('href', 'https://example.com/release');
});

test('accepted button sends clear once and preserve a draft typed while waiting', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/');
  await openChat(page);
  let requestCount = 0;
  let acceptResponse;
  const responseGate = new Promise((resolve) => { acceptResponse = resolve; });
  const answer = 'The **first message was accepted.**';
  await page.route('**/api/chat', async (route) => {
    requestCount += 1;
    await responseGate;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(releasedChatResult(answer)),
    });
  });

  const input = page.locator('#chat-input');
  await input.fill('First accepted message');
  await page.locator('#chat-submit').click();
  await expect.poll(() => requestCount).toBe(1);
  await expect(input).toHaveValue('');
  await expect(input).toBeFocused();
  await expect(page.getByRole('group', { name: 'PARMAR message' })).toContainText('First accepted message');

  await input.fill('A new draft while PARMAR is responding');
  acceptResponse();
  await expect(page.locator('.message.assistant strong')).toHaveText('first message was accepted.');
  await expect(input).toHaveValue('A new draft while PARMAR is responding');
  await expect.poll(() => requestCount).toBe(1);
});

test('Enter sends once and clears only the accepted message', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/');
  await openChat(page);
  let requestCount = 0;
  await page.route('**/api/chat', async (route) => {
    requestCount += 1;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(releasedChatResult('Enter was accepted.')),
    });
  });

  const input = page.locator('#chat-input');
  await input.fill('Send with Enter');
  await input.press('Enter');
  await expect(input).toHaveValue('');
  await expect(input).toBeFocused();
  await expect(page.getByRole('group', { name: 'PARMAR message' })).toContainText('Send with Enter');
  await input.press('Enter');
  await expect.poll(() => requestCount).toBe(1);
});

test('Universal Tools opens above the composer without moving it at all required viewport sizes', async ({ page }) => {
  const viewports = [
    { width: 360, height: 800 },
    { width: 390, height: 844 },
    { width: 420, height: 844 },
    { width: 768, height: 1024 },
    { width: 1440, height: 1000 },
    { width: 1920, height: 1080 },
  ];
  await page.goto('/');
  await openChat(page);

  for (const viewport of viewports) {
    await page.setViewportSize(viewport);
    const composerBefore = await page.locator('.chat-composer').evaluate((element) => {
      const bounds = element.getBoundingClientRect();
      return { top: bounds.top, bottom: bounds.bottom };
    });
    await page.locator('#chat-attachment-button').click();
    await expect(page.locator('#chat-tools-menu')).toBeVisible();
    const layout = await page.evaluate(() => {
      const bounds = (selector) => document.querySelector(selector).getBoundingClientRect().toJSON();
      const composer = bounds('.chat-composer');
      const controls = [
        bounds('#chat-attachment-button'),
        bounds('#chat-microphone-button'),
        bounds('#chat-submit'),
      ];
      return {
        viewport: { width: innerWidth, height: innerHeight },
        page: { width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight },
        composer,
        menu: bounds('#chat-tools-menu'),
        controls,
        input: bounds('#chat-input'),
        actions: bounds('.composer-actions'),
      };
    });
    expect(layout.menu.left).toBeGreaterThanOrEqual(0);
    expect(layout.menu.right).toBeLessThanOrEqual(layout.viewport.width);
    expect(layout.menu.bottom).toBeLessThanOrEqual(layout.composer.top);
    expect(layout.composer.top).toBeCloseTo(composerBefore.top, 0);
    expect(layout.composer.bottom).toBeCloseTo(composerBefore.bottom, 0);
    expect(layout.controls.map(({ width, height }) => [width, height]))
      .toEqual([[40, 40], [40, 40], [40, 40]]);
    expect(layout.input.bottom).toBeLessThanOrEqual(layout.actions.top);
    expect(layout.page.width).toBeLessThanOrEqual(layout.viewport.width);
    expect(layout.page.height).toBeLessThanOrEqual(layout.viewport.height + 1);
    await page.locator('#chat-attachment-button').click();
    await expect(page.locator('#chat-tools-menu')).toBeHidden();
  }
});

test('Universal Tools supports keyboard dismissal, honest availability, and selected web-search payloads', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await openChat(page);
  const trigger = page.locator('#chat-attachment-button');
  const menu = page.locator('#chat-tools-menu');

  await trigger.focus();
  await trigger.press('ArrowDown');
  await expect(page.locator('[data-chat-tool="upload-files"]')).toBeFocused();
  await page.locator('[data-chat-tool="upload-files"]').press('ArrowDown');
  await expect(page.locator('[data-chat-tool="photos"]')).toBeFocused();
  await page.locator('[data-chat-tool="photos"]').press('Escape');
  await expect(menu).toBeHidden();
  await expect(trigger).toBeFocused();

  await trigger.click();
  await expect(menu.locator('[data-chat-tool]')).toHaveCount(16);
  await expect(menu).toContainText('Add to message');
  await expect(menu).toContainText('AI Intelligence');
  await expect(menu).toContainText('Creation Studio');
  await expect(menu).toContainText('Development & Productivity');
  await expect(menu).not.toContainText(/Multi-Model Selector|Microphone|VOKKI|AETHER|Integrations|Marketplace|Memory Management|Agent Studio/);
  await page.locator('#chat-input').click();
  await expect(menu).toBeHidden();

  const requestBodies = [];
  await page.route('**/api/chat', async (route) => {
    requestBodies.push(route.request().postDataJSON());
    const response = releasedChatResult(
      requestBodies.length === 1 ? 'A response with a returned source.' : 'A normal Chat response.',
    );
    if (requestBodies.length === 1) {
      response.research = {
        contract_version: '1.0',
        status: 'RESULTS',
        sources: [{
          title: 'PARMAR research source',
          url: 'https://example.com/source',
          domain: 'example.com',
          provider_id: 'configured-search',
          source_id: 'source-1',
          snippet: 'Returned by the configured search service.',
          metadata: {},
        }],
        reason_code: null,
      };
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(response),
    });
  });

  await trigger.click();
  await page.locator('#chat-tool-web-search').click();
  await expect(page.locator('#chat-selected-tools .chat-tool-chip')).toHaveText(/Web Search/);
  await expect(page.locator('#chat-tool-web-search')).toHaveAttribute('aria-pressed', 'true');
  await page.locator('#chat-input').fill('Check one source for this decision.');
  await page.locator('#chat-submit').click();
  await expect.poll(() => requestBodies.length).toBe(1);
  expect(requestBodies[0]).toHaveProperty('research', true);
  await expect(page.locator('.message-research a')).toHaveAttribute('href', 'https://example.com/source');

  await page.locator('#chat-selected-tools .chat-tool-chip-remove').click();
  await expect(page.locator('#chat-selected-tools')).toBeHidden();
  await expect(page.locator('#chat-tool-web-search')).toHaveAttribute('aria-pressed', 'false');
  await page.locator('#chat-input').fill('Continue without search.');
  await page.locator('#chat-submit').click();
  await expect.poll(() => requestBodies.length).toBe(2);
  expect(requestBodies[1]).not.toHaveProperty('research');
});

test('Universal Tools opens only existing Knowledge, Learning, and Workflow workspaces', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await openChat(page);

  await page.locator('#chat-attachment-button').click();
  await page.locator('[data-chat-tool="knowledge-hub"]').click();
  await expect(page.locator('#section-knowledge')).toHaveClass(/active/);
  await expect(page.locator('#knowledge-title')).toHaveText('Knowledge Hub');
  await expect(page.locator('#chat-selected-tools')).toBeHidden();

  await openChat(page);
  await page.locator('#chat-attachment-button').click();
  await page.locator('[data-chat-tool="study-learn"]').click();
  await expect(page.locator('#section-learning')).toHaveClass(/active/);
  await expect(page.locator('#section-learning')).toContainText('Track study activity you enter.');

  await openChat(page);
  await page.locator('#chat-attachment-button').click();
  await page.locator('[data-chat-tool="workflows"]').click();
  await expect(page.locator('#section-workflow')).toHaveClass(/active/);
  await expect(page.locator('#section-workflow')).toContainText('Workflows do not execute or trigger external actions');
});

test('Universal Tools reports each unsupported operation without simulating success', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await openChat(page);

  const unavailableTools = [
    ['photos', 'Photo attachments are unavailable'],
    ['camera', 'Camera capture is unavailable'],
    ['think', 'Advanced reasoning selection is unavailable'],
    ['deep-research', 'Deep Research is unavailable'],
    ['create-image', 'Image generation is unavailable'],
    ['create-video', 'Video generation is unavailable'],
    ['create-document', 'Document generation is unavailable'],
    ['create-slides', 'Slide generation is unavailable'],
    ['code', 'Interactive Code assistance is unavailable'],
    ['data-analysis', 'Data Analysis is unavailable'],
    ['ai-agents', 'AI agent delegation is unavailable'],
  ];

  for (const [tool, unavailableMessage] of unavailableTools) {
    await page.locator('#chat-attachment-button').click();
    await page.locator(`[data-chat-tool="${tool}"]`).click();
    await expect(page.locator('#chat-tools-menu')).toBeHidden();
    await expect(page.locator('#chat-control-status'))
      .toHaveAttribute('data-state', 'unavailable');
    await expect(page.locator('#chat-control-status')).toContainText(unavailableMessage);
    await expect(page.locator('#chat-thread .message')).toHaveCount(0);
  }
});

test('Universal Tools reports upload limits and microphone uses on-device VOKKI recognition', async ({ page }) => {
  await page.addInitScript(() => {
    class TestRecognition {
      static async available({ processLocally }) {
        return processLocally ? 'available' : 'unavailable';
      }

      constructor() {
        this.processLocally = false;
      }

      start() {
        window.__recognitionStartedLocally = this.processLocally === true;
        this.onstart?.();
        const finalResult = [{ transcript: 'Voice composer message' }];
        finalResult.isFinal = true;
        this.onresult?.({ results: [finalResult] });
        this.onend?.();
      }

      abort() {}
    }

    window.SpeechRecognition = TestRecognition;
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/');
  await openChat(page);
  let requestBody;
  await page.route('**/api/chat', async (route) => {
    requestBody = route.request().postDataJSON();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(releasedChatResult('Voice message accepted.')),
    });
  });

  await page.locator('#chat-attachment-button').click();
  await expect(page.locator('#chat-tools-menu')).toBeVisible();
  await page.locator('[data-chat-tool="upload-files"]').click();
  await expect(page.locator('#chat-control-status')).toContainText('File uploads are unavailable');
  await expect(page.locator('input[type="file"]')).toHaveCount(0);
  await page.locator('#chat-microphone-button').click();
  await expect.poll(() => requestBody?.message).toBe('Voice composer message');
  await expect(page.getByRole('group', { name: 'PARMAR message' })).toContainText('Voice composer message');
  await expect(page.locator('#chat-input')).toHaveValue('');
  expect(await page.evaluate(() => window.__recognitionStartedLocally)).toBe(true);
});

test('composer microphone keeps permission state and can cancel on-device listening', async ({ page }) => {
  await page.addInitScript(() => {
    class TestRecognition {
      static async available() {
        return 'available';
      }

      constructor() {
        this.processLocally = false;
      }

      start() {
        window.__activeRecognition = this;
        this.onstart?.();
      }

      abort() {
        this.onend?.();
      }
    }

    window.SpeechRecognition = TestRecognition;
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/');
  await openChat(page);
  const microphone = page.locator('#chat-microphone-button');
  await microphone.click();
  await expect(microphone).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('#chat-control-status')).toContainText('listening');
  await microphone.click();
  await expect(microphone).toHaveAttribute('aria-pressed', 'false');
  await expect(page.locator('#chat-control-status')).toContainText('Voice input cancelled');
  await expect(page.locator('#chat-thread .message.user')).toHaveCount(0);
});

for (const viewport of viewports) {
  test(`Chat history and composer fit ${viewport.name} viewport`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto('/');
    await openChat(page);
    await expect(page.locator('.nav-item.active')).toHaveText('Chats');

    const historyPanel = page.locator('#chat-history-panel');
    const historyToggle = page.locator('#chat-history-toggle');
    const compact = viewport.width <= 900;
    await expect(historyToggle).toHaveAttribute('aria-expanded', compact ? 'false' : 'true');
    if (compact) await expect(historyPanel).toBeHidden();
    else await expect(historyPanel).toBeVisible();
    await expect(page.locator('#section-chat .composer-tool')).toHaveCount(0);
    await expect(page.locator('#section-chat .composer-voki')).toHaveCount(0);
    await expect(page.locator('#chat-submit')).toHaveAttribute('aria-label', 'Send message');
    await expect(page.locator('#chat-submit svg')).toHaveCount(1);
    await expect(page.locator('#research-mode')).toHaveCount(0);
    await expect(page.locator('#section-chat .composer-research')).toHaveCount(0);
    await expect(page.locator('.global-search')).toBeHidden();
    await expect(page.locator('.header-controls')).toBeHidden();
    await expect(page.locator('#section-chat > .view-heading')).toHaveCount(0);

    const layout = await page.evaluate(() => ({
      viewportWidth: window.innerWidth,
      viewportHeight: window.innerHeight,
      documentWidth: document.documentElement.scrollWidth,
      appShell: document.querySelector('.app-shell').getBoundingClientRect().toJSON(),
      mainPanel: document.querySelector('.main-panel').getBoundingClientRect().toJSON(),
      topbar: (() => {
        const element = document.querySelector('.topbar');
        const style = getComputedStyle(element);
        return {
          bounds: element.getBoundingClientRect().toJSON(),
          display: style.display,
          gridTemplateColumns: style.gridTemplateColumns,
          flexDirection: style.flexDirection,
        };
      })(),
      topbarLeft: document.querySelector('.topbar-left').getBoundingClientRect().toJSON(),
      headerControls: document.querySelector('.header-controls').getBoundingClientRect().toJSON(),
      workspace: document.querySelector('.workspace').getBoundingClientRect().toJSON(),
      activeSection: document.querySelector('.section-view.active').getBoundingClientRect().toJSON(),
      globalSearch: document.querySelector('.global-search').getBoundingClientRect().toJSON(),
      globalSearchInput: document.querySelector('#global-search-input').getBoundingClientRect().toJSON(),
      conversationSurface: document.querySelector('.conversation-surface').getBoundingClientRect().toJSON(),
      chatMainContentWidth: (() => {
        const element = document.querySelector('.chat-main');
        const style = getComputedStyle(element);
        return element.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
      })(),
      chatMainBounds: document.querySelector('.chat-main').getBoundingClientRect().toJSON(),
      chatThreadWidth: document.querySelector('#chat-thread').getBoundingClientRect().width,
      chatComposerWidth: document.querySelector('.chat-composer').getBoundingClientRect().width,
      composer: document.querySelector('.chat-composer').getBoundingClientRect().toJSON(),
      composerNote: document.querySelector('.composer-note').getBoundingClientRect().toJSON(),
      workspaceFooterDisplay: getComputedStyle(document.querySelector('.workspace-footer')).display,
      input: document.querySelector('#chat-input').getBoundingClientRect().toJSON(),
      send: document.querySelector('#chat-submit').getBoundingClientRect().toJSON(),
      sendHitTarget: (() => {
        const send = document.querySelector('#chat-submit');
        const bounds = send.getBoundingClientRect();
        const target = document.elementFromPoint(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
        return {
          id: target?.closest('#chat-submit')?.id || null,
          tag: target?.tagName || null,
          targetId: target?.id || null,
          targetClass: target?.className?.toString() || null,
          bodyClass: document.body.className,
        };
      })(),
    }));
    expect(layout.documentWidth).toBeLessThanOrEqual(layout.viewportWidth);
    expect(Math.abs(layout.chatThreadWidth - layout.chatMainContentWidth), JSON.stringify(layout)).toBeLessThanOrEqual(1);
    expect(layout.chatComposerWidth, JSON.stringify(layout)).toBeLessThanOrEqual(760);
    expect(Math.abs((layout.composer.left + layout.composer.width / 2)
      - (layout.chatMainBounds.left + layout.chatMainBounds.width / 2))).toBeLessThanOrEqual(1);
    expect(layout.mainPanel.height, JSON.stringify(layout)).toBe(viewport.height);
    expect(layout.activeSection.bottom, JSON.stringify(layout)).toBeLessThanOrEqual(viewport.height + 1);
    expect(layout.activeSection.bottom, JSON.stringify(layout)).toBeGreaterThanOrEqual(viewport.height - 1);
    expect(layout.conversationSurface.bottom, JSON.stringify(layout)).toBeLessThanOrEqual(viewport.height + 1);
    expect(layout.conversationSurface.bottom, JSON.stringify(layout)).toBeGreaterThanOrEqual(viewport.height - 1);
    expect(layout.workspaceFooterDisplay).toBe('none');
    expect(layout.composer.width, JSON.stringify(layout)).toBeGreaterThan(0);
    expect(layout.input.width, JSON.stringify(layout)).toBeGreaterThan(140);
    expect(layout.composer.bottom, JSON.stringify(layout)).toBeLessThanOrEqual(viewport.height + 1);
    expect(layout.composerNote.bottom, JSON.stringify(layout)).toBeLessThanOrEqual(viewport.height - 8);
    expect(layout.send.bottom, JSON.stringify(layout)).toBeLessThanOrEqual(viewport.height + 1);
    expect(layout.sendHitTarget.id, JSON.stringify(layout)).toBe('chat-submit');
    if (viewport.width > 900) {
      const geometry = await page.evaluate(() => ({
        historyWidth: document.querySelector('#chat-history-panel').getBoundingClientRect().width,
        composerWidth: document.querySelector('.chat-composer').getBoundingClientRect().width,
        headingHeight: document.querySelector('#section-chat .conversation-topline').getBoundingClientRect().height,
      }));
      expect(geometry.historyWidth).toBeGreaterThanOrEqual(268);
      expect(geometry.composerWidth).toBeGreaterThan(0);
      expect(geometry.headingHeight).toBeLessThanOrEqual(58);
    }
    if (viewport.width <= 900) {
      expect(layout.globalSearch.width, JSON.stringify(layout)).toBe(0);
      const hitTargets = await page.evaluate(() => [
        document.querySelector('#sidebar-toggle'),
        document.querySelector('#chat-history-toggle'),
        document.querySelector('#chat-submit'),
      ].map((element) => {
        const bounds = element.getBoundingClientRect();
        return { width: bounds.width, height: bounds.height };
      }));
      expect(hitTargets.slice(0, 2).every(({ width, height }) => width >= 44 && height >= 44), JSON.stringify(hitTargets)).toBe(true);
      expect(hitTargets[2]).toEqual({ width: 40, height: 40 });
    }
    const screenshotPath = testInfo.outputPath(`chat-${viewport.name}.png`);
    await page.screenshot({ path: screenshotPath });
    await testInfo.attach(`chat-${viewport.name}`, {
      path: screenshotPath,
      contentType: 'image/png',
    });

    if (compact) {
      await historyToggle.click();
      await expect(historyPanel).toBeVisible();
      await expect(historyPanel).toHaveAttribute('role', 'dialog');
      await expect(historyPanel).toHaveAttribute('aria-modal', 'true');
      await expect(historyToggle).toHaveAttribute('aria-expanded', 'true');
      await expect(page.locator('#chat-history-filter')).toBeFocused();
      await expect.poll(() => page.locator('#chat-history-filter').evaluate(
        (element) => element.getBoundingClientRect().height,
      )).toBeGreaterThanOrEqual(44);
      await page.locator('#chat-history-filter').press('Shift+Tab');
      await expect(page.locator('#new-session-btn')).toBeFocused();
      await page.locator('#new-session-btn').press('Shift+Tab');
      await expect(page.locator('#chat-history-close')).toBeFocused();
      await page.locator('#chat-history-close').press('Tab');
      await expect(page.locator('#new-session-btn')).toBeFocused();
      await historyPanel.press('Escape');
      await expect(historyPanel).toBeHidden();
      await expect(historyPanel).not.toHaveAttribute('aria-modal');
      await expect(historyToggle).toBeFocused();
      await page.setViewportSize({ width: 390, height: 460 });
      await page.locator('#chat-input').focus();
      const shortLayout = await page.locator('#chat-input').evaluate((input) => {
        const bounds = input.getBoundingClientRect();
        const send = document.querySelector('#chat-submit');
        const sendBounds = send.getBoundingClientRect();
        const sendTarget = document.elementFromPoint(
          sendBounds.x + sendBounds.width / 2,
          sendBounds.y + sendBounds.height / 2,
        );
        return {
          top: bounds.top,
          bottom: bounds.bottom,
          viewportHeight: window.innerHeight,
          sendBottom: sendBounds.bottom,
          sendHitTarget: sendTarget?.closest('#chat-submit')?.id || null,
        };
      });
      expect(shortLayout.top).toBeGreaterThanOrEqual(0);
      expect(shortLayout.bottom).toBeLessThanOrEqual(shortLayout.viewportHeight);
      expect(shortLayout.sendBottom, JSON.stringify(shortLayout)).toBeLessThanOrEqual(shortLayout.viewportHeight);
      expect(shortLayout.sendHitTarget, JSON.stringify(shortLayout)).toBe('chat-submit');
    } else {
      await historyToggle.click();
      await expect(historyPanel).toBeHidden();
      await expect(historyToggle).toHaveAttribute('aria-expanded', 'false');
      const collapsedSurfaceBottom = await page.locator('.conversation-surface').evaluate(
        (element) => element.getBoundingClientRect().bottom,
      );
      expect(collapsedSurfaceBottom).toBeGreaterThanOrEqual(viewport.height - 1);
    }
  });
}

test('Chat keeps only conversation essentials and leaves global navigation intact', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/');
  await openChat(page);

  await expect(page.locator('#section-chat h1')).toHaveCount(0);
  await expect(page.locator('#section-chat .chat-history-toggle')).toBeVisible();
  await expect(page.locator('#new-session-btn')).toBeVisible();
  await expect(page.locator('#chat-history-filter')).toBeVisible();
  await expect(page.locator('#chat-input')).toBeVisible();
  await expect(page.locator('#chat-submit')).toBeVisible();
  await expect(page.locator('#research-mode')).toHaveCount(0);
  await expect(page.locator('#sidebar [data-section="research"]')).toHaveCount(0);
  await expect(page.locator('#section-chat [data-section="research"]')).toHaveCount(0);
  await expect(page.locator('#section-chat .chat-brand-logo, #section-chat .human-note')).toHaveCount(0);
  await expect(page.locator('#section-chat .chat-empty-emblem, #section-chat .chat-empty-eyebrow')).toHaveCount(0);
});

test('switching local conversations preserves each unsent draft and the new-chat action clears it', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.addInitScript((sessions) => {
    localStorage.setItem('parmar-sessions-v1', JSON.stringify(sessions));
  }, localConversations());
  await page.goto('/');
  await openChat(page);

  const toggle = page.getByRole('button', { name: /conversation history/ });
  const input = page.locator('#chat-input');
  await toggle.click();
  await page.locator('#chat-history-filter').fill('careful release');
  await expect(page.locator('#chat-history-list [data-session-id]')).toHaveCount(1);
  await expect(page.locator('#chat-history-list [data-session-id]')).toContainText('Planning a careful release');
  await page.locator('#chat-history-filter').clear();
  await expect(page.locator('#chat-history-list [data-session-id]')).toHaveCount(2);
  await page.locator('#chat-history-filter').fill('not in loaded history');
  await expect(page.locator('#chat-history-list .history-empty')).toHaveText('No loaded conversations match this filter.');
  await page.locator('#chat-history-filter').clear();
  await page.locator('#chat-history-list [data-session-id="session-chat-a"]').click();
  await input.fill('Draft for conversation A');
  await toggle.click();
  await page.locator('#chat-history-list [data-session-id="session-chat-b"]').click();
  await expect(input).toHaveValue('');
  await input.fill('Draft for conversation B');
  await toggle.click();
  await page.locator('#chat-history-list [data-session-id="session-chat-a"]').click();
  await expect(input).toHaveValue('Draft for conversation A');

  await toggle.click();
  await page.locator('#new-session-btn').click();
  await expect(input).toHaveValue('');
  await expect(page.locator('#chat-history-panel')).toBeHidden();
  await expect(toggle).toBeFocused();
});

test('Chat header and navigation drawer New Chat controls share safe session creation', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.addInitScript((sessions) => {
    localStorage.setItem('parmar-sessions-v1', JSON.stringify(sessions));
    window.__conversationSelections = [];
    window.addEventListener('parmar-conversation-selection-changed', (event) => {
      window.__conversationSelections.push(event.detail.conversationId);
    });
  }, localConversations());
  await page.goto('/');
  await openChat(page);

  await expect(page.locator('#chat-new-session-button')).toHaveAccessibleName('New Chat');
  const headerNewChatBox = await page.locator('#chat-new-session-button').boundingBox();
  expect(headerNewChatBox.width).toBeGreaterThanOrEqual(44);
  expect(headerNewChatBox.height).toBeGreaterThanOrEqual(44);
  await page.locator('#chat-new-session-button').dblclick();
  await expect(page.locator('#chat-input')).toHaveValue('');
  await expect(page.locator('#chat-thread .message')).toHaveCount(0);
  const afterHeaderAction = await page.evaluate(() => JSON.parse(localStorage.getItem('parmar-sessions-v1')));
  expect(afterHeaderAction).toEqual(expect.arrayContaining([
    expect.objectContaining({ id: 'session-chat-a' }),
    expect.objectContaining({ id: 'session-chat-b' }),
  ]));
  const headerActionIds = await page.evaluate(() => window.__conversationSelections
    .filter((id) => id && !['session-chat-a', 'session-chat-b'].includes(id)));
  expect(headerActionIds).toHaveLength(1);
  expect(['session-chat-a', 'session-chat-b']).not.toContain(headerActionIds[0]);

  await page.waitForTimeout(450);
  await page.locator('#sidebar-toggle').click();
  await expect(page.locator('#sidebar-new-chat-button')).toBeVisible();
  const drawerNewChatBox = await page.locator('#sidebar-new-chat-button').boundingBox();
  expect(drawerNewChatBox.height).toBeGreaterThanOrEqual(44);
  await page.locator('#sidebar-new-chat-button').click();
  await expect(page.locator('#chat-input')).toHaveValue('');
  await expect(page.locator('#chat-thread .message')).toHaveCount(0);
  const afterDrawerAction = await page.evaluate(() => JSON.parse(localStorage.getItem('parmar-sessions-v1')));
  expect(afterDrawerAction).toEqual(expect.arrayContaining([
    expect.objectContaining({ id: 'session-chat-a' }),
    expect.objectContaining({ id: 'session-chat-b' }),
  ]));
  const allActionIds = await page.evaluate(() => window.__conversationSelections
    .filter((id) => id && !['session-chat-a', 'session-chat-b'].includes(id)));
  expect(allActionIds).toHaveLength(2);
  expect(new Set(allActionIds).size).toBe(2);
});

test('mobile history close control restores focus and global navigation stays independent', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await openChat(page);

  const historyToggle = page.locator('#chat-history-toggle');
  const historyPanel = page.locator('#chat-history-panel');
  await historyToggle.click();
  await expect(page.locator('#chat-history-scrim')).toHaveCSS('background-color', 'rgba(0, 0, 0, 0.24)');
  await expect(page.locator('#chat-history-filter')).toBeFocused();
  const historyClose = await page.locator('#chat-history-close').boundingBox();
  const historyNewChat = await page.locator('#new-session-btn').boundingBox();
  await expect(page.locator('#new-session-btn')).toContainText('New chat');
  expect(historyClose.x + historyClose.width).toBeLessThanOrEqual(historyNewChat.x);
  await page.locator('#chat-history-close').click();
  await expect(historyPanel).toBeHidden();
  await expect(historyToggle).toBeFocused();

  const chatExpanded = await historyToggle.getAttribute('aria-expanded');
  const navigationToggle = page.locator('#sidebar-toggle');
  await navigationToggle.click();
  await expect(page.locator('body')).toHaveAttribute('data-left-panel-state', 'open');
  await expect(historyToggle).toHaveAttribute('aria-expanded', chatExpanded);
  await navigationToggle.press('Escape');
  await expect(page.locator('body')).toHaveAttribute('data-left-panel-state', 'closed', { timeout: 10_000 });
  await expect(navigationToggle).toBeFocused();
});

test('composer keyboard submits once and concurrent send actions do not duplicate requests', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/');
  await openChat(page);

  let requests = 0;
  let releaseRequest;
  const requestGate = new Promise((resolve) => { releaseRequest = resolve; });
  await page.route('**/api/chat', async (route) => {
    requests += 1;
    await requestGate;
    await route.abort('failed');
  });

  const input = page.locator('#chat-input');
  await input.fill('Keyboard submission test');
  await input.press('Shift+Enter');
  await expect(input).toHaveValue('Keyboard submission test\n');
  await input.press('Enter');
  await expect.poll(() => requests).toBe(1);
  await expect(page.locator('#chat-submit')).toBeEnabled();
  await expect(page.locator('#chat-submit')).toHaveAttribute('aria-label', 'Stop generation');
  await page.locator('#chat-submit').click({ force: true });
  await expect(page.locator('#chat-submit')).toHaveAttribute('aria-label', 'Send message');
  await input.fill('Keep this second draft');
  await expect.poll(() => requests).toBe(1);
  await expect(input).toHaveValue('Keep this second draft');
  releaseRequest();
  await expect(input).toHaveValue('Keep this second draft');
});

test('mobile short-height Chat keeps the composer and send target visible', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 460 });
  await page.goto('/');
  await openChat(page);
  await page.locator('#chat-input').focus();
  await expect(page.locator('#chat-input')).toBeFocused();

  const layout = await page.evaluate(() => {
    const input = document.querySelector('#chat-input').getBoundingClientRect();
    const send = document.querySelector('#chat-submit').getBoundingClientRect();
    const composer = document.querySelector('.chat-composer').getBoundingClientRect();
    const actions = document.querySelector('.composer-actions').getBoundingClientRect();
    const actionTargets = Array.from(document.querySelectorAll('.composer-actions button'), (button) => {
      const bounds = button.getBoundingClientRect();
      return { width: bounds.width, height: bounds.height, bottom: bounds.bottom };
    });
    const composerNote = document.querySelector('.composer-note').getBoundingClientRect();
    const target = document.elementFromPoint(send.x + send.width / 2, send.y + send.height / 2);
    return {
      width: document.documentElement.scrollWidth,
      viewportWidth: window.innerWidth,
      documentHeight: document.documentElement.scrollHeight,
      viewportHeight: window.innerHeight,
      inputTop: input.top,
      inputBottom: input.bottom,
      actionsTop: actions.top,
      composerBottom: composer.bottom,
      sendBottom: send.bottom,
      composerNoteBottom: composerNote.bottom,
      sendTarget: target?.closest('#chat-submit')?.id || null,
      actionTargets,
    };
  });
  expect(layout.width).toBeLessThanOrEqual(layout.viewportWidth);
  expect(layout.documentHeight).toBeLessThanOrEqual(layout.viewportHeight + 1);
  expect(layout.inputTop).toBeGreaterThanOrEqual(0);
  expect(layout.inputBottom).toBeLessThanOrEqual(460);
  expect(layout.inputBottom).toBeLessThanOrEqual(layout.actionsTop);
  expect(layout.composerBottom).toBeLessThanOrEqual(460);
  expect(layout.sendBottom).toBeLessThanOrEqual(460);
  expect(layout.actionTargets).toHaveLength(3);
  expect(layout.actionTargets.every(({ width, height, bottom }) => width === 40 && height === 40 && bottom <= 460)).toBe(true);
  expect(layout.composerNoteBottom).toBeLessThanOrEqual(452);
  expect(layout.sendTarget).toBe('chat-submit');

  const screenshotPath = testInfo.outputPath('chat-mobile-short.png');
  await page.screenshot({ path: screenshotPath });
  await testInfo.attach('chat-mobile-short', { path: screenshotPath, contentType: 'image/png' });
});

test('long Chat history scrolls inside the conversation canvas without moving the composer', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const messages = Array.from({ length: 60 }, (_, index) => ({
    role: index % 2 === 0 ? 'user' : 'assistant',
    text: index % 2 === 0
      ? `Historical question ${index / 2 + 1}: review a long decision record.`
      : 'Local Demo is deterministic safety review, not conversational AI.',
  }));
  await page.addInitScript((historyMessages) => {
    localStorage.setItem('parmar-sessions-v1', JSON.stringify([{
      id: 'long-chat-history',
      title: 'Long decision record',
      createdAt: Date.now(),
      updatedAt: Date.now(),
      messages: historyMessages,
    }]));
  }, messages);
  await page.goto('/');
  await openChat(page);

  await page.locator('#chat-history-toggle').click();
  await page.locator('#chat-history-list [data-session-id="long-chat-history"]').click();
  const transcript = page.locator('#chat-thread');
  await expect(transcript.locator('.message')).toHaveCount(60);
  await expect.poll(() => transcript.evaluate((thread) => thread.scrollHeight - thread.scrollTop - thread.clientHeight)).toBeLessThan(72);
  const initialScroll = await transcript.evaluate((thread) => ({
    bottom: thread.scrollTop + thread.clientHeight,
    height: thread.scrollHeight,
  }));
  expect(initialScroll.height - initialScroll.bottom).toBeLessThanOrEqual(72);
  const screenshotPath = testInfo.outputPath('chat-long-transcript-mobile.png');
  await page.screenshot({ path: screenshotPath });
  await testInfo.attach('chat-long-transcript-mobile', {
    path: screenshotPath,
    contentType: 'image/png',
  });
  const layout = await page.evaluate(() => {
    const thread = document.querySelector('#chat-thread');
    const composer = document.querySelector('.chat-composer').getBoundingClientRect();
    const viewportHeight = window.innerHeight;
    return {
      threadScrollHeight: thread.scrollHeight,
      threadClientHeight: thread.clientHeight,
      composerBottom: composer.bottom,
      viewportHeight,
      documentHeight: document.documentElement.scrollHeight,
    };
  });
  expect(layout.threadScrollHeight).toBeGreaterThan(layout.threadClientHeight);
  expect(layout.composerBottom).toBeLessThanOrEqual(layout.viewportHeight);
  expect(layout.documentHeight).toBeLessThanOrEqual(layout.viewportHeight + 1);
});

test('Chat copy action copies the exact message and exposes no unsupported message actions', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText: async (text) => { window.__copiedChatText = text; } },
    });
  });
  const conversations = localConversations();
  conversations[0].messages = [
    { role: 'user', text: 'Keep exact whitespace.\nSecond line.' },
    { role: 'assistant', text: 'PARMAR Local Demo is deterministic.' },
  ];
  await page.addInitScript((sessions) => {
    localStorage.setItem('parmar-sessions-v1', JSON.stringify(sessions));
  }, conversations);
  await page.goto('/');
  await openChat(page);
  await page.locator('#chat-history-list [data-session-id="session-chat-a"]').click();

  const userMessage = page.getByRole('group', { name: 'PARMAR message' });
  const assistantMessage = page.getByRole('group', { name: 'YOU message' });
  await expect(userMessage.locator('.message-meta')).toHaveCount(0);
  await expect(assistantMessage.locator('.message-meta')).toHaveCount(0);
  await expect(userMessage).toHaveAttribute('aria-label', 'PARMAR message');
  await expect(assistantMessage).toHaveAttribute('aria-label', 'YOU message');
  await expect(userMessage.locator('.message-bubble')).toHaveCSS('background-color', 'rgb(36, 59, 67)');
  await expect(userMessage.locator('.message-bubble')).toHaveCSS('color', 'rgb(244, 242, 237)');
  await expect(assistantMessage.getByRole('button')).toHaveCount(6);
  await expect(assistantMessage.getByRole('button', { name: 'Like', exact: true })).toBeVisible();
  await expect(assistantMessage.getByRole('button', { name: 'Dislike' })).toBeVisible();
  await expect(assistantMessage.getByRole('button', { name: 'Copy' })).toBeVisible();
  await expect(assistantMessage.getByRole('button', { name: 'Open VOKKI voice' })).toBeVisible();
  await expect(assistantMessage.getByRole('button', { name: 'Share' })).toBeVisible();
  await expect(assistantMessage.getByRole('button', { name: 'More' })).toBeVisible();
  const screenshotPath = testInfo.outputPath('chat-fixture-transcript-desktop.png');
  await page.screenshot({ path: screenshotPath });
  await testInfo.attach('chat-fixture-transcript-desktop', {
    path: screenshotPath,
    contentType: 'image/png',
  });
  await assistantMessage.getByRole('button', { name: 'Copy', exact: true }).click();
  await expect(assistantMessage.getByRole('button', { name: 'Response copied', exact: true })).toBeVisible();
  expect(await page.evaluate(() => window.__copiedChatText)).toBe('PARMAR Local Demo is deterministic.');
});

test('Chat leaves web search off by default and ordinary failures do not restore the submitted message', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/');
  await openChat(page);
  let requestBody;
  await page.route('**/api/chat', async (route) => {
    requestBody = route.request().postDataJSON();
    await route.abort('failed');
  });

  await expect(page.locator('#research-mode')).toHaveCount(0);
  await page.locator('#chat-input').fill('Check one source for this decision.');
  await page.locator('#chat-submit').click();
  await expect.poll(() => requestBody?.message).toBe('Check one source for this decision.');
  expect(requestBody).not.toHaveProperty('research');
  await expect(page.locator('#chat-input')).toHaveValue('');
  await expect(page.getByRole('group', { name: 'PARMAR message' })).toContainText('Check one source for this decision.');
  await expect(page.locator('#research-mode')).toHaveCount(0);
});

for (const viewport of [
  { name: '360x800', width: 360, height: 800 },
  { name: '390x844', width: 390, height: 844 },
  { name: '420x844', width: 420, height: 844 },
  { name: '768x1024', width: 768, height: 1024 },
  { name: '1440x1000', width: 1440, height: 1000 },
  { name: '1920x1080', width: 1920, height: 1080 },
]) {
  test(`Chat clamp, Markdown and glass composer are visually verified at ${viewport.name}`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    const shortResponse = 'A brief answer begins here.  \nIt has a second readable line.  \nAnd a third concise line.';
    const longResponse = Array.from({ length: 18 }, (_, index) => (
      `Line ${String(index + 1).padStart(2, '0')}: a measured response stays readable.`
    )).join('  \n');
    const secondLongResponse = Array.from({ length: 20 }, (_, index) => (
      `Second ${String(index + 1).padStart(2, '0')}: this message expands independently.`
    )).join('  \n');
    const thirdLongResponse = Array.from({ length: 16 }, (_, index) => (
      `Third ${String(index + 1).padStart(2, '0')}: this message keeps its own state.`
    )).join('  \n');
    const markdownResponse = [
      '## Evidence summary',
      '',
      'This long response preserves structured Markdown while its message is collapsed.',
      '',
      '### Key points',
      '',
      '- First finding remains readable.',
      '- Second finding includes a [safe reference](https://example.com/evidence).',
      '- Third finding retains its original content.',
      '- Fourth finding demonstrates longer list content.',
      '- Fifth finding remains part of the same answer.',
      '',
      '| Measure | Result |',
      '| --- | --- |',
      '| Visible lines | About seven |',
      '| Original content | Preserved |',
      '',
      'Equation text stays intact: $a^2 + b^2 = c^2$.',
      '',
      '```js',
      'function preserveAnswer(message) {',
      '  return message.originalContent;',
      '}',
      '```',
      '',
      'The final paragraph confirms that expansion reveals the complete response.',
    ].join('\n');
    const sessionMessages = [
      { role: 'user', text: 'Show the three response lengths.' },
      { role: 'assistant', text: shortResponse },
      { role: 'user', text: 'Expand the first long answer independently.' },
      { role: 'assistant', text: longResponse },
      { role: 'user', text: 'Expand the second long answer independently.' },
      { role: 'assistant', text: secondLongResponse },
      { role: 'user', text: 'Expand the third long answer independently.' },
      { role: 'assistant', text: thirdLongResponse },
      { role: 'user', text: 'Preserve the structured Markdown answer.' },
      { role: 'assistant', text: markdownResponse },
    ];
    await page.addInitScript((messages) => {
      localStorage.setItem('parmar-sessions-v1', JSON.stringify([{
        id: 'expandable-chat',
        title: 'Expandable message fixture',
        createdAt: Date.now(),
        updatedAt: Date.now(),
        messages,
      }]));
    }, sessionMessages);
    await page.goto('/');
    await openChat(page);
    const historyToggle = page.locator('#chat-history-toggle');
    if (await historyToggle.getAttribute('aria-expanded') === 'false') await historyToggle.click();
    await page.locator('#chat-history-list [data-session-id="expandable-chat"]')
      .click();

    await expect(page.locator('#chat-history-list .history-group-label, #chat-history-list .history-item small'))
      .toHaveCount(0);
    const assistantMessages = page.locator('#chat-thread .message.assistant');
    await expect(assistantMessages).toHaveCount(5);
    const shortMessage = assistantMessages.nth(0);
    const longMessage = assistantMessages.nth(1);
    const secondLongMessage = assistantMessages.nth(2);
    const thirdLongMessage = assistantMessages.nth(3);
    const markdownMessage = assistantMessages.nth(4);
    const shortBubble = shortMessage.locator('.message-bubble');
    const longBubble = longMessage.locator('.message-bubble');
    const secondLongBubble = secondLongMessage.locator('.message-bubble');
    const thirdLongBubble = thirdLongMessage.locator('.message-bubble');
    const markdownBubble = markdownMessage.locator('.message-bubble');
    await expect(shortMessage.getByRole('button', { name: 'Show more' })).toBeHidden();
    await expect(longMessage.getByRole('button', { name: 'Show more' })).toBeVisible();
    await expect(secondLongMessage.getByRole('button', { name: 'Show more' })).toBeVisible();
    await expect(thirdLongMessage.getByRole('button', { name: 'Show more' })).toBeVisible();
    await expect(markdownMessage.getByRole('button', { name: 'Show more' })).toBeVisible();
    await expect(page.locator('#chat-thread > .message')).toHaveCount(10);
    await expect(longBubble).toHaveClass(/message-bubble-clamped/);
    await expect(secondLongBubble).toHaveClass(/message-bubble-clamped/);
    await expect(thirdLongBubble).toHaveClass(/message-bubble-clamped/);
    await expect(markdownBubble).toHaveClass(/message-bubble-clamped/);

    const clampMetrics = await longBubble.evaluate((bubble) => {
      const range = document.createRange();
      range.selectNodeContents(bubble);
      const bubbleBounds = bubble.getBoundingClientRect();
      const lineTops = [...new Set(Array.from(range.getClientRects())
        .filter((rect) => rect.height > 1)
        .map((rect) => Math.round(rect.top)))];
      const visibleLines = lineTops.filter((top) => top >= bubbleBounds.top - 1
        && top + Number.parseFloat(getComputedStyle(bubble).lineHeight) <= bubbleBounds.bottom + 1);
      return {
        clientHeight: bubble.clientHeight,
        scrollHeight: bubble.scrollHeight,
        lineHeight: Number.parseFloat(getComputedStyle(bubble).lineHeight),
        visibleLines: visibleLines.length,
      };
    });
    expect(clampMetrics.scrollHeight).toBeGreaterThan(clampMetrics.clientHeight);
    expect(clampMetrics.visibleLines, JSON.stringify(clampMetrics)).toBeGreaterThanOrEqual(7);
    expect(clampMetrics.visibleLines, JSON.stringify(clampMetrics)).toBeLessThanOrEqual(9);

    await expect(markdownBubble.locator('h2')).toHaveText('Evidence summary');
    await expect(markdownBubble.locator('ul li')).toHaveCount(5);
    await expect(markdownBubble.locator('table')).toBeAttached();
    await expect(markdownBubble.locator('a[href="https://example.com/evidence"]')).toBeAttached();
    await expect(markdownBubble.locator('pre code')).toContainText('preserveAnswer');
    await expect(markdownBubble).toContainText('$a^2 + b^2 = c^2$');

    const composerMetrics = await page.evaluate(() => {
      const bounds = (element) => {
        const rect = element.getBoundingClientRect();
        return {
          left: rect.left,
          right: rect.right,
          top: rect.top,
          bottom: rect.bottom,
          width: rect.width,
          height: rect.height,
        };
      };
      const composer = document.querySelector('.chat-composer');
      const chatMain = document.querySelector('.chat-main');
      const input = document.querySelector('#chat-input');
      const attachment = document.querySelector('#chat-attachment-button');
      const microphone = document.querySelector('#chat-microphone-button');
      const send = document.querySelector('#chat-submit');
      const attachmentIcon = attachment.querySelector('svg');
      const microphoneIcon = microphone.querySelector('svg');
      const sendIcon = send.querySelector('svg');
      const note = document.querySelector('.composer-note');
      const rect = (element) => element.getBoundingClientRect();
      const paintedIconBounds = (icon, button) => {
        const bounds = rect(icon);
        const buttonBounds = rect(button);
        const viewBox = icon.viewBox.baseVal;
        const pathBounds = icon.getBBox();
        const strokeWidth = Number.parseFloat(getComputedStyle(icon).strokeWidth);
        return {
          width: (pathBounds.width + strokeWidth) * bounds.width / viewBox.width,
          height: (pathBounds.height + strokeWidth) * bounds.height / viewBox.height,
          centerOffsetX: bounds.left + (pathBounds.x + pathBounds.width / 2) * bounds.width / viewBox.width
            - buttonBounds.left - buttonBounds.width / 2,
          centerOffsetY: bounds.top + (pathBounds.y + pathBounds.height / 2) * bounds.height / viewBox.height
            - buttonBounds.top - buttonBounds.height / 2,
          strokeWidth,
        };
      };
      return {
        composer: bounds(composer),
        chatMain: bounds(chatMain),
        composerBottomInset: Number.parseFloat(getComputedStyle(composer).bottom),
        composerState: composer.dataset.expanded,
        composerBackgroundImage: getComputedStyle(composer).backgroundImage,
        noteDisplay: getComputedStyle(note).display,
        input: bounds(input),
        actions: bounds(document.querySelector('.composer-actions')),
        attachment: bounds(attachment),
        microphone: bounds(microphone),
        send: bounds(send),
        iconSizes: [attachmentIcon, microphoneIcon, sendIcon].map((icon) => {
          const iconBounds = rect(icon);
          return [iconBounds.width, iconBounds.height];
        }),
        paintedIconBounds: [
          paintedIconBounds(attachmentIcon, attachment),
          paintedIconBounds(microphoneIcon, microphone),
          paintedIconBounds(sendIcon, send),
        ],
        microphoneBackground: getComputedStyle(microphone).backgroundColor,
        microphoneBorder: getComputedStyle(microphone).borderTopStyle,
        sendRadius: getComputedStyle(send).borderRadius,
        sendPathFill: getComputedStyle(sendIcon.querySelector('path')).fill,
      };
    });
    expect(composerMetrics.composerBackgroundImage).toContain('linear-gradient');
    expect(composerMetrics.composerState).not.toBe('true');
    expect(composerMetrics.noteDisplay).toBe('none');
    expect(composerMetrics.composer.height).toBeGreaterThanOrEqual(100);
    expect(composerMetrics.composer.height).toBeLessThanOrEqual(130);
    expect(composerMetrics.chatMain.bottom - composerMetrics.composer.bottom)
      .toBeCloseTo(12, 0);
    expect(composerMetrics.composer.bottom).toBeLessThanOrEqual(viewport.height);
    expect(composerMetrics.composer.bottom).toBeGreaterThan(viewport.height - 100);
    expect(await page.locator('#chat-thread').evaluate((thread) => (
      Number.parseFloat(getComputedStyle(thread).paddingBottom)
    ))).toBeCloseTo(composerMetrics.composer.height + 24, 0);
    expect(composerMetrics.input.bottom).toBeLessThanOrEqual(composerMetrics.actions.top);
    expect([composerMetrics.attachment, composerMetrics.microphone, composerMetrics.send]
      .every(({ width, height }) => width === 40 && height === 40)).toBe(true);
    expect(composerMetrics.microphone.right).toBeLessThan(composerMetrics.send.left);
    expect(composerMetrics.send.left - composerMetrics.microphone.right).toBeLessThanOrEqual(12);
    expect(composerMetrics.iconSizes).toEqual([[20, 20], [20, 20], [20, 20]]);
    for (const icon of composerMetrics.paintedIconBounds) {
      expect(icon.width).toBeCloseTo(20, 0);
      expect(icon.height).toBeCloseTo(20, 0);
      expect(icon.strokeWidth).toBe(1.8);
    }
    expect(new Set(composerMetrics.paintedIconBounds.map(({ width, height }) => `${width}:${height}`)).size)
      .toBe(1);
    for (const icon of composerMetrics.paintedIconBounds) {
      expect(icon.centerOffsetX).toBeCloseTo(0, 1);
      expect(icon.centerOffsetY).toBeCloseTo(0, 1);
    }
    expect(composerMetrics.microphoneBackground).toBe('rgba(0, 0, 0, 0)');
    expect(composerMetrics.microphoneBorder).toBe('none');
    expect(composerMetrics.sendRadius).toBe('50%');
    expect(composerMetrics.sendPathFill).toBe('none');

    const screenshotPath = testInfo.outputPath(`chat-redesign-${viewport.name}-compact-collapsed.png`);
    await page.screenshot({ path: screenshotPath });
    await testInfo.attach(`chat-redesign-${viewport.name}`, {
      path: screenshotPath,
      contentType: 'image/png',
    });

    const originalContent = sessionMessages[3].text;
    const longExpand = longMessage.getByRole('button', { name: 'Show more' });
    await longExpand.evaluate((button) => {
      const thread = button.closest('.chat-thread');
      thread.scrollTop += button.getBoundingClientRect().top - thread.getBoundingClientRect().top - 105;
      thread.dispatchEvent(new Event('scroll'));
    });
    await expect(longExpand).toBeInViewport();
    const scrollBeforeExpand = await page.locator('#chat-thread').evaluate((thread) => ({
      scrollTop: thread.scrollTop,
      scrollHeight: thread.scrollHeight,
      clientHeight: thread.clientHeight,
    }));
    expect(scrollBeforeExpand.scrollTop).toBeGreaterThan(0);
    expect(scrollBeforeExpand.scrollHeight).toBeGreaterThan(scrollBeforeExpand.clientHeight);
    await longExpand.click();
    const longCollapse = longMessage.getByRole('button', { name: 'Show less' });
    await expect(longCollapse).toHaveAttribute('aria-expanded', 'true');
    await expect(longBubble).not.toHaveClass(/message-bubble-clamped/);
    await expect(longBubble).toContainText('Line 18: a measured response stays readable.');
    const scrollAfterExpand = await page.locator('#chat-thread').evaluate((thread) => ({
      scrollTop: thread.scrollTop,
      scrollHeight: thread.scrollHeight,
      clientHeight: thread.clientHeight,
    }));
    expect(scrollAfterExpand.scrollTop).toBeGreaterThan(0);
    expect(scrollAfterExpand.scrollHeight).toBeGreaterThan(scrollAfterExpand.clientHeight);
    expect(await page.evaluate(() => JSON.parse(localStorage.getItem('parmar-sessions-v1'))[0].messages[3].text))
      .toBe(originalContent);

    await longCollapse.click();
    await expect(longMessage.getByRole('button', { name: 'Show more' })).toHaveAttribute('aria-expanded', 'false');
    await expect(longBubble).toHaveClass(/message-bubble-clamped/);
    await expect(markdownBubble).toHaveClass(/message-bubble-clamped/);

    await secondLongMessage.getByRole('button', { name: 'Show more' }).click();
    await expect(secondLongMessage.getByRole('button', { name: 'Show less' })).toHaveAttribute('aria-expanded', 'true');
    await expect(secondLongBubble).not.toHaveClass(/message-bubble-clamped/);
    await expect(longBubble).toHaveClass(/message-bubble-clamped/);
    await secondLongMessage.getByRole('button', { name: 'Show less' }).click();
    await expect(secondLongBubble).toHaveClass(/message-bubble-clamped/);
    await thirdLongMessage.getByRole('button', { name: 'Show more' }).click();
    await expect(thirdLongMessage.getByRole('button', { name: 'Show less' })).toHaveAttribute('aria-expanded', 'true');
    await expect(thirdLongBubble).not.toHaveClass(/message-bubble-clamped/);
    await expect(longBubble).toHaveClass(/message-bubble-clamped/);
    await thirdLongMessage.getByRole('button', { name: 'Show less' }).click();
    await expect(thirdLongBubble).toHaveClass(/message-bubble-clamped/);

    await markdownMessage.getByRole('button', { name: 'Show more' }).click();
    await expect(markdownMessage.getByRole('button', { name: 'Show less' })).toHaveAttribute('aria-expanded', 'true');
    await expect(markdownBubble).not.toHaveClass(/message-bubble-clamped/);
    await expect(markdownBubble).toContainText('The final paragraph confirms');
    await expect(longBubble).toHaveClass(/message-bubble-clamped/);
    await markdownMessage.evaluate((message) => {
      const thread = message.closest('.chat-thread');
      thread.scrollTop += message.getBoundingClientRect().top - thread.getBoundingClientRect().top - 8;
    });
    const compactExpandedScreenshot = testInfo.outputPath(`chat-redesign-${viewport.name}-compact-expanded.png`);
    await page.screenshot({ path: compactExpandedScreenshot });
    await testInfo.attach(`chat-redesign-${viewport.name}-compact-expanded`, {
      path: compactExpandedScreenshot,
      contentType: 'image/png',
    });
    await markdownMessage.getByRole('button', { name: 'Show less' }).click();
    await expect(markdownBubble).toHaveClass(/message-bubble-clamped/);

    const input = page.locator('#chat-input');
    await input.fill('Short draft.');
    await expect(page.locator('.chat-composer')).toHaveAttribute('data-expanded', 'false');
    await expect(page.locator('.composer-note')).toBeHidden();
    await input.clear();
    const initialInputHeight = await input.evaluate((element) => element.getBoundingClientRect().height);
    await input.fill('Composer line one\nComposer line two\nComposer line three');
    const expandedInputHeight = await input.evaluate((element) => element.getBoundingClientRect().height);
    expect(expandedInputHeight).toBeGreaterThan(initialInputHeight);
    await expect(page.locator('.chat-composer')).toHaveAttribute('data-expanded', 'true');
    await expect(page.locator('.composer-note')).toBeVisible();
    const expandedComposerMetrics = await page.evaluate(() => {
      const composer = document.querySelector('.chat-composer').getBoundingClientRect();
      const inputBounds = document.querySelector('#chat-input').getBoundingClientRect();
      const noteBounds = document.querySelector('.composer-note').getBoundingClientRect();
      const actionsBounds = document.querySelector('.composer-actions').getBoundingClientRect();
      const attachmentBounds = document.querySelector('#chat-attachment-button').getBoundingClientRect();
      const microphoneBounds = document.querySelector('#chat-microphone-button').getBoundingClientRect();
      const sendBounds = document.querySelector('#chat-submit').getBoundingClientRect();
      return {
        composerTop: composer.top,
        composerBottom: composer.bottom,
        composerHeight: composer.height,
        inputHeight: inputBounds.height,
        inputBottom: inputBounds.bottom,
        inputLeft: inputBounds.left,
        inputRight: inputBounds.right,
        noteTop: noteBounds.top,
        noteBottom: noteBounds.bottom,
        actionsTop: actionsBounds.top,
        attachmentRight: attachmentBounds.right,
        microphoneLeft: microphoneBounds.left,
        microphoneRight: microphoneBounds.right,
        sendBounds: sendBounds.toJSON(),
        overflowY: getComputedStyle(document.querySelector('#chat-input')).overflowY,
      };
    });
    expect(expandedComposerMetrics.composerHeight).toBeLessThanOrEqual(200);
    expect(expandedComposerMetrics.composerBottom).toBeCloseTo(composerMetrics.composer.bottom, 0);
    expect(expandedComposerMetrics.composerTop).toBeLessThan(composerMetrics.composer.top);
    expect(await page.locator('#chat-thread').evaluate((thread) => (
      Number.parseFloat(getComputedStyle(thread).paddingBottom)
    ))).toBeCloseTo(expandedComposerMetrics.composerHeight + 24, 0);
    expect(expandedComposerMetrics.inputHeight).toBeGreaterThan(initialInputHeight);
    expect(expandedComposerMetrics.inputBottom).toBeLessThanOrEqual(expandedComposerMetrics.noteTop);
    expect(expandedComposerMetrics.noteBottom).toBeLessThanOrEqual(expandedComposerMetrics.actionsTop);
    expect(expandedComposerMetrics.microphoneRight).toBeLessThanOrEqual(expandedComposerMetrics.sendBounds.left);
    expect(expandedComposerMetrics.overflowY).toBe('auto');
    const multilineCollapsedScreenshot = testInfo.outputPath(`chat-redesign-${viewport.name}-multiline-collapsed.png`);
    await page.screenshot({ path: multilineCollapsedScreenshot });
    await testInfo.attach(`chat-redesign-${viewport.name}-multiline-collapsed`, {
      path: multilineCollapsedScreenshot,
      contentType: 'image/png',
    });

    await input.fill(Array.from({ length: 40 }, (_, index) => `Long line ${index + 1}`).join('\n'));
    const maximumInputMetrics = await input.evaluate((element) => {
      const bounds = (node) => node.getBoundingClientRect().height;
      const composer = element.closest('.chat-composer');
      return {
        height: bounds(element),
        composerHeight: bounds(composer),
        promptHeight: bounds(composer.querySelector('.chat-composer-prompt')),
        statusHeight: bounds(composer.querySelector('.chat-control-status')),
        noteHeight: bounds(composer.querySelector('.composer-note')),
        actionsHeight: bounds(composer.querySelector('.composer-actions')),
        scrollHeight: element.scrollHeight,
        clientHeight: element.clientHeight,
        valueLength: Array.from(element.value).length,
      };
    });
    expect(maximumInputMetrics.height).toBeLessThanOrEqual(140);
    expect(maximumInputMetrics.composerHeight, JSON.stringify(maximumInputMetrics)).toBeLessThanOrEqual(200);
    expect(maximumInputMetrics.scrollHeight).toBeGreaterThan(maximumInputMetrics.clientHeight);
    expect(maximumInputMetrics.valueLength).toBeGreaterThan(0);
    expect(await page.locator('.chat-composer').evaluate((composer) => (
      composer.getBoundingClientRect().bottom
    ))).toBeCloseTo(composerMetrics.composer.bottom, 0);
    await markdownMessage.getByRole('button', { name: 'Show more' }).click();
    await expect(markdownMessage.getByRole('button', { name: 'Show less' })).toHaveAttribute('aria-expanded', 'true');
    const multilineExpandedScreenshot = testInfo.outputPath(`chat-redesign-${viewport.name}-multiline-expanded.png`);
    await page.screenshot({ path: multilineExpandedScreenshot });
    await testInfo.attach(`chat-redesign-${viewport.name}-multiline-expanded`, {
      path: multilineExpandedScreenshot,
      contentType: 'image/png',
    });
  });
}

test('assistant message expansion follows rendered line boundaries and remains independent', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const cases = [5, 7, 9, 10, 15, 32].map((lineCount, index) => ({
    lineCount,
    text: Array.from({ length: lineCount }, (_, line) => `Response ${index + 1}, line ${line + 1}.`).join('\n'),
  }));
  const shortMarkdown = [
    '# A short heading',
    '',
    'A separate paragraph.',
    '',
    '- First item',
    '- Second item',
    '',
    'A final paragraph.',
  ].join('\n');
  const messages = [
    ...cases.map(({ text }) => ({ role: 'assistant', text })),
    { role: 'assistant', text: shortMarkdown },
  ];
  await page.addInitScript((storedMessages) => {
    localStorage.setItem('parmar-sessions-v1', JSON.stringify([{
      id: 'rendered-line-boundaries',
      title: 'Rendered line boundaries',
      createdAt: Date.now(),
      updatedAt: Date.now(),
      messages: storedMessages,
    }]));
  }, messages);
  await page.goto('/');
  await openChat(page);
  const historyToggle = page.locator('#chat-history-toggle');
  if (await historyToggle.getAttribute('aria-expanded') === 'false') await historyToggle.click();
  await page.locator('#chat-history-list [data-session-id="rendered-line-boundaries"]').click();

  const assistants = page.locator('#chat-thread .message.assistant');
  await expect(assistants).toHaveCount(cases.length + 1);
  for (const [index, fixture] of cases.entries()) {
    const message = assistants.nth(index);
    const expand = message.locator('.message-expand');
    if (fixture.lineCount <= 9) await expect(expand).toBeHidden();
    else {
      await expect(expand).toBeVisible();
      await expect(expand).toHaveText('Show More');
    }
  }
  await expect(assistants.nth(cases.length).locator('.message-expand')).toBeHidden();

  const fiveLineBubble = assistants.nth(0).locator('.message-bubble');
  const fiveLineExpand = assistants.nth(0).locator('.message-expand');
  await fiveLineBubble.evaluate((bubble) => {
    const replacement = Array.from({ length: 12 }, (_, line) => `Updated line ${line + 1}.`).join('\n');
    bubble.replaceChildren(window.PARMARChatMarkdown.render(replacement));
  });
  await expect(fiveLineExpand).toBeVisible();
  await fiveLineBubble.evaluate((bubble) => {
    const replacement = Array.from({ length: 5 }, (_, line) => `Restored line ${line + 1}.`).join('\n');
    bubble.replaceChildren(window.PARMARChatMarkdown.render(replacement));
  });
  await expect(fiveLineExpand).toBeHidden();

  const nineLineMessage = assistants.nth(3);
  const nineLineBubble = nineLineMessage.locator('.message-bubble');
  const nineLineExpand = nineLineMessage.locator('.message-expand');
  await nineLineExpand.click();
  await expect(nineLineExpand).toHaveText('Show Less');
  await expect(nineLineBubble).not.toHaveClass(/message-bubble-clamped/);
  await expect(assistants.nth(4).locator('.message-expand')).toHaveText('Show More');
  await nineLineExpand.click();
  await expect(nineLineExpand).toHaveText('Show More');
  await expect(nineLineBubble).toHaveClass(/message-bubble-clamped/);
  await nineLineExpand.click();
  await expect(nineLineExpand).toHaveText('Show Less');
  await nineLineExpand.click();
  await expect(nineLineExpand).toHaveText('Show More');

  const thirtyTwoLineMessage = assistants.nth(5);
  await thirtyTwoLineMessage.locator('.message-expand').click();
  await expect(thirtyTwoLineMessage.locator('.message-expand')).toHaveText('Show Less');
  await expect(nineLineBubble).toHaveClass(/message-bubble-clamped/);
});

test('assistant overflow remeasures after viewport and font changes', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const responsiveResponse = 'Responsive content '.repeat(27);
  await page.addInitScript((message) => {
    localStorage.setItem('parmar-sessions-v1', JSON.stringify([{
      id: 'responsive-clamp',
      title: 'Responsive clamp',
      createdAt: Date.now(),
      updatedAt: Date.now(),
      messages: [{ role: 'assistant', text: message }],
    }]));
  }, responsiveResponse);
  await page.goto('/');
  await openChat(page);
  await page.locator('#chat-history-toggle').click();
  await page.locator('#chat-history-list [data-session-id="responsive-clamp"]').click();

  const bubble = page.locator('#chat-thread .message.assistant .message-bubble');
  const expand = page.locator('#chat-thread .message.assistant .message-expand');
  await expect(expand).toBeVisible();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await expect(expand).toBeHidden();
  await expect(bubble).not.toHaveClass(/message-bubble-clamped/);

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(expand).toBeVisible();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await expect(expand).toBeHidden();
  await bubble.evaluate((element) => {
    element.style.fontSize = '24px';
    document.fonts.dispatchEvent(new Event('loadingdone'));
  });
  await expect(expand).toBeVisible();
  await expand.click();
  await expect(page.locator('#chat-thread .message.assistant .message-expand'))
    .toHaveText('Show Less');
  await expect(bubble).not.toHaveClass(/message-bubble-clamped/);
});

for (const viewport of [
  { width: 360, height: 800 },
  { width: 390, height: 844 },
  { width: 420, height: 844 },
  { width: 768, height: 1024 },
  { width: 1440, height: 1000 },
  { width: 1920, height: 1080 },
]) {
  test(`live Chat composer stays anchored while messages change at ${viewport.width}x${viewport.height}`, async ({ page }, testInfo) => {
    await page.setViewportSize(viewport);
    const makeLongResponse = (prefix) => Array.from({ length: 18 }, (_, index) => (
      `${prefix} line ${index + 1}.`
    )).join('\n');
    const initialMessages = [
      {
        role: 'assistant',
        text: 'Short answer, line one.\nShort answer, line two.\nShort answer, line three.',
      },
      { role: 'assistant', text: makeLongResponse('First') },
      { role: 'assistant', text: makeLongResponse('Second') },
      { role: 'assistant', text: makeLongResponse('Third') },
    ];
    await page.addInitScript((messages) => {
      localStorage.setItem('parmar-sessions-v1', JSON.stringify([{
        id: 'live-composer-anchor',
        title: 'Live composer anchor',
        createdAt: Date.now(),
        updatedAt: Date.now(),
        messages,
      }]));
    }, initialMessages);
    const sentResponse = makeLongResponse('Sent');
    await page.route('**/api/chat', (route) => route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(releasedChatResult(sentResponse)),
    }));
    await page.goto('/');
    await openChat(page);
    const historyToggle = page.locator('#chat-history-toggle');
    if (await historyToggle.getAttribute('aria-expanded') === 'false') await historyToggle.click();
    await page.locator('#chat-history-list [data-session-id="live-composer-anchor"]').click();

    const thread = page.locator('#chat-thread');
    const composer = page.locator('.chat-composer');
    const composerMetrics = () => composer.evaluate((element) => {
      const bounds = element.getBoundingClientRect();
      return { top: bounds.top, bottom: bounds.bottom, height: bounds.height };
    });
    const baseline = await composerMetrics();
    expect(baseline.bottom).toBeLessThanOrEqual(viewport.height);
    expect(baseline.bottom).toBeGreaterThan(viewport.height - 100);
    await thread.evaluate((element) => {
      element.style.scrollBehavior = 'auto';
      element.scrollTop = 0;
      element.dispatchEvent(new Event('scroll'));
    });
    await expect.poll(() => thread.evaluate((element) => element.scrollTop)).toBe(0);

    const assistantMessages = page.locator('#chat-thread .message.assistant');
    await expect(assistantMessages).toHaveCount(4);
    await expect(assistantMessages.nth(0).locator('.message-expand')).toBeHidden();
    for (let index = 1; index < 4; index += 1) {
      const message = assistantMessages.nth(index);
      const bubble = message.locator('.message-bubble');
      const expand = message.locator('.message-expand');
      await expect(expand).toHaveText('Show More');
      await expect(expand).toBeVisible();
      const positionControlForClick = () => expand.evaluate((button) => {
        const element = button.closest('.chat-thread');
        element.scrollTop += button.getBoundingClientRect().top
          - element.getBoundingClientRect().top - 105;
        element.dispatchEvent(new Event('scroll'));
      });
      await positionControlForClick();
      await expect(expand).toBeInViewport();
      await expand.click();
      await expect(expand).toHaveText('Show Less');
      await expect(bubble).not.toHaveClass(/message-bubble-clamped/);
      await expect(bubble).toContainText(`${index === 1 ? 'First' : index === 2 ? 'Second' : 'Third'} line 18`);
      await expect.poll(() => thread.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
      await expect.poll(() => thread.evaluate((element) => (
        element.scrollHeight > element.clientHeight
      ))).toBe(true);
      await expect.poll(async () => (await composerMetrics()).bottom).toBeCloseTo(baseline.bottom, 0);
      await positionControlForClick();
      await expand.click();
      await expect(expand).toHaveText('Show More');
      await expect(bubble).toHaveClass(/message-bubble-clamped/);
      await expect.poll(() => thread.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
      await expect.poll(() => thread.evaluate((element) => (
        element.scrollHeight > element.clientHeight
      ))).toBe(true);
      await expect.poll(async () => (await composerMetrics()).bottom).toBeCloseTo(baseline.bottom, 0);
    }

    await thread.evaluate((element) => {
      element.scrollTop = 0;
      element.dispatchEvent(new Event('scroll'));
    });
    const compactScreenshot = testInfo.outputPath(`chat-live-${viewport.width}x${viewport.height}-compact-collapsed.png`);
    await page.screenshot({ path: compactScreenshot });
    await testInfo.attach(`chat-live-${viewport.width}x${viewport.height}-compact-collapsed`, {
      path: compactScreenshot,
      contentType: 'image/png',
    });

    const firstExpand = assistantMessages.nth(1).locator('.message-expand');
    await firstExpand.evaluate((button) => button.click());
    await expect(firstExpand).toHaveText('Show Less');
    await firstExpand.evaluate((button) => {
      const thread = button.closest('.chat-thread');
      const composerTop = document.querySelector('.chat-composer').getBoundingClientRect().top - 8;
      const buttonBounds = button.getBoundingClientRect();
      if (buttonBounds.bottom > composerTop) thread.scrollTop += buttonBounds.bottom - composerTop;
      thread.dispatchEvent(new Event('scroll'));
    });
    await expect.poll(async () => (await composerMetrics()).bottom).toBeCloseTo(baseline.bottom, 0);
    const expandedScreenshot = testInfo.outputPath(`chat-live-${viewport.width}x${viewport.height}-expanded.png`);
    await page.screenshot({ path: expandedScreenshot });
    await testInfo.attach(`chat-live-${viewport.width}x${viewport.height}-expanded`, {
      path: expandedScreenshot,
      contentType: 'image/png',
    });
    await firstExpand.click();
    await expect(firstExpand).toHaveText('Show More');

    const input = page.locator('#chat-input');
    await input.fill('Composer multiline one\nComposer multiline two\nComposer multiline three');
    await expect(composer).toHaveAttribute('data-expanded', 'true');
    const multiline = await composerMetrics();
    expect(multiline.bottom).toBeCloseTo(baseline.bottom, 0);
    expect(multiline.top).toBeLessThan(baseline.top);
    const multilineScreenshot = testInfo.outputPath(`chat-live-${viewport.width}x${viewport.height}-multiline.png`);
    await page.screenshot({ path: multilineScreenshot });
    await testInfo.attach(`chat-live-${viewport.width}x${viewport.height}-multiline`, {
      path: multilineScreenshot,
      contentType: 'image/png',
    });

    await input.fill('Send from the live Chat composer');
    await page.locator('#chat-submit').click();
    await expect(input).toHaveValue('');
    await expect(assistantMessages).toHaveCount(5);
    const sentMessage = assistantMessages.nth(4);
    const sentExpand = sentMessage.locator('.message-expand');
    await expect(sentExpand).toBeVisible();
    await expect(sentExpand).toHaveText('Show More');
    await expect.poll(async () => (await composerMetrics()).bottom).toBeCloseTo(baseline.bottom, 0);
    await sentExpand.click();
    await expect(sentExpand).toHaveText('Show Less');
    await expect(sentMessage.locator('.message-bubble')).toContainText('Sent line 18');
    await expect.poll(async () => (await composerMetrics()).bottom).toBeCloseTo(baseline.bottom, 0);
    await thread.evaluate((element) => { element.scrollTop = element.scrollHeight; });
    await expect(sentMessage.locator('.message-actions')).toBeVisible();
    const finalVisibility = await page.evaluate(() => {
      const toolbar = document.querySelector('#chat-thread .message.assistant:last-child .message-actions').getBoundingClientRect();
      const composerBounds = document.querySelector('.chat-composer').getBoundingClientRect();
      return {
        toolbarBottom: toolbar.bottom,
        composerTop: composerBounds.top,
        pageWidth: document.documentElement.scrollWidth,
        pageHeight: document.documentElement.scrollHeight,
      };
    });
    expect(finalVisibility.toolbarBottom).toBeLessThanOrEqual(finalVisibility.composerTop);
    expect(finalVisibility.pageWidth).toBeLessThanOrEqual(viewport.width);
    expect(finalVisibility.pageHeight).toBeLessThanOrEqual(viewport.height + 1);
    await expect.poll(async () => (await composerMetrics()).bottom).toBeCloseTo(baseline.bottom, 0);
  });
}

for (const viewport of [
  { width: 360, height: 800 },
  { width: 390, height: 844 },
  { width: 420, height: 844 },
  { width: 768, height: 1024 },
  { width: 1440, height: 1000 },
  { width: 1920, height: 1080 },
]) {
  test(`empty-to-ten-message Chat keeps the composer anchored at ${viewport.width}x${viewport.height}`, async ({ page }) => {
    await page.setViewportSize(viewport);
    const response = Array.from({ length: 18 }, (_, index) => `Server response line ${index + 1}.`).join('\n');
    let responseCount = 0;
    await page.route('**/api/chat', (route) => {
      responseCount += 1;
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(releasedChatResult(response)),
      });
    });
    await page.goto('/');
    await openChat(page);

    const thread = page.locator('#chat-thread');
    const composer = page.locator('.chat-composer');
    const composerPosition = () => composer.evaluate((element) => {
      const bounds = element.getBoundingClientRect();
      const mainBounds = element.closest('.chat-main').getBoundingClientRect();
      return { top: bounds.top, bottom: bounds.bottom, parentBottom: mainBounds.bottom };
    });
    const assertAnchored = async (baseline) => {
      const current = await composerPosition();
      expect(current.bottom).toBeCloseTo(baseline.bottom, 0);
      expect(current.bottom).toBeGreaterThan(viewport.height - 100);
      expect(current.parentBottom - current.bottom).toBeCloseTo(12, 0);
    };

    await expect(thread.locator('.chat-empty-state')).toBeVisible();
    const baseline = await composerPosition();
    await assertAnchored(baseline);
    await expect.poll(() => thread.evaluate((element) => (
      Number.parseFloat(getComputedStyle(element).paddingBottom)
    ))).toBeCloseTo(await composer.evaluate((element) => element.offsetHeight + 24), 0);

    const input = page.locator('#chat-input');
    for (let index = 1; index <= 5; index += 1) {
      await input.fill(`Request ${index}`);
      await page.locator('#chat-submit').click();
      await expect(thread.locator('.message')).toHaveCount(index * 2);
      await expect.poll(() => page.locator('#chat-thread .message.assistant').nth(index - 1)
        .locator('.message-expand').textContent()).toBe('Show More');
      await assertAnchored(baseline);
    }
    expect(responseCount).toBe(5);

    await thread.evaluate((element) => {
      element.scrollTop = 0;
      element.dispatchEvent(new Event('scroll'));
    });
    const firstExpand = page.locator('#chat-thread .message.assistant').first().locator('.message-expand');
    await firstExpand.evaluate((button) => {
      const element = button.closest('.chat-thread');
      element.scrollTop += button.getBoundingClientRect().top
        - element.getBoundingClientRect().top - 105;
      element.dispatchEvent(new Event('scroll'));
    });
    await expect(firstExpand).toBeInViewport();
    await expect.poll(() => thread.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
    await expect.poll(() => thread.evaluate((element) => (
      element.scrollHeight > element.clientHeight
    ))).toBe(true);
    await firstExpand.click();
    await expect(firstExpand).toHaveText('Show Less');
    await expect(page.locator('#chat-thread .message.assistant').first().locator('.message-bubble'))
      .toContainText('Server response line 18.');
    await expect.poll(() => thread.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
    await expect.poll(() => thread.evaluate((element) => (
      element.scrollHeight > element.clientHeight
    ))).toBe(true);
    await assertAnchored(baseline);

    await thread.evaluate((element) => { element.scrollTop = element.scrollHeight; });
    const lastToolbar = page.locator('#chat-thread .message.assistant').last().locator('.message-actions');
    await expect(lastToolbar).toBeVisible();
    const toolbarBottom = await lastToolbar.evaluate((element) => element.getBoundingClientRect().bottom);
    expect(toolbarBottom).toBeLessThanOrEqual((await composerPosition()).top);

    await input.fill(Array.from({ length: 40 }, (_, index) => `Draft line ${index + 1}`).join('\n'));
    const maxComposer = await composerPosition();
    expect(maxComposer.bottom).toBeCloseTo(baseline.bottom, 0);
    expect(maxComposer.top).toBeLessThan(baseline.top);
    expect(await input.evaluate((element) => element.scrollHeight))
      .toBeGreaterThan(await input.evaluate((element) => element.clientHeight));
    await assertAnchored(baseline);
  });
}

test('jump-to-latest appears after scrolling and hides after returning to latest', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.addInitScript(() => {
    localStorage.setItem('parmar-sessions-v1', JSON.stringify([{
      id: 'jump-chat',
      title: 'Jump history',
      createdAt: Date.now(),
      updatedAt: Date.now(),
      messages: Array.from({ length: 40 }, (_, index) => ({
        role: index % 2 === 0 ? 'user' : 'assistant',
        text: `${index % 2 === 0 ? 'Question' : 'Answer'} ${index + 1}: ${'Detailed transcript content '.repeat(4)}`,
      })),
    }]));
  });
  await page.goto('/');
  await openChat(page);
  const historyToggle = page.locator('#chat-history-toggle');
  if (await historyToggle.getAttribute('aria-expanded') === 'false') await historyToggle.click();
  await page.locator('#chat-history-list [data-session-id="jump-chat"]').click();

  const thread = page.locator('#chat-thread');
  await thread.evaluate((element) => { element.scrollTop = 0; element.dispatchEvent(new Event('scroll')); });
  await expect(page.locator('#chat-jump-latest')).toBeVisible();
  await page.locator('#chat-jump-latest').click();
  await expect(page.locator('#chat-jump-latest')).toBeHidden();
  await expect.poll(() => thread.evaluate((element) => element.scrollHeight - element.scrollTop - element.clientHeight)).toBeLessThan(72);
});

test('chat composer grows with multiline input and stops at maximum height', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await openChat(page);
  const input = page.locator('#chat-input');
  await input.fill('Line one\nLine two\nLine three');
  const multilineHeight = await input.evaluate((element) => element.getBoundingClientRect().height);
  await input.fill(Array.from({ length: 40 }, (_, index) => `Long line ${index + 1}`).join('\n'));
  const maximumHeight = await input.evaluate((element) => element.getBoundingClientRect().height);
  expect(multilineHeight).toBeGreaterThan(44);
  expect(maximumHeight).toBeLessThanOrEqual(140);
});

test('composer prompt and controls span the surface with fixed 40px controls', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/');
  await openChat(page);

  for (const viewport of [
    { width: 360, height: 800 },
    { width: 390, height: 844 },
    { width: 420, height: 900 },
    { width: 768, height: 1024 },
    { width: 1024, height: 768 },
    { width: 1440, height: 1000 },
    { width: 1920, height: 1080 },
  ]) {
    await page.setViewportSize(viewport);

    const composer = page.locator('#section-chat .chat-composer');
    const input = page.locator('#chat-input');
    const plus = page.locator('#chat-attachment-button');
    const microphone = page.locator('#chat-microphone-button');
    const send = page.locator('#chat-submit');
    await expect(input).toHaveAttribute('placeholder', 'Ask PARMAR anything...');
    await expect(input).toHaveCSS('text-align', 'left');
    await input.fill('Typed composer text stays left-aligned.');
    await expect(input).toHaveValue('Typed composer text stays left-aligned.');
    await expect(input).toHaveCSS('text-align', 'left');

    const [composerBox, inputBox, plusBox, microphoneBox, sendBox] = await Promise.all([
      composer.boundingBox(),
      input.boundingBox(),
      plus.boundingBox(),
      microphone.boundingBox(),
      send.boundingBox(),
    ]);
    expect(inputBox.width).toBeGreaterThan(composerBox.width - 30);
    expect(plusBox.width).toBe(40);
    expect(plusBox.height).toBe(40);
    expect(microphoneBox.width).toBe(40);
    expect(microphoneBox.height).toBe(40);
    expect(sendBox.width).toBe(40);
    expect(sendBox.height).toBe(40);
    expect(plusBox.x - composerBox.x).toBeLessThanOrEqual(12);
    expect(composerBox.x + composerBox.width - (sendBox.x + sendBox.width)).toBeLessThanOrEqual(12);
    expect(microphoneBox.x).toBeGreaterThan(plusBox.x);
    expect(sendBox.x).toBeGreaterThan(microphoneBox.x);
    expect(sendBox.x - (microphoneBox.x + microphoneBox.width)).toBeGreaterThanOrEqual(6);
    // Chromium can report a fractional 8.03125px gap from subpixel layout.
    // Allow up to 8.5px while preserving the intended compact 6–8px spacing.
    expect(sendBox.x - (microphoneBox.x + microphoneBox.width)).toBeLessThanOrEqual(8.5);
    expect(await composer.locator('.composer-actions button').evaluateAll(buttons => buttons.map(button => button.id)))
      .toEqual(['chat-attachment-button', 'chat-microphone-button', 'chat-submit']);
  }
});

test('Send becomes Stop and real fetch cancellation restores Send', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await openChat(page);

  await page.route('**/api/chat', async (route) => {
    await new Promise(() => {});
  });
  await page.locator('#chat-input').fill('Stop this response.');
  await page.locator('#chat-submit').click();
  await expect(page.locator('#chat-submit')).toHaveAttribute('aria-label', 'Stop generation');
  await expect(page.locator('#chat-submit')).toHaveAttribute('data-generation', 'active');
  await page.locator('#chat-submit').click();
  await expect(page.locator('#chat-submit')).toHaveAttribute('aria-label', 'Send message');
  await expect(page.locator('#chat-submit')).toHaveAttribute('data-generation', 'idle');
  await expect(page.locator('#chat-thread .message.user')).toHaveCount(1);
  await expect(page.locator('#chat-thread .message.assistant')).toHaveCount(0);
});

test('offline state disables sending without dropping the current draft', async ({ page, context }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await openChat(page);
  await page.locator('#chat-input').fill('Draft while offline');
  await context.setOffline(true);
  await expect(page.locator('#chat-submit')).toBeDisabled();
  await expect(page.locator('#chat-submit')).toHaveCSS('background-color', 'rgb(201, 189, 171)');
  await page.locator('#chat-input').press('Enter');
  await expect(page.locator('#chat-input')).toHaveValue('Draft while offline');
  await expect(page.locator('#chat-thread .message.user')).toHaveCount(0);
  await context.setOffline(false);
  await expect(page.locator('#chat-submit')).toBeEnabled();
});

test('authenticated Chat stays denied and never dispatches a provider request', async ({ page }) => {
  let sessionChecks = 0;
  let chatRequests = 0;
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/session') {
      sessionChecks += 1;
      await route.fulfill({
        contentType: 'application/json',
        body: JSON.stringify({
          authenticated: true,
          authentication_state: 'AUTHENTICATED',
          csrf_token: 'test-only-session-token',
          active_profile_id: null,
        }),
      });
    } else if (url.pathname === '/api/chat') {
      chatRequests += 1;
      await route.abort('failed');
    } else {
      await route.fulfill({ status: 503, contentType: 'application/json', body: '{}' });
    }
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/');
  await openChat(page);

  await expect.poll(() => sessionChecks).toBeGreaterThan(0);
  await expect(page.locator('#chat-submit')).toBeDisabled();
  await expect(page.locator('#chat-microphone-button')).toBeDisabled();
  await page.locator('#chat-input').fill('This request must stay blocked.');
  await page.locator('#chat-input').press('Enter');
  await expect(page.locator('#chat-input')).toHaveValue('This request must stay blocked.');
  expect(chatRequests).toBe(0);
});

test('composer enforces the 10,000-word limit without a visible counter', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/');
  await openChat(page);
  const input = page.locator('#chat-input');
  await input.fill(Array.from({ length: 10001 }, () => 'word').join(' '));
  await expect(input).toHaveValue(Array.from({ length: 10000 }, () => 'word').join(' '));
  await expect(page.locator('#chat-character-count')).toHaveCount(0);
});
