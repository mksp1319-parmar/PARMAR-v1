'use strict';

const { contextBridge, ipcRenderer } = require('electron');

const TAB_ID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const PROFILE_ID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const MAX_ADDRESS_LENGTH = 2048;

function validTabId(id) {
  return typeof id === 'string' && TAB_ID_PATTERN.test(id);
}

function validProfileId(id) {
  return id === 'default' || (typeof id === 'string' && PROFILE_ID_PATTERN.test(id));
}

function validHttpsUrl(url) {
  if (typeof url !== 'string' || url.length > MAX_ADDRESS_LENGTH) return false;
  try {
    const target = new URL(url);
    return target.protocol === 'https:' && !target.username && !target.password;
  } catch {
    return false;
  }
}

function validBookmark(url, title, updatedUrl = url) {
  return validHttpsUrl(url)
    && validHttpsUrl(updatedUrl)
    && typeof title === 'string'
    && Boolean(title.trim())
    && title.length <= 300;
}

function validCustomSearchTemplate(value) {
  if (value === '') return true;
  if (typeof value !== 'string' || value.length > MAX_ADDRESS_LENGTH || !value.includes('{query}')) {
    return false;
  }
  return validHttpsUrl(value.replace(/\{query\}/g, 'aether'));
}

function validPreference(name, value) {
  if (name === 'homepage') return value === 'aether-start';
  if (name === 'startupBehavior') {
    return value === 'restore-session' || value === 'start-page';
  }
  if (name === 'defaultZoom') {
    return Number.isFinite(value) && value >= 0.5 && value <= 2;
  }
  if (name === 'appearance') return value === 'dark' || value === 'light' || value === 'system';
  if (name === 'searchEngine') {
    return ['duckduckgo', 'startpage', 'ecosia', 'wikipedia', 'custom'].includes(value);
  }
  if (name === 'customSearchUrl') return validCustomSearchTemplate(value);
  return false;
}

function invoke(channel, ...args) {
  return ipcRenderer.invoke(channel, ...args);
}

function subscribe(channel, callback) {
  if (typeof callback !== 'function') throw new TypeError('A listener function is required.');
  const listener = (_event, payload) => callback(payload);
  ipcRenderer.on(channel, listener);
  return () => ipcRenderer.removeListener(channel, listener);
}

contextBridge.exposeInMainWorld('aetherDesktop', Object.freeze({
  getStatus: () => invoke('aether:status'),
  getHistory: () => invoke('aether:history'),
  getBookmarks: () => invoke('aether:bookmarks'),
  createTab: () => invoke('aether:create-tab'),
  createPrivateTab: () => invoke('aether:create-private-tab'),
  duplicateTab: (id) => validTabId(id)
    ? invoke('aether:duplicate-tab', id)
    : Promise.resolve({ ok: false, error: 'Invalid tab.' }),
  createTabGroup: (payload) => {
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
      return Promise.resolve({ ok: false, error: 'Invalid tab group.' });
    }
    const title = typeof payload.title === 'string' ? payload.title.trim().slice(0, 60) : '';
    const color = ['gold', 'cyan', 'emerald', 'rose', 'slate'].includes(payload.color)
      ? payload.color
      : 'gold';
    if (payload.tabId !== undefined && payload.tabId !== null && !validTabId(payload.tabId)) {
      return Promise.resolve({ ok: false, error: 'Invalid tab.' });
    }
    return invoke('aether:create-tab-group', {
      title: title || 'Group',
      color,
      tabId: payload.tabId || null,
    });
  },
  renameTabGroup: (groupId, title) => validTabId(groupId)
    && typeof title === 'string'
    && Boolean(title.trim())
    && title.trim().length <= 60
    ? invoke('aether:rename-tab-group', groupId, title.trim())
    : Promise.resolve({ ok: false, error: 'Invalid tab group or title.' }),
  toggleTabGroup: (groupId) => validTabId(groupId)
    ? invoke('aether:toggle-tab-group', groupId)
    : Promise.resolve({ ok: false, error: 'Invalid tab group.' }),
  assignTabGroup: (tabId, groupId) => validTabId(tabId)
    && (groupId === null || validTabId(groupId))
    ? invoke('aether:assign-tab-group', tabId, groupId)
    : Promise.resolve({ ok: false, error: 'Invalid tab or group.' }),
  reorderTabGroups: (groupIds) => Array.isArray(groupIds)
    && groupIds.length <= 16
    && groupIds.every(validTabId)
    && new Set(groupIds).size === groupIds.length
    ? invoke('aether:reorder-tab-groups', groupIds)
    : Promise.resolve({ ok: false, error: 'Invalid tab group order.' }),
  extractReaderContent: (id) => validTabId(id)
    ? invoke('aether:extract-reader-content', id)
    : Promise.resolve({ ok: false, error: 'Invalid tab.' }),
  toggleSplitView: (secondaryTabId = null) => (
    secondaryTabId === null || validTabId(secondaryTabId)
      ? invoke('aether:toggle-split-view', secondaryTabId)
      : Promise.resolve({ ok: false, error: 'Invalid secondary tab.' })
  ),
  setSplitRatio: (ratio) => Number.isFinite(ratio) && ratio >= 0.25 && ratio <= 0.75
    ? invoke('aether:set-split-ratio', ratio)
    : Promise.resolve({ ok: false, error: 'Invalid split ratio.' }),
  setSplitTab: (tabId) => validTabId(tabId)
    ? invoke('aether:set-split-tab', tabId)
    : Promise.resolve({ ok: false, error: 'Invalid tab.' }),
  closeSplitView: (keepSide = 'left') => ['left', 'right'].includes(keepSide)
    ? invoke('aether:close-split-view', keepSide)
    : Promise.resolve({ ok: false, error: 'Invalid pane selection.' }),
  askVokki: (payload) => {
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
      return Promise.resolve({ ok: false, error: 'Invalid VOKKI request.' });
    }
    if (typeof payload.prompt !== 'string' || !payload.prompt.trim() || payload.prompt.length > 4000) {
      return Promise.resolve({ ok: false, error: 'Enter a prompt up to 4000 characters.' });
    }
    if (payload.tabId !== undefined && payload.tabId !== null && !validTabId(payload.tabId)) {
      return Promise.resolve({ ok: false, error: 'Invalid tab.' });
    }
    return invoke('aether:ask-vokki', {
      prompt: payload.prompt.trim(),
      includePageContext: Boolean(payload.includePageContext),
      tabId: payload.tabId || null,
    });
  },
  reopenClosedTab: () => invoke('aether:reopen-closed-tab'),
  home: (id) => validTabId(id)
    ? invoke('aether:home', id)
    : Promise.resolve({ ok: false, error: 'Invalid tab.' }),
  cancelDownload: (id) => validTabId(id)
    ? invoke('aether:cancel-download', id)
    : Promise.resolve({ ok: false, error: 'Invalid download.' }),
  activateTab: (id) => validTabId(id) ? invoke('aether:activate-tab', id) : Promise.resolve({ ok: false, error: 'Invalid tab.' }),
  closeTab: (id) => validTabId(id) ? invoke('aether:close-tab', id) : Promise.resolve({ ok: false, error: 'Invalid tab.' }),
  showTabManagementMenu: (id) => validTabId(id)
    ? invoke('aether:tab-management-menu', id)
    : Promise.resolve({ ok: false, error: 'Invalid tab.' }),
  reorderTabs: (ids) => Array.isArray(ids)
    && ids.length <= 16
    && ids.every(validTabId)
    && new Set(ids).size === ids.length
    ? invoke('aether:reorder-tabs', ids)
    : Promise.resolve({ ok: false, error: 'Invalid tab order.' }),
  navigate: (value, id) => typeof value === 'string'
    && value.length <= MAX_ADDRESS_LENGTH
    && validTabId(id)
    ? invoke('aether:navigate', value, id)
    : Promise.resolve({ ok: false, error: 'The address or active tab is invalid.' }),
  back: (id) => validTabId(id)
    ? invoke('aether:back', id)
    : Promise.resolve({ ok: false, error: 'The active tab changed. Try again.' }),
  forward: (id) => validTabId(id)
    ? invoke('aether:forward', id)
    : Promise.resolve({ ok: false, error: 'The active tab changed. Try again.' }),
  reload: (id) => validTabId(id)
    ? invoke('aether:reload', id)
    : Promise.resolve({ ok: false, error: 'The active tab changed. Try again.' }),
  stop: (id) => validTabId(id)
    ? invoke('aether:stop', id)
    : Promise.resolve({ ok: false, error: 'The active tab changed. Try again.' }),
  layout: (bounds) => {
    if (
      !bounds
      || typeof bounds !== 'object'
      || ['x', 'y', 'width', 'height'].some((key) => !Number.isFinite(bounds[key]))
    ) return Promise.resolve({ ok: false, error: 'Invalid browser viewport.' });
    return invoke('aether:layout', {
      x: bounds.x,
      y: bounds.y,
      width: bounds.width,
      height: bounds.height,
    });
  },
  addBookmark: (id) => validTabId(id)
    ? invoke('aether:add-bookmark', id)
    : Promise.resolve({ ok: false, error: 'Invalid tab.' }),
  updateBookmark: (url, title, updatedUrl = url) => validBookmark(url, title, updatedUrl)
    ? invoke('aether:update-bookmark', url, title, updatedUrl)
    : Promise.resolve({ ok: false, error: 'Invalid bookmark.' }),
  removeBookmark: (url) => validHttpsUrl(url)
    ? invoke('aether:remove-bookmark', url)
    : Promise.resolve({ ok: false, error: 'Invalid bookmark.' }),
  removeHistory: (url) => validHttpsUrl(url)
    ? invoke('aether:remove-history', url)
    : Promise.resolve({ ok: false, error: 'Invalid history entry.' }),
  clearHistory: () => invoke('aether:clear-history'),
  updatePreference: (name, value) => validPreference(name, value)
    ? invoke('aether:update-preference', name, value)
    : Promise.resolve({ ok: false, error: 'Invalid preference.' }),
  resetPreferences: () => invoke('aether:reset-preferences'),
  clearDownloadHistory: () => invoke('aether:clear-download-history'),
  createProfile: (name) => typeof name === 'string' && name.length <= 80
    ? invoke('aether:create-profile', name)
    : Promise.resolve({ ok: false, error: 'Invalid profile name.' }),
  selectProfile: (id) => validProfileId(id)
    ? invoke('aether:select-profile', id)
    : Promise.resolve({ ok: false, error: 'Invalid profile.' }),
  zoom: (factor, id) => Number.isFinite(factor) && factor >= 0.5 && factor <= 2
    && validTabId(id)
    ? invoke('aether:zoom', factor, id)
    : Promise.resolve({ ok: false, error: 'Zoom or active tab is invalid.' }),
  onState: (callback) => subscribe('aether:state', callback),
  onNavigationError: (callback) => subscribe('aether:navigation-error', callback),
  onFocusAddress: (callback) => subscribe('aether:focus-address', callback),
}));
