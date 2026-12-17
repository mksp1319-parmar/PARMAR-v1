'use strict';

const net = require('node:net');

const REMOTE_BROWSING_ENABLED = false;
const MAX_ADDRESS_LENGTH = 2048;
const SEARCH_ENGINES = Object.freeze({
  duckduckgo: 'https://html.duckduckgo.com/html/?q=',
  startpage: 'https://www.startpage.com/sp/search?query=',
  ecosia: 'https://www.ecosia.org/search?q=',
  wikipedia: 'https://en.wikipedia.org/w/index.php?search=',
});
const SUPPORTED_SEARCH_ENGINES = Object.freeze([...Object.keys(SEARCH_ENGINES), 'custom']);

function validateCustomSearchUrl(template) {
  if (typeof template !== 'string') {
    return { ok: false, reason: 'Enter a custom HTTPS search URL containing {query}.' };
  }
  const trimmed = template.trim();
  if (!trimmed || trimmed.length > MAX_ADDRESS_LENGTH || !trimmed.includes('{query}')) {
    return { ok: false, reason: 'Custom search URL must be HTTPS and include {query}.' };
  }
  let probe;
  try {
    probe = new URL(trimmed.replace(/\{query\}/g, 'aether'));
  } catch {
    return { ok: false, reason: 'Custom search URL is not a valid HTTPS URL.' };
  }
  if (probe.protocol !== 'https:' || !probe.hostname || probe.username || probe.password) {
    return { ok: false, reason: 'Custom search URL must be a credential-free HTTPS URL.' };
  }
  return { ok: true, url: trimmed };
}

function validatedControlUrl(value) {
  let target;
  try {
    target = new URL(value);
  } catch {
    throw new Error('PARMAR_DESKTOP_BACKEND_URL must be a loopback HTTP(S) URL.');
  }
  const hostname = target.hostname.replace(/^\[|\]$/g, '');
  const ipVersion = net.isIP(hostname);
  const isLoopbackAddress = hostname === 'localhost'
    || (ipVersion === 4 && hostname.startsWith('127.'))
    || (ipVersion === 6 && hostname.toLowerCase() === '::1');
  if (
    !['http:', 'https:'].includes(target.protocol)
    || target.username
    || target.password
    || !isLoopbackAddress
    || target.pathname !== '/'
    || target.search
    || target.hash
  ) {
    throw new Error('PARMAR_DESKTOP_BACKEND_URL must be a loopback origin without credentials or a path.');
  }
  return target.origin;
}

function isTrustedControlUrl(value, controlUrl) {
  try {
    return new URL(value).origin === validatedControlUrl(controlUrl);
  } catch {
    return false;
  }
}

function buildSearchUrl(query, searchConfig = {}) {
  const encoded = encodeURIComponent(query);
  if (searchConfig && searchConfig.engine === 'custom') {
    const custom = validateCustomSearchUrl(searchConfig.customUrl);
    if (custom.ok) {
      return new URL(custom.url.replace(/\{query\}/g, encoded));
    }
  }
  const engineKey = searchConfig && Object.hasOwn(SEARCH_ENGINES, searchConfig.engine)
    ? searchConfig.engine
    : 'duckduckgo';
  return new URL(`${SEARCH_ENGINES[engineKey]}${encoded}`);
}

function resolveAddressInput(value, searchConfig = {}) {
  if (typeof value !== 'string') {
    return { ok: false, reason: 'Enter a web address or search query.' };
  }

  const input = value.trim();
  if (!input || input.length > MAX_ADDRESS_LENGTH) {
    return { ok: false, reason: 'The address is empty or exceeds the supported length.' };
  }

  const hasScheme = /^[a-z][a-z\d+.-]*:/i.test(input)
    && !/^[^/:\s]+:\d+(?:\/|$)/.test(input);
  const isExplicitHttpsUrl = /^https:\/\//i.test(input);
  if (hasScheme && !isExplicitHttpsUrl) {
    return { ok: false, reason: 'Only HTTPS web addresses are permitted.' };
  }

  const isSearch = !isExplicitHttpsUrl && (/\s/.test(input) || !input.includes('.'));
  let target;
  try {
    if (isSearch) {
      target = buildSearchUrl(input, searchConfig);
    } else {
      target = new URL(isExplicitHttpsUrl ? input : `https://${input}`);
    }
  } catch {
    return { ok: false, reason: 'Enter a valid HTTPS address or search query.' };
  }

  if (
    target.protocol !== 'https:'
    || !target.hostname
    || target.username
    || target.password
  ) {
    return { ok: false, reason: 'Only credential-free HTTPS addresses are permitted.' };
  }

  return { ok: true, url: target.href, kind: isSearch ? 'search' : 'url' };
}

function navigationPolicy(url) {
  let target;
  try {
    target = new URL(url);
  } catch {
    return { allowed: false, reason: 'The navigation target is invalid.' };
  }

  if (target.protocol !== 'https:' || target.username || target.password) {
    return { allowed: false, reason: 'Only credential-free HTTPS destinations are permitted.' };
  }

  if (!REMOTE_BROWSING_ENABLED) {
    return {
      allowed: false,
      reason: 'Remote browsing is disabled because this installation has no verified operating-system network boundary.',
    };
  }

  return { allowed: true };
}

module.exports = {
  MAX_ADDRESS_LENGTH,
  REMOTE_BROWSING_ENABLED,
  SEARCH_ENGINES,
  SUPPORTED_SEARCH_ENGINES,
  isTrustedControlUrl,
  navigationPolicy,
  resolveAddressInput,
  validateCustomSearchUrl,
  validatedControlUrl,
};
