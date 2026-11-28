(function (root, factory) {
  const api = factory(root);
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.PARMARChatMarkdown = api;
})(typeof globalThis === 'object' ? globalThis : this, function (root) {
  const allowedTags = [
    'a', 'blockquote', 'br', 'code', 'del', 'em', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
    'hr', 'li', 'ol', 'p', 'pre', 's', 'strong', 'table', 'tbody', 'td', 'th', 'thead',
    'tr', 'ul',
  ];
  const sanitizerOptions = {
    ALLOWED_TAGS: allowedTags,
    ALLOWED_ATTR: ['href', 'rel', 'target'],
    FORBID_ATTR: ['style'],
    FORBID_TAGS: ['img', 'math', 'style', 'svg'],
    KEEP_CONTENT: true,
    RETURN_DOM_FRAGMENT: true,
    SANITIZE_NAMED_PROPS: true,
  };

  function safeHttpUrl(href) {
    try {
      const url = new URL(href);
      return ['http:', 'https:'].includes(url.protocol)
        && Boolean(url.hostname)
        && !url.username
        && !url.password;
    } catch (_error) {
      return false;
    }
  }

  const markdown = root.markdownit({
    html: false,
    linkify: false,
    breaks: true,
    typographer: false,
    validateLink: safeHttpUrl,
  });

  markdown.renderer.rules.link_open = (tokens, index, options, environment, renderer) => {
    tokens[index].attrSet('target', '_blank');
    tokens[index].attrSet('rel', 'noopener noreferrer');
    return renderer.renderToken(tokens, index, options);
  };
  markdown.renderer.rules.image = (tokens, index) => (
    markdown.utils.escapeHtml(tokens[index].content)
  );

  function render(markdownText, documentObject = root.document) {
    if (!documentObject || !root.DOMPurify) {
      throw new Error('Chat Markdown rendering requires the document and DOMPurify.');
    }
    const source = String(markdownText ?? '');
    const html = markdown.render(source);
    const fragment = root.DOMPurify.sanitize(html, sanitizerOptions);
    for (const anchor of fragment.querySelectorAll('a')) {
      if (!safeHttpUrl(anchor.getAttribute('href'))) {
        anchor.replaceWith(...anchor.childNodes);
        continue;
      }
      anchor.setAttribute('target', '_blank');
      anchor.setAttribute('rel', 'noopener noreferrer');
    }
    return fragment;
  }

  return { render, safeHttpUrl };
});
