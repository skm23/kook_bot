/* KOOK 机器人控制台 · 前端逻辑
   纯原生 JS：拉状态、增量拉日志、控制语音、发消息、重启/关闭。
   所有来自服务端的文本一律用 textContent 写入，避免日志里的 HTML 被执行。 */

'use strict';

const TOKEN_KEY = 'kook-console-token';

const state = {
  token: localStorage.getItem(TOKEN_KEY) || '',
  tab: 'overview',
  lastSeq: 0,
  paused: false,
  autoScroll: true,
  logLevel: '',
  keyword: '',
  status: null,
  guilds: [],
  timersStarted: false,
  pollingLogs: false,
  toastTimer: 0,
};

function el(id) {
  return document.getElementById(id);
}

/* ------------------------------------------------------------------ 请求 */

async function api(path, options = {}) {
  const init = { method: options.method || 'GET', headers: {} };
  if (options.body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(options.body);
  }
  if (state.token) {
    init.headers['X-Console-Token'] = state.token;
  }

  const response = await fetch(path, init);
  let data = null;
  try {
    data = await response.json();
  } catch (err) {
    data = null;
  }

  if (response.status === 401) {
    openAuth('令牌不正确，请重新输入');
    throw new Error('未授权');
  }
  if (!response.ok) {
    throw new Error((data && data.error) || ('HTTP ' + response.status));
  }
  return data;
}

/* ------------------------------------------------------------------ 小工具 */

function showToast(message, kind = 'info') {
  const toast = el('toast');
  toast.textContent = message;
  toast.className = 'toast is-' + kind;
  toast.hidden = false;
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => { toast.hidden = true; }, 3200);
}

function setBadge(id, text, kind) {
  const node = el(id);
  node.textContent = text;
  node.className = 'badge badge-' + kind;
}

function setBusy(button, busy, busyText) {
  if (!button.dataset.label) {
    button.dataset.label = button.textContent;
  }
  button.disabled = busy;
  button.textContent = busy ? busyText : button.dataset.label;
}

function fillSelect(select, items, placeholder) {
  const previous = select.value;
  select.innerHTML = '';
  if (!items.length) {
    const option = document.createElement('option');
    option.value = '';
    option.textContent = placeholder;
    select.appendChild(option);
    return;
  }
  for (const item of items) {
    const option = document.createElement('option');
    option.value = item.value;
    option.textContent = item.label;
    select.appendChild(option);
  }
  if (previous && items.some(item => item.value === previous)) {
    select.value = previous;
  }
}

function clockText(seconds) {
  if (!seconds) {
    return '暂无';
  }
  const date = new Date(seconds * 1000);
  return date.toLocaleTimeString('zh-CN', { hour12: false });
}

/* ------------------------------------------------------------------ 鉴权 */

function openAuth(message) {
  el('authMask').hidden = false;
  el('authError').textContent = message || '';
  setTimeout(() => el('authInput').focus(), 50);
}

function closeAuth() {
  el('authMask').hidden = true;
}

function bindAuth() {
  el('authForm').addEventListener('submit', async (event) => {
    event.preventDefault();
    const token = el('authInput').value.trim();
    if (!token) {
      el('authError').textContent = '令牌不能为空';
      return;
    }
    state.token = token;
    localStorage.setItem(TOKEN_KEY, token);
    try {
      await refreshStatus();
    } catch (err) {
      el('authError').textContent = '令牌无效，请重新输入';
      return;
    }
    closeAuth();
    startTimers();
    showToast('已连接控制台', 'ok');
  });
}

/* ------------------------------------------------------------------ 状态 */

async function refreshStatus() {
  const data = await api('/api/status');
  state.status = data;
  renderStatus(data);
}

function renderStatus(data) {
  const bot = data.bot || {};
  const process_ = data.process || {};
  const voice = data.voice || {};

  el('serverTime').textContent = '服务器时间 ' + (data.server_time || '—');
  el('uptimeText').textContent = '已运行 ' + ((data.uptime && data.uptime.text) || '—');
  setBadge('onlineBadge', bot.online ? '运行中' : '离线', bot.online ? 'ok' : 'idle');

  el('botName').textContent = bot.name || '（未获取）';
  el('botId').textContent = bot.id || '—';
  el('guildCount').textContent = String(bot.guilds ?? '—');

  el('procRss').textContent = (process_.rss_mb || 0) + ' MB';
  el('procThreads').textContent = (process_.threads || 0) + ' / ' + (process_.tasks || 0);
  el('procPid').textContent = (process_.pid || '—') + ' / ' + (process_.python || '—');

  renderVoice(voice);

  el('commandCount').textContent = String((data.commands || []).length);
  el('logCount').textContent = String((data.logs && data.logs.buffered) || 0) + ' 条';
  el('lastMessage').textContent = clockText(data.activity && data.activity.last_message_at);

  renderChips('featureChips', data.features || [], '未登记');
  renderChips('commandChips', (data.commands || []).map(name => '/' + name), '无');

  const config = data.config || {};
  el('cfgAddr').textContent = (config.web_host || '—') + ':' + (config.web_port || '—');
  el('cfgAuth').textContent = config.auth ? '已开启（WEB_TOKEN）' : '未开启（仅本机）';
  el('cfgLevel').textContent = config.log_level || '—';
  el('cfgAdmin').textContent = String(config.admin_count ?? '—') + ' 人';
  el('cfgVoice').textContent = (config.tts_engine === 'local' ? '本地 SAPI · ' : 'edge-tts · ')
    + (config.tts_voice || '—');
  el('cfgStarted').textContent = (data.activity && data.activity.console_started_at) || '—';
}

function renderChips(id, items, emptyText) {
  const box = el(id);
  box.innerHTML = '';
  if (!items.length) {
    const span = document.createElement('span');
    span.className = 'hint';
    span.textContent = emptyText;
    box.appendChild(span);
    return;
  }
  for (const item of items) {
    const chip = document.createElement('span');
    chip.className = 'chip';
    chip.textContent = item;
    box.appendChild(chip);
  }
}

function channelName(channelId) {
  for (const guild of state.guilds) {
    for (const channel of guild.channels) {
      if (channel.id === channelId) {
        return '#' + channel.name + '（' + guild.name + '）';
      }
    }
  }
  return channelId ? '#' + channelId : '—';
}

function renderVoice(voice) {
  if (!voice.available) {
    setBadge('ovVoiceBadge', voice.enabled ? '未装配' : '已关闭', 'idle');
    el('ovVoiceChannel').textContent = '—';
    el('ovVoiceVolume').textContent = '—';
    el('voiceStateText').textContent = voice.enabled ? '语音模块装配失败' : '语音播报已关闭（VOICE_ENABLED=0）';
    el('voiceMembers').innerHTML = '';
    return;
  }

  setBadge('ovVoiceBadge', voice.active ? '播报中' : '待机', voice.active ? 'ok' : 'idle');
  el('ovVoiceChannel').textContent = voice.active ? channelName(voice.channel_id) : '不在语音频道';
  el('ovVoiceVolume').textContent = voice.volume + '% / ' + (voice.members || []).length + ' 人';

  const text = voice.active
    ? '正在 ' + channelName(voice.channel_id) + ' 里监听进出，音量 ' + voice.volume + '%'
    : '未在语音频道';
  el('voiceStateText').textContent = text;

  const slider = el('volSlider');
  slider.min = String(voice.min ?? 0);
  slider.max = String(voice.max ?? 100);
  slider.step = String(voice.step ?? 5);
  if (document.activeElement !== slider) {
    slider.value = String(voice.volume);
  }
  el('volValue').textContent = voice.volume + '%';

  const cache = voice.cache || {};
  const list = el('voiceMembers');
  list.innerHTML = '';
  const members = voice.members || [];
  if (!members.length) {
    const li = document.createElement('li');
    li.className = 'hint';
    li.textContent = voice.active ? '频道里只有机器人自己' : '暂无';
    list.appendChild(li);
  }
  for (const member of members) {
    const li = document.createElement('li');
    li.textContent = member.name || member.id;
    list.appendChild(li);
  }
  if (cache.count) {
    const li = document.createElement('li');
    li.textContent = 'PCM 缓存 ' + cache.count + ' 条 / ' + cache.kb + ' KB';
    list.appendChild(li);
  }
}

/* ------------------------------------------------------------------ 日志 */

function appendLogs(items) {
  const list = el('logList');
  const fragment = document.createDocumentFragment();

  // 一行一条，内容就是 Python 控制台看到的那一行原文，不做二次排版
  for (const item of items) {
    const line = document.createElement('div');
    line.className = 'log-line';
    line.textContent = item.line || ((item.time || '') + ' | ' + (item.level || '') + ' | ' + (item.where || '') + ' | ' + (item.text || ''));
    fragment.appendChild(line);
  }

  list.appendChild(fragment);
  while (list.childElementCount > 600) {
    list.removeChild(list.firstElementChild);
  }
  if (state.autoScroll) {
    list.scrollTop = list.scrollHeight;
  }
}

function clearLogView() {
  el('logList').innerHTML = '';
  state.lastSeq = 0;
}

async function pollLogs() {
  if (state.paused || state.tab !== 'logs' || state.pollingLogs) {
    return;
  }
  state.pollingLogs = true;
  try {
    const params = new URLSearchParams();
    params.set('after', String(state.lastSeq));
    params.set('limit', '300');
    if (state.logLevel) {
      params.set('level', state.logLevel);
    }
    if (state.keyword) {
      params.set('keyword', state.keyword);
    }
    const data = await api('/api/logs?' + params.toString());
    appendLogs(data.items || []);
    state.lastSeq = data.last || 0;
    el('logHint').textContent = '缓冲 ' + data.buffered + ' 条 · 游标 ' + state.lastSeq
      + (state.paused ? ' · 已暂停' : '');
  } catch (err) {
    if (err.message !== '未授权') {
      el('logHint').textContent = '日志读取失败：' + err.message;
    }
  } finally {
    state.pollingLogs = false;
  }
}

/* ------------------------------------------------------------------ 服务器 / 频道 */

async function ensureGuilds(force) {
  if (state.guilds.length && !force) {
    return state.guilds;
  }
  const data = await api('/api/guilds' + (force ? '?refresh=1' : ''));
  state.guilds = data.guilds || [];
  fillGuildSelects();
  // 有了频道表就能把 "#<channel_id>" 换成 "#频道名"
  if (state.status) {
    renderVoice(state.status.voice || {});
  }
  return state.guilds;
}

function guildItems() {
  return state.guilds.map(guild => ({ value: guild.id, label: guild.name }));
}

function channelItems(guildId, type) {
  const guild = state.guilds.find(item => item.id === guildId);
  if (!guild) {
    return [];
  }
  return guild.channels
    .filter(channel => channel.type === type)
    .map(channel => ({ value: channel.id, label: '#' + channel.name }));
}

function fillGuildSelects() {
  const guilds = guildItems();
  for (const id of ['voiceGuild', 'msgGuild']) {
    fillSelect(el(id), guilds, '没有可用服务器');
  }
  syncChannelSelect('voice', 2);
  syncChannelSelect('msg', 1);
}

function syncChannelSelect(prefix, type) {
  const guildSelect = el(prefix + 'Guild');
  const channelSelect = el(prefix + 'Channel');
  const items = channelItems(guildSelect.value, type);
  fillSelect(channelSelect, items, type === 2 ? '没有语音频道' : '没有文字频道');
}

/* ------------------------------------------------------------------ 语音操作 */

async function joinVoice() {
  const channel = el('voiceChannel');
  if (!channel.value) {
    showToast('先选一个语音频道', 'warn');
    return;
  }
  const button = el('voiceJoinBtn');
  setBusy(button, true, '加入中…');
  try {
    await api('/api/voice/join', {
      method: 'POST',
      body: { channel_id: channel.value, guild_id: el('voiceGuild').value },
    });
    showToast('已加入语音频道', 'ok');
  } catch (err) {
    showToast('加入失败：' + err.message, 'err');
  } finally {
    setBusy(button, false, '');
    refreshStatus().catch(() => {});
  }
}

async function leaveVoice() {
  const button = el('voiceLeaveBtn');
  setBusy(button, true, '退出中…');
  try {
    await api('/api/voice/leave', { method: 'POST', body: {} });
    showToast('已退出语音频道', 'ok');
  } catch (err) {
    showToast('退出失败：' + err.message, 'err');
  } finally {
    setBusy(button, false, '');
    refreshStatus().catch(() => {});
  }
}

async function changeVolume(body) {
  try {
    const data = await api('/api/voice/volume', { method: 'POST', body });
    el('volSlider').value = String(data.volume);
    el('volValue').textContent = data.volume + '%';
  } catch (err) {
    showToast('调音量失败：' + err.message, 'err');
  }
}

async function speak() {
  const text = el('speakText').value.trim();
  if (!text) {
    showToast('先输入要播报的文字', 'warn');
    return;
  }
  const button = el('speakBtn');
  setBusy(button, true, '合成中…');
  try {
    await api('/api/voice/speak', { method: 'POST', body: { text } });
    showToast('已送去播报', 'ok');
    el('speakText').value = '';
  } catch (err) {
    showToast('播报失败：' + err.message, 'err');
  } finally {
    setBusy(button, false, '');
  }
}

/* ------------------------------------------------------------------ 发消息 */

async function sendMessage() {
  const channel = el('msgChannel');
  const content = el('msgText').value;
  if (!channel.value) {
    showToast('先选一个文字频道', 'warn');
    return;
  }
  if (!content.trim()) {
    showToast('消息内容为空', 'warn');
    return;
  }
  const button = el('msgSendBtn');
  setBusy(button, true, '发送中…');
  try {
    const data = await api('/api/message', {
      method: 'POST',
      body: { channel_id: channel.value, content },
    });
    el('msgResult').textContent = '已发送，msg_id = ' + (data.msg_id || '（未返回）');
    if (!el('msgKeep').checked) {
      el('msgText').value = '';
    }
    showToast('消息已发送', 'ok');
  } catch (err) {
    el('msgResult').textContent = '发送失败：' + err.message;
    showToast('发送失败：' + err.message, 'err');
  } finally {
    setBusy(button, false, '');
  }
}

/* ------------------------------------------------------------------ 运维 */

async function restartBot() {
  const ok = window.confirm('确认重启机器人？控制台会断开几秒。');
  if (!ok) {
    return;
  }
  try {
    await api('/api/ops/restart', { method: 'POST', body: { confirm: true } });
    showToast('正在重启，10 秒后刷新页面', 'ok');
  } catch (err) {
    showToast('重启失败：' + err.message, 'err');
  }
}

async function stopBot() {
  const ok = window.confirm('确认关闭机器人？关闭后不会自动启动。');
  if (!ok) {
    return;
  }
  try {
    await api('/api/ops/stop', { method: 'POST', body: { confirm: true } });
    showToast('正在关闭机器人', 'warn');
  } catch (err) {
    showToast('关闭失败：' + err.message, 'err');
  }
}

/* ------------------------------------------------------------------ 标签页 */

function switchTab(name) {
  state.tab = name;
  for (const button of document.querySelectorAll('.tab')) {
    button.classList.toggle('is-active', button.dataset.tab === name);
  }
  for (const panel of document.querySelectorAll('.panel')) {
    panel.hidden = panel.id !== 'panel-' + name;
  }
  if (name === 'logs') {
    pollLogs();
  }
  if (name === 'voice' || name === 'message') {
    ensureGuilds(false)
      .then(() => {
        if (state.status) {
          renderVoice(state.status.voice || {});
        }
      })
      .catch(() => {});
  }
}

/* ------------------------------------------------------------------ 事件绑定 */

function bindEvents() {
  for (const button of document.querySelectorAll('.tab')) {
    button.addEventListener('click', () => switchTab(button.dataset.tab));
  }

  el('refreshBtn').addEventListener('click', () => {
    refreshStatus()
      .then(() => ensureGuilds(true))
      .then(() => showToast('已刷新', 'ok'))
      .catch(err => showToast('刷新失败：' + err.message, 'err'));
  });

  el('logLevel').addEventListener('change', (event) => {
    state.logLevel = event.target.value;
    clearLogView();
    pollLogs();
  });

  el('logKeyword').addEventListener('input', (event) => {
    state.keyword = event.target.value.trim();
  });

  el('logKeyword').addEventListener('change', () => {
    clearLogView();
    pollLogs();
  });

  el('logAutoScroll').addEventListener('change', (event) => {
    state.autoScroll = event.target.checked;
  });

  el('logPauseBtn').addEventListener('click', () => {
    state.paused = !state.paused;
    el('logPauseBtn').textContent = state.paused ? '继续' : '暂停';
    if (!state.paused) {
      pollLogs();
    }
  });

  el('logClearBtn').addEventListener('click', () => {
    clearLogView();
    pollLogs();
  });

  el('voiceGuild').addEventListener('change', () => syncChannelSelect('voice', 2));
  el('msgGuild').addEventListener('change', () => syncChannelSelect('msg', 1));

  el('voiceJoinBtn').addEventListener('click', joinVoice);
  el('voiceLeaveBtn').addEventListener('click', leaveVoice);

  el('volSlider').addEventListener('input', (event) => {
    el('volValue').textContent = event.target.value + '%';
  });
  el('volSlider').addEventListener('change', (event) => {
    changeVolume({ value: Number(event.target.value) });
  });
  el('volMinus').addEventListener('click', () => changeVolume({ delta: -5 }));
  el('volPlus').addEventListener('click', () => changeVolume({ delta: 5 }));

  el('speakBtn').addEventListener('click', speak);

  el('msgSendBtn').addEventListener('click', sendMessage);

  el('restartBtn').addEventListener('click', restartBot);
  el('stopBtn').addEventListener('click', stopBot);
}

/* ------------------------------------------------------------------ 启动 */

function startTimers() {
  if (state.timersStarted) {
    return;
  }
  state.timersStarted = true;
  setInterval(() => {
    refreshStatus().catch(() => {});
  }, 2000);
  setInterval(pollLogs, 1200);
}

async function main() {
  bindEvents();
  bindAuth();

  try {
    await refreshStatus();
    closeAuth();
    startTimers();
    ensureGuilds(false).catch(() => {});
  } catch (err) {
    if (err.message !== '未授权') {
      el('serverTime').textContent = '连接失败：' + err.message;
      setBadge('onlineBadge', '未连接', 'err');
    }
  }
}

main();
