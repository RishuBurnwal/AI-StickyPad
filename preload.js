'use strict';
const { contextBridge, ipcRenderer } = require('electron');

const roleArg = process.argv.find((a) => a.startsWith('--sticky-role='));
const role = roleArg ? roleArg.slice('--sticky-role='.length) : '';

const SEND = {
  note: [
    'note:new', 'note:patch', 'note:save', 'note:delete',
    'stt:pick', 'timer:done', 'timer:pick',
    'resize:start', 'resize:move', 'resize:end',
  ],
  bar: [
    'note:new', 'app:toggle-hide', 'app:toggle-clickthrough', 'app:toggle-history',
    'app:toggle-ai', 'app:toggle-help', 'app:hide-bar', 'app:quit',
    'app:collapse-bar', 'app:open-dict', 'app:toggle-dict', 'app:raise-active-note', 'notes:menu',
    'timer:done', 'timer:pick',
    'bar:drag-start', 'bar:drag-move', 'bar:drag-end',
    'stt:pick', 'stt:stop', 'app:toggle-recycle',
  ],
  ai: [
    'ai:close', 'ai:prompts:delete', 'ai:prompts:save', 'ai:settings:set',
    'ai:keys:add', 'ai:keys:remove', 'stt:settings:set', 'stt:speakers:set',
  ],
  help: ['app:close-help'],
  history: [
    'history:close', 'history:clear', 'history:restore', 'history:forget',
    'history:pin', 'history:move', 'history:recycle:set',
  ],
  recycle: [
    'recycle:close', 'recycle:restore', 'recycle:forget', 'recycle:clear',
    'history:recycle:set',
  ],
};

const INVOKE = {
  note: ['note:init', 'ai:prompts:list', 'ai:run', 'note:save-as', 'stt:status', 'stt:settings:get', 'image:choose', 'image:save', 'note:audio:info'],
  bar: ['stt:settings:get'],
  ai: [
    'ai:prompts:folders', 'ai:prompts:list', 'ai:settings:get', 'ai:soul:get',
    'ai:soul:set', 'ai:keys:list', 'ai:models:fetch', 'ai:model:test',
    'ai:profiles:list', 'ai:profiles:save', 'ai:profiles:delete',
    'ai:profiles:use', 'ai:profiles:remove-key', 'ai:profiles:fetch', 'ai:profiles:test',
    'stt:settings:get', 'stt:speakers:get',
    'stt:install:status', 'stt:install', 'stt:models',
    'history:recycle:get',
  ],
  help: [],
  history: ['history:list', 'history:recycle:get'],
  recycle: ['recycle:list', 'history:recycle:get'],
};

const LISTEN = {
  note: [
    'note:saved', 'note:protected', 'note:focus-text', 'timer:set', 'timer:custom',
    'stt:state', 'stt:starting', 'stt:vad', 'stt:progress', 'stt:partial',
    'stt:chunk', 'stt:refine',
    'stt:final', 'stt:error', 'stt:stopped', 'stt:speakers-changed',
    'stt:recording-saved', 'stt:settings-changed',
  ],
  bar: ['collapsed', 'state', 'timer:set', 'timer:custom', 'stt:settings-changed'],
  ai: [
    'ai:prompts-changed', 'ai:show-page', 'ai:keys-changed',
    'stt:settings-changed', 'stt:speakers-changed',
    'stt:install-progress', 'stt:install-done', 'stt:recording-saved',
  ],
  help: [],
  history: ['history:changed', 'history:recycle-changed'],
  recycle: ['recycle:changed', 'history:recycle-changed'],
};

const sendOk = new Set(SEND[role] || []);
const invokeOk = new Set(INVOKE[role] || []);
const listenOk = new Set(LISTEN[role] || []);

contextBridge.exposeInMainWorld('api', {
  send: (channel, payload) => {
    if (!sendOk.has(channel)) return;
    ipcRenderer.send(channel, payload);
  },
  invoke: (channel, payload) => {
    if (!invokeOk.has(channel)) return Promise.reject(new Error('blocked channel'));
    return ipcRenderer.invoke(channel, payload);
  },
  on: (channel, fn) => {
    if (!listenOk.has(channel) || typeof fn !== 'function') return () => {};
    const wrapped = (_event, payload) => fn(payload);
    ipcRenderer.on(channel, wrapped);
    return () => ipcRenderer.removeListener(channel, wrapped);
  },
});
