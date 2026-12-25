/* ================================================================== */
/* Vector AI front end                                                 */
/* ================================================================== */
const $ = id => document.getElementById(id);

/* Always send the session cookie so the server can see who is signed in. */
async function credFetch(url, opts){
  const o = (opts || {});
  return fetch(url, Object.assign({ credentials: 'include' }, o));
}


const input     = $('input');
const sendBtn   = $('send');
const messagesEl= $('messages');
const hero      = $('hero');
const scroller  = $('scroller');
const sidebar   = $('sidebar');
const threadsEl = $('threads');
const toastEl   = $('toast');

const LS = {
  chats: 'vector.chats.v1',
  mem:   'vector.memory.v1',
  proj:  'vector.projects.v1',
  notes: 'vector.notes.v1'
};

const STYLE = 'Reply in friendly, plain language with a few emojis. ' +
              'Use code blocks for any code or file content, with the language right after the opening backticks. ' +
              'Give complete answers and never cut them short. ' +
              'Explain it simply, like you are talking to a 12 year old. ' +
              'Do not start every reply with the same greeting. Greet only on the very first message of a chat, ' +
              'and change the wording each time. On later messages go straight to the answer.';

const FILE_RULE = '\n\n[When you create files: give each file as its own code block. The first line after the opening backticks must be language:filename, for example ```html:index.html on one line, then the complete file content, then the closing backticks. Write one short sentence before the files. Do not describe a picture unless the person asked for one.]';

function isFileRequest(text){
  const t = text || '';
  if (wantsImageFromText(t, [])) return false;
  if (/\bfiles?\b/i.test(t)) return true;
  return /\b(create|make|write|generate|build|save|update|edit)\b/i.test(t) &&
         /\b(files?|documents?|scripts?|code|games?|websites?|web ?pages?|pages?|apps?|projects?|repos?|repository|components?|functions?)\b/i.test(t);
}

function downloadText(name, content){
  const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = name; document.body.appendChild(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(url); a.remove(); }, 1000);
  toast('Downloaded ' + name);
}

function attachFileCards(bodyEl, answer){
  const files = [];
  const re = /```([A-Za-z0-9+#.-]*):([^\n`]+)\n([\s\S]*?)```/g;
  let m;
  while ((m = re.exec(String(answer))) !== null){ files.push({ name: m[2].trim(), content: m[3] }); }
  if (!files.length) return;
  const box = document.createElement('div');
  box.className = 'file-cards';
  files.forEach(f => {
    const card = document.createElement('div');
    card.className = 'file-card';
    const name = document.createElement('div');
    name.className = 'file-name';
    name.textContent = f.name;
    const dl = document.createElement('button');
    dl.type = 'button'; dl.className = 'set-btn'; dl.textContent = 'Download';
    dl.onclick = () => downloadText(f.name, f.content);
    card.append(name, dl);
    if (me && authProviders.github && ghStore && ghStore.repo){
      const up = document.createElement('button');
      up.type = 'button'; up.className = 'set-btn'; up.textContent = 'Save to GitHub';
      up.onclick = () => uploadToRepo(f.name, f.content);
      card.append(up);
    }
    box.appendChild(card);
  });
  bodyEl.appendChild(box);
}

function uploadToRepo(path, content){
  if (!(me && authProviders.github)){ toast('Connect GitHub first'); return Promise.resolve(); }
  if (!(ghStore && ghStore.repo)){ toast('Choose a GitHub repo first'); return Promise.resolve(); }
  const base64 = btoa(unescape(encodeURIComponent(content)));
  toast('Uploading ' + path + '…');
  return credFetch('/api/github/upload', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ repo: ghStore.repo, path: path, content_base64: base64, message: 'Add ' + path + ' from Vector AI' })
  }).then(r => r.json().catch(() => null).then(result => {
    if (!result || result.status !== 'success'){
      throw new Error((result && (result.message || (result.detail && result.detail.message))) || 'GitHub rejected the upload.');
    }
    toast('Saved ' + path + ' to GitHub ✅');
  })).catch(err => toast('Upload failed: ' + (err.message || 'unknown error')));
}

let busy = false;
let mode = 'chat';
let provider = 'groq';
let providerList = [];

let turns = [];
let activeId = null;
let chats = [];

let memory = { name: '', age: '', about: '', preferences: '' };
function greetWho(){ const n = String(memory.name || '').trim(); return n ? 'Hey ' + n + ',' : 'Hey there,'; }
let notes = [];
let projects = [];
let activeProject = null;
let attachments = [];

let me = null;
let authProviders = { github: false, google: false };

/* ------------------------------------------------------------------ */
/* helpers                                                             */
/* ------------------------------------------------------------------ */
function toast(msg){
  toastEl.textContent = msg;
  toastEl.classList.add('show');
  clearTimeout(toastEl._t);
  toastEl._t = setTimeout(() => toastEl.classList.remove('show'), 2400);
}
function uid(){ return Date.now().toString(36) + Math.random().toString(36).slice(2, 7); }
function escapeHtml(s){
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}
function escapeJs(s){
  if (s == null) return '';
  s = String(s);
  s = s.replace(new RegExp(String.fromCharCode(92,92), 'g'), String.fromCharCode(92,92,92,92));
  s = s.replace(new RegExp(String.fromCharCode(39), 'g'), String.fromCharCode(92,39));
  return s;
}
function escapeAttr(s){
  return escapeHtml(s).replace(/"/g,'&quot;');
}
function readLS(key, fallback){
  try { const v = localStorage.getItem(key); return v ? JSON.parse(v) : fallback; }
  catch (e) { return fallback; }
}
function writeLS(key, value){
  try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) {}
}

function plainRender(text){
  let t = String(text == null ? '' : text);
  t = t.replace(/```[a-zA-Z0-9+#-]*\n?/g, '').replace(/```/g, '');
  t = t.replace(/\*\*([^*]+)\*\*/g, '$1').replace(/\*([^*\n]+)\*/g, '$1');
  t = t.replace(/__([^_]+)__/g, '$1');
  t = t.replace(/`([^`]+)`/g, '$1');
  t = t.replace(/^#{1,6}\s*/gm, '');
  t = t.replace(/^\s*[-*+]\s+/gm, '• ');
  t = t.replace(/\n{3,}/g, '\n\n').trim();
  return escapeHtml(t).replace(/\n/g, '<br>');
}

/* ------------------------------------------------------------------ */
/* composer                                                            */
/* ------------------------------------------------------------------ */
function autogrow(){
  input.style.height = 'auto';
  input.style.height = Math.min(input.scrollHeight, 220) + 'px';
  sendBtn.classList.toggle('ready', input.value.trim().length > 0 && !busy);
  sendBtn.disabled = !input.value.trim() || busy;
}

input.addEventListener('input', autogrow);
input.addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey){ e.preventDefault(); send(); }
});

function useChip(el){
  input.value = el.textContent;
  autogrow();
  input.focus();
}

function toggleSidebar(){
  sidebar.classList.toggle('hidden');
  syncSide();
}

/* ------------------------------------------------------------------ */
/* modes                                                               */
/* ------------------------------------------------------------------ */
const MODES = ['chat','code','debug','review','diagram','image'];

function labelFor(m){
  return { chat:'Agent', code:'Code', debug:'Debug', review:'Review', diagram:'Diagram', image:'Image' }[m] || 'Agent';
}
function setGreeting(m){
  const greetings = {
    chat:    [greetWho(), 'how are things going?', 'Ask anything, paste an error, or drop a file. Vector works through code, debugging and engineering problems with you.'],
    code:    [greetWho(), 'what should we build today?', 'Describe what you want and Vector will help you build it step by step.'],
    debug:   [greetWho(), 'what looks broken?', 'Paste the error or the stack trace and we will work out why it happens.'],
    review:  [greetWho(), 'what should I look at?', 'Paste your code and Vector will look for bugs, slow parts and easy wins.'],
    diagram: [greetWho(), 'what should we map out?', 'Describe the system and Vector will sketch how the pieces fit together.'],
    image:   [greetWho(), 'what picture should I make?', 'Describe a picture and Vector will generate it for you.']
  };
  const copy = greetings[m] || [greetWho(), 'what can I help with?', 'Ask Vector anything, and I will help you out.'];

  $('heroTitle').innerHTML = escapeHtml(copy[0]) + '<span>' + escapeHtml(copy[1]) + '</span>';
  $('heroSub').textContent = copy[2];

  const ph = {
    chat:'Ask Vector anything', code:'Describe what to build', debug:'Paste the error or stack trace',
    review:'Paste the code to review', diagram:'Describe the system', image:'Describe the picture'
  }[m];
  input.placeholder = ph || 'Ask Vector anything';
}
function cycleMode(){
  const at = MODES.indexOf(mode);
  mode = MODES[(at + 1) % MODES.length];
  $('modeLabel').textContent = labelFor(mode);
  setGreeting(mode);
  input.focus();
}

/* ------------------------------------------------------------------ */
/* chats                                                               */
/* ------------------------------------------------------------------ */
function loadState(){
  chats    = readLS(LS.chats, []);
  notes    = readLS(LS.notes, []);
  projects = readLS(LS.proj, []);
  const saved = readLS(LS.mem, null);
  if (saved && typeof saved === 'object') memory = Object.assign({}, memory, saved);
  paintMemoryBadge();
  renderChats();
}

function persistChats(){
  writeLS(LS.chats, chats.slice(0, 60));
}

function activeChat(){ return chats.find(c => c.id === activeId) || null; }

function ensureChat(firstText){
  const existing = activeChat();
  if (existing) return existing;
  const chat = {
    id: uid(),
    title: (firstText || 'New chat').slice(0, 52),
    messages: [],
    createdAt: Date.now(),
    updatedAt: Date.now(),
    projectId: activeProject ? activeProject.id : null
  };
  chats.unshift(chat);
  activeId = chat.id;
  return chat;
}

function syncChat(){
  const chat = activeChat();
  if (!chat) return;
  chat.messages = turns.slice();
  chat.updatedAt = Date.now();
  if (!chat.title || chat.title === 'New chat') {
    const firstUser = turns.find(t => t.role === 'user');
    if (firstUser) chat.title = String(firstUser.content).slice(0, 52);
  }
  persistChats();
  renderChats();
}

function newChat(){
  activeId = null;
  turns = [];
  messagesEl.innerHTML = '';
  messagesEl.style.display = 'none';
  hero.style.display = 'flex';
  const chips = $('suggestions');
  if (chips) chips.style.display = 'flex';
  input.value = '';
  autogrow();
  scroller.scrollTop = 0;
  closeDrawer();
  renderChats();
}

function goHome(){
  newChat();
  closeSidebarOnMobile();
}

function openChat(id){
  const chat = chats.find(c => c.id === id);
  if (!chat) return;
  activeId = chat.id;
  turns = (chat.messages || []).slice();
  if (chat.projectId){
    const p = projects.find(x => x.id === chat.projectId);
    if (p) activeProject = p;
  }
  paintProject();
  paintThread();
  renderChats();
  closeDrawer();
  closeSidebarOnMobile();
}

function groupFor(ts){
  const now = new Date();
  const d = new Date(ts || Date.now());
  const day = 86400000;
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  if (d.getTime() >= startToday) return 'Today';
  if (d.getTime() >= startToday - day) return 'Yesterday';
  if (d.getTime() >= startToday - 7 * day) return 'Previous 7 days';
  return 'Older';
}

function renderChats(){
  const q = ($('searchInput').value || '').trim().toLowerCase();
  const list = chats.filter(c => {
    if (!q) return true;
    const hay = (c.title + ' ' + (c.messages || []).map(m => m.content).join(' ')).toLowerCase();
    return hay.indexOf(q) > -1;
  });

  threadsEl.innerHTML = '';

  if (!list.length){
    const note = document.createElement('div');
    note.className = 'empty-note';
    note.textContent = q ? 'No chats match that.' : 'Your chats appear here. Tap New chat to start one.';
    threadsEl.appendChild(note);
    return;
  }

  const order = ['Today','Yesterday','Previous 7 days','Older'];
  const groups = {};
  list.forEach(c => {
    const key = groupFor(c.updatedAt || c.createdAt);
    (groups[key] = groups[key] || []).push(c);
  });

  order.forEach(name => {
    if (!groups[name]) return;
    const label = document.createElement('div');
    label.className = 'group-label';
    label.textContent = name;
    threadsEl.appendChild(label);

    groups[name].forEach(c => {
      const b = document.createElement('button');
      b.className = 'thread' + (c.id === activeId ? ' active' : '');
      b.textContent = c.title || 'New chat';
      b.onclick = () => openChat(c.id);
      threadsEl.appendChild(b);
    });
  });
}

function toggleSearch(){
  const box = $('searchBox');
  box.classList.toggle('open');
  if (box.classList.contains('open')) $('searchInput').focus();
  else { $('searchInput').value = ''; renderChats(); }
}

/* ------------------------------------------------------------------ */
/* thread painting                                                     */
/* ------------------------------------------------------------------ */
function addUser(text){
  const el = document.createElement('div');
  el.className = 'msg user';
  el.innerHTML =
    '<div class="head user-head"><div class="ai-name" style="color:var(--text-dim)">You</div></div>' +
    '<div class="body user-body"></div>';
  messagesEl.appendChild(el);
  el.querySelector('.user-body').innerHTML = plainRender(text);
  scrollBottom();
}

function addAI(){
  const el = document.createElement('div');
  el.className = 'msg ai';
  el.innerHTML =
    '<div class="head"><div class="ai-mark">V</div><div class="ai-name">Vector</div></div>' +
    '<div class="body"><span class="caret"></span></div>';
  messagesEl.appendChild(el);
  scrollBottom();
  return el.querySelector('.body');
}

function scrollBottom(){
  requestAnimationFrame(() => { scroller.scrollTop = scroller.scrollHeight; });
}

/* ------------------------------------------------------------------ */
/* buttons at the end of every reply                                   */
/* ------------------------------------------------------------------ */
const FOLLOW_UPS = [
  'Explain that simpler 🙏',
  'Give me a short example 💡',
  'What should I do next? 🚀'
];

function answerText(index){
  const found = index >= 0
    ? turns[index]
    : turns.slice().reverse().find(m => m.role === 'assistant');
  return found && found.role === 'assistant' ? String(found.content || '') : '';
}

function copyAnswer(index){
  const text = answerText(index);
  if (!text){ toast('Nothing to copy yet'); return; }
  if (navigator.clipboard && navigator.clipboard.writeText){
    navigator.clipboard.writeText(text)
      .then(() => toast('Answer copied ✅'))
      .catch(() => toast('Copying is blocked in this browser'));
  } else {
    toast('Copying is not available in this browser');
  }
}

function saveAnswer(index){
  const text = answerText(index);
  if (!text){ toast('Nothing to save yet'); return; }
  notes.unshift('Vector said: ' + text.replace(/\s+/g, ' ').slice(0, 130));
  notes = notes.slice(0, 20);
  writeLS(LS.notes, notes);
  paintMemoryBadge();
  toast('Saved to memory');
}

function rateAnswer(index, good){
  const store = readLS('vector.feedback.v1', []);
  store.unshift({ at: Date.now(), good: !!good, text: answerText(index).slice(0, 400) });
  writeLS('vector.feedback.v1', store.slice(0, 200));
  toast(good ? 'Noted — more like this 👍' : 'Noted — I will try better 👎');
}

function saveCodeToRepo(index){
  if (!(me && authProviders.github)){ toast('Connect GitHub first'); return; }
  if (!(ghStore && ghStore.repo)){ toast('Choose a GitHub repo first'); return; }
  const text = answerText(index);
  const blocks = [...text.matchAll(/```([\w+-]*)\n([\s\S]*?)```/g)];
  if (!blocks.length){ toast('No code in this answer'); return; }
  const block = blocks[blocks.length - 1];
  const extMap = { html: 'html', javascript: 'js', js: 'js', python: 'py', py: 'py', css: 'css', json: 'json', typescript: 'ts', java: 'java', text: 'txt' };
  const ext = extMap[(block[1] || 'text').toLowerCase()] || 'txt';
  const name = window.prompt('File name to save in ' + ghStore.repo, 'game.' + ext);
  if (!name || !name.trim()) return;
  const path = name.trim();
  const content = block[2];
  const base64 = btoa(unescape(encodeURIComponent(content)));
  toast('Uploading ' + path + '…');
  credFetch('/api/github/upload', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ repo: ghStore.repo, path, content_base64: base64, message: 'Add ' + path + ' from Vector AI' })
  }).then(r => r.json().catch(() => null).then(result => {
    if (!result || result.status !== 'success') {
      throw new Error((result && (result.message || (result.detail && result.detail.message))) || 'GitHub rejected the upload.');
    }
    toast('Saved ' + path + ' to GitHub ✅');
  })).catch(err => toast('Upload failed: ' + (err.message || 'unknown error')));
}

function readAloud(index){
  const text = answerText(index);
  if (!text){ toast('Nothing to read yet'); return; }
  if (!('speechSynthesis' in window)){ toast('This browser cannot speak text'); return; }
  try {
    if (speechSynthesis.speaking){ speechSynthesis.cancel(); toast('Stopped reading'); return; }
    const clean = String(text).replace(/[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/gu, '').replace(/[•*#`]/g, '').slice(0, 2000);
    const u = new SpeechSynthesisUtterance(clean);
    const orion = speechSynthesis.getVoices().find(v => /orion/i.test(v.name));
    if (orion) u.voice = orion;
    u.rate = 1.02;
    u.onend = () => toast('Finished reading');
    speechSynthesis.speak(u);
    toast('Reading aloud 🔊');
  } catch (e) { toast('Reading aloud is blocked in this browser'); }
}

function shareAnswer(index){
  const text = answerText(index);
  if (!text){ toast('Nothing to share yet'); return; }
  const full = text + '\n— from Vector AI';
  if (navigator.share){ navigator.share({ title: 'Vector AI', text: full }).catch(() => copyText(full)); return; }
  copyText(full);
}

function branchChat(index){
  const upto = index >= 0 ? turns.slice(0, index + 1) : turns.slice();
  if (!upto.length){ toast('Nothing to branch yet'); return; }
  const source = activeChat();
  const firstUser = upto.find(t => t.role === 'user');
  const chat = {
    id: uid(),
    title: 'Branch · ' + String((firstUser && firstUser.content) || 'chat').slice(0, 44),
    messages: upto.map(m => ({ role: m.role, content: m.content })),
    createdAt: Date.now(),
    updatedAt: Date.now(),
    projectId: source ? source.projectId : null
  };
  chats.unshift(chat);
  persistChats();
  activeId = chat.id;
  turns = chat.messages.slice();
  paintThread();
  renderChats();
  closeDrawer();
  closeSidebarOnMobile();
  toast('Branched into a new chat 🌿');
}

function copyText(text){
  if (navigator.clipboard && navigator.clipboard.writeText){
    navigator.clipboard.writeText(text)
      .then(() => toast('Copied — paste it anywhere ✅'))
      .catch(() => toast('Copying is blocked in this browser'));
  } else { toast('Copying is not available in this browser'); }
}

function sendText(text){
  input.value = String(text == null ? '' : text);
  autogrow();
  send();
}

function retryAt(index){
  if (busy){ toast('One moment, still answering…'); return; }
  let at = index >= 0 ? index - 1 : turns.length - 1;
  while (at >= 0 && turns[at].role !== 'user') at--;
  if (at < 0){ toast('Nothing to try again'); return; }
  const said = String(turns[at].content || '');
  turns.splice(at, turns.length - at);
  paintThread();
  syncChat();
  sendText(said);
}

const ICONS = {
  copy: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M15 5.5H6.5A1.5 1.5 0 0 0 5 7v8.5"/></svg>',
  up: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M7 20V9l4-6 1.7.9a3 3 0 0 1 1.5 3.4L13.5 9H19a2 2 0 0 1 2 2.4l-1.2 6.6A2 2 0 0 1 17.8 20H7Z"/><path d="M7 9.5H4V20h3"/></svg>',
  down: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M7 4v11l4 6 1.7-.9a3 3 0 0 0 1.5-3.4L13.5 15H19a2 2 0 0 0 2-2.4l-1.2-6.6A2 2 0 0 0 17.8 4H7Z"/><path d="M7 14.5H4V4h3"/></svg>',
  cont: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h12"/><path d="m13 6 6 6-6 6"/></svg>',
  repo: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 16V4"/><path d="m7 9 5-5 5 5"/><path d="M5 20h14"/></svg>',
  speak: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 9.5v5h3l5 4V5.5l-5 4H4Z"/><path d="M16.5 9a4.2 4.2 0 0 1 0 6"/><path d="M19 6.5a7.8 7.8 0 0 1 0 11"/></svg>',
  share: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="8" r="1.6" fill="currentColor"/><circle cx="18" cy="12.5" r="1.6" fill="currentColor"/><path d="M2 12s3-4 8-4 8 4 8 4-3 4-8 4-8-4-8-4Z"/></svg>',
  retry: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M20 12a8 8 0 1 1-2.6-5.9"/><path d="M20 4v4.5h-4.5"/></svg>',
  branch: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="7" cy="5" r="2.2"/><circle cx="7" cy="19" r="2.2"/><circle cx="17" cy="9" r="2.2"/><path d="M7 7.2v9.6"/><path d="M17 11.2c0 4.2-4 3.4-6.5 4.6"/></svg>'
};

function attachActions(msgEl, index){
  if (!msgEl) return;
  const old = msgEl.querySelector('.msg-actions');
  if (old) old.remove();
  const oldFollow = msgEl.querySelector('.followups');
  if (oldFollow) oldFollow.remove();

  const row = document.createElement('div');
  row.className = 'msg-actions';

  const spec = [
    { icon: 'copy', title: 'Copy answer', run: () => copyAnswer(index) },
    { icon: 'up', title: 'Good answer', run: () => rateAnswer(index, true) },
    { icon: 'down', title: 'Bad answer', run: () => rateAnswer(index, false) },
    { icon: 'speak', title: 'Read aloud', run: () => readAloud(index) },
    { icon: 'share', title: 'Share answer', run: () => shareAnswer(index) },
    { sep: true },
    { icon: 'retry', title: 'Try again', run: () => retryAt(index) },
    { icon: 'branch', title: 'Branch into a new chat', run: () => branchChat(index) },
    { icon: 'cont', title: 'Continue from where it stopped', run: () => sendText('Continue from where you stopped. Do not repeat what you already wrote.') },
    ...(/```/.test(answerText(index)) && ghStore && ghStore.repo ? [{ icon: 'repo', title: 'Save code to the GitHub repo', run: () => saveCodeToRepo(index) }] : [])
  ];
  spec.forEach(a => {
    if (a.sep){
      const w = document.createElement('span'); w.className = 'sep'; row.appendChild(w); return;
    }
    const b = document.createElement('button');
    b.className = 'act';
    b.type = 'button';
    b.setAttribute('aria-label', a.title);
    b.title = a.title;
    b.innerHTML = ICONS[a.icon];
    b.onclick = () => {
      try {
        const out = a.run();
        if (out && typeof out.catch === 'function') out.catch(err => toast('That did not work: ' + (err && err.message ? err.message : 'unknown error')));
      } catch (err) {
        toast('That did not work: ' + (err && err.message ? err.message : 'unknown error'));
      }
    };
    row.appendChild(b);
  });
  msgEl.appendChild(row);

  if (index !== turns.length - 1 && index >= 0) return;

  const follow = document.createElement('div');
  follow.className = 'followups';
  FOLLOW_UPS.forEach(q => {
    const b = document.createElement('button');
    b.className = 'chip';
    b.textContent = q;
    b.onclick = () => sendText(q);
    follow.appendChild(b);
  });
  msgEl.appendChild(follow);
}

function paintThread(){
  messagesEl.innerHTML = '';
  const chips = $('suggestions');

  if (!turns.length){
    messagesEl.style.display = 'none';
    hero.style.display = 'flex';
    if (chips) chips.style.display = 'flex';
    return;
  }

  hero.style.display = 'none';
  messagesEl.style.display = 'block';
  if (chips) chips.style.display = 'none';

  turns.forEach((m, i) => {
    if (m.role === 'user') addUser(m.content);
    else {
      const body = addAI();
      body.innerHTML = plainRender(m.content);
      attachActions(body.parentElement, i);
    }
  });

  scroller.scrollTop = scroller.scrollHeight;
}

/* ------------------------------------------------------------------ */
/* providers                                                           */
/* ------------------------------------------------------------------ */
const providerTag  = $('providerTag');
const providerName = $('providerName');

async function loadProviders(){
  try {
    const res = await credFetch('/api/providers');
    if (!res.ok) return;
    const data = await res.json();
    providerList = Array.isArray(data.providers) ? data.providers : [];
    const usable = providerList.filter(p => p.configured);
    const pick = usable.find(p => p.id === 'groq') || usable[0] || providerList[0];
    if (pick){ provider = pick.id; providerName.textContent = pick.label; }
  } catch (e) {
    providerName.textContent = 'Groq';
  }
}

if (providerTag){
  providerTag.addEventListener('click', (e) => {
    e.stopPropagation();
    const existing = document.getElementById('providerMenu');
    if (existing){ existing.remove(); return; }
    const menu = document.createElement('div');
    menu.id = 'providerMenu';
    menu.className = 'provider-menu';
    const list = providerList.length ? providerList : [{ id: 'groq', label: 'Groq', configured: true }];
    list.forEach(p => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'provider-opt' + (p.id === provider ? ' on' : '');
      b.disabled = !p.configured;
      b.textContent = p.label + (p.configured ? '' : ' (not set up)');
      b.onclick = (ev) => {
        ev.stopPropagation();
        provider = p.id;
        providerName.textContent = p.label;
        menu.remove();
        toast('Using ' + p.label);
      };
      menu.appendChild(b);
    });
    const rect = providerTag.getBoundingClientRect();
    menu.style.left = Math.max(8, rect.left) + 'px';
    menu.style.bottom = (window.innerHeight - rect.top + 8) + 'px';
    document.body.appendChild(menu);
  });
  document.addEventListener('click', () => {
    const m = document.getElementById('providerMenu');
    if (m) m.remove();
  });
}

/* ------------------------------------------------------------------ */
/* memory                                                              */
/* ------------------------------------------------------------------ */
function memoryPayload(){
  const about = [memory.about].concat(notes).filter(Boolean).join(' | ');
  const out = {};
  if (memory.name) out.name = memory.name;
  if (memory.age) out.age = memory.age;
  if (about) out.about = about.slice(0, 2000);
  if (memory.preferences) out.preferences = memory.preferences;
  return out;
}

function paintMemoryBadge(){
  const bits = [];
  if (memory.name) bits.push(memory.name);
  $('memCount').textContent = notes.length ? '+' + notes.length : (bits.length ? 'saved' : '');
}

function openMemory(){
  closeAcctMenu();
  $('drawerTitle').textContent = 'Memory';
  $('drawerBody').innerHTML = memoryTemplate();
  openDrawer();
}

function memoryTemplate(){
  const noteList = notes.length
    ? notes.map((n, i) =>
        '<div class="mem-note"><div>' + escapeHtml(n) + '</div>' +
        '<button onclick="dropNote(' + i + ')" title="Remove">×</button></div>').join('')
    : '<div class="empty-note" style="padding-left:0">Nothing saved from chats yet.</div>';

  return '' +
    '<p class="hint" style="margin:0 0 14px">This is what Vector knows about you. It travels with every message.</p>' +
    '<div class="field"><label>Your name</label><input id="mName" type="text" value="' + escapeAttr(memory.name) + '"></div>' +
    '<div class="field"><label>Your age</label><input id="mAge" type="text" value="' + escapeAttr(memory.age) + '"></div>' +
    '<div class="field"><label>About you</label><textarea id="mAbout" placeholder="What should Vector know? e.g. I am building a game.">' + escapeHtml(memory.about) + '</textarea></div>' +
    '<div class="field"><label>Things you like</label><textarea id="mPrefs" placeholder="e.g. short answers, fun examples">' + escapeHtml(memory.preferences) + '</textarea></div>' +
    '<button class="btn block" onclick="saveMemory()">Save memory</button>' +
    '<div style="height:10px"></div>' +
    '<div style="display:flex;gap:8px">' +
      '<button class="btn ghost" style="flex:1" onclick="rememberChat()">Remember this chat</button>' +
      '<button class="btn ghost" onclick="resetMemory()">Reset</button>' +
    '</div>' +
    '<div class="hint" style="margin-bottom:8px">Saved from chats</div>' + noteList;
}

function saveMemory(){
  memory.name        = ($('mName').value || '').trim();
  memory.age         = ($('mAge').value || '').trim();
  memory.about       = ($('mAbout').value || '').trim();
  memory.preferences = ($('mPrefs').value || '').trim();
  writeLS(LS.mem, memory);
  paintMemoryBadge();
  paintAccount();
  toast('Memory saved');
}

function resetMemory(){
  memory = { name: '', age: '', about: '', preferences: '' };
  notes = [];
  writeLS(LS.mem, memory);
  writeLS(LS.notes, notes);
  paintMemoryBadge();
  paintAccount();
  openMemory();
  toast('Memory cleared');
}

function rememberChat(){
  if (!turns.length){ toast('Open a chat first'); return; }
  const said = turns.filter(m => m.role === 'user').slice(-1)[0];
  const reply = turns.filter(m => m.role === 'assistant').slice(-1)[0];
  const line = (said ? 'We talked about ' + String(said.content).slice(0, 110) : 'A chat') +
               (reply ? ' — Vector said ' + String(reply.content).replace(/\s+/g, ' ').slice(0, 90) : '');
  notes.unshift(line);
  notes = notes.slice(0, 20);
  writeLS(LS.notes, notes);
  paintMemoryBadge();
  openMemory();
  toast('Saved to memory');
}

function dropNote(i){
  notes.splice(i, 1);
  writeLS(LS.notes, notes);
  paintMemoryBadge();
  openMemory();
}

/* ------------------------------------------------------------------ */
/* projects                                                            */
/* ------------------------------------------------------------------ */
async function openProjects(){
  closeAcctMenu();
  $('drawerTitle').textContent = 'Projects';
  $('drawerBody').innerHTML = '<div class="empty-note">Loading your projects…</div>';
  openDrawer();
  await loadProjects();
  renderProjects();
}

async function loadProjects(){
  try {
    const res = await credFetch('/api/projects');
    if (!res.ok) throw new Error('bad status');
    const data = await res.json();
    if (Array.isArray(data.projects)){
      projects = data.projects.map(p => ({
        id: p.id, name: p.name, language: p.language,
        progress: p.progress, description: p.description || ''
      }));
      writeLS(LS.proj, projects);
    }
  } catch (e) {}
  paintProject();
}

function renderProjects(){
  const body = $('drawerBody');
  const list = projects.length
    ? projects.map(p =>
        '<button class="proj' + (activeProject && activeProject.id === p.id ? ' active' : '') +
        '" onclick="selectProject(\'' + p.id + '\')">' +
        '<b>' + escapeHtml(p.name) + '</b>' +
        '<small>' + escapeHtml(p.language || 'text') +
        (p.progress ? ' · ' + p.progress + '%' : '') + '</small></button>').join('')
    : '<div class="empty-note" style="padding-left:0">No projects yet. Make one below and Vector will work inside it.</div>';

  body.innerHTML = '' +
    '<div class="hint" style="margin:0 0 12px">Pick a project and Vector keeps its details in mind while you chat.</div>' +
    list +
    '<div class="field" style="margin-top:16px"><label>New project</label>' +
    '<input id="pName" type="text" placeholder="Project name"></div>' +
    '<div class="field"><textarea id="pDesc" placeholder="What is it about? (optional)"></textarea></div>' +
    '<button class="btn block" onclick="createProject()">Create project</button>' +
    (activeProject ? '<div style="height:10px"></div><button class="btn ghost block" onclick="clearProject();renderProjects()">Stop working in a project</button>' : '');
}

async function createProject(){
  const name = ($('pName').value || '').trim();
  const description = ($('pDesc').value || '').trim();
  if (!name){ toast('Give the project a name'); return; }

  try {
    const res = await credFetch('/api/projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: name, language: 'text', description: description, code: '' })
    });
    if (!res.ok) throw new Error('failed');
    await loadProjects();
    const made = projects.find(p => p.name === name) || projects[0];
    if (made) activeProject = made;
    toast('Project created');
  } catch (e) {
    const local = { id: uid(), name: name, language: 'text', progress: 0, description: description };
    projects.unshift(local);
    writeLS(LS.proj, projects);
    activeProject = local;
    toast('Saved on this device');
  }
  paintProject();
  renderProjects();
}

function selectProject(id){
  const p = projects.find(x => x.id === id);
  if (!p) return;
  activeProject = p;
  paintProject();
  renderProjects();
  toast('Working in ' + p.name);
}

function clearProject(){
  activeProject = null;
  paintProject();
}

function paintProject(){
  const bar = $('projectBar');
  const count = $('projCount');
  if (count) count.textContent = projects.length ? String(projects.length) : '';
  if (activeProject){
    $('projectName').textContent = activeProject.name;
    bar.classList.add('open');
  } else {
    bar.classList.remove('open');
  }
}

/* ------------------------------------------------------------------ */
/* attachments                                                         */
/* ------------------------------------------------------------------ */
function pickFile(){ $('fileInput').click(); }

function onFiles(e){
  const files = Array.from(e.target.files || []);
  files.forEach(file => {
    if (file.type.indexOf('image/') === 0){
      const reader = new FileReader();
      reader.onload = () => {
        attachments.push({
          name: file.name, kind: 'image', mime_type: file.type,
          data: String(reader.result).split(',')[1]
        });
        paintAttachments();
      };
      reader.readAsDataURL(file);
    } else if (file.size <= 400000){
      const reader = new FileReader();
      reader.onload = () => {
        attachments.push({ name: file.name, kind: 'text', text: String(reader.result).slice(0, 12000) });
        paintAttachments();
      };
      reader.readAsText(file);
    } else {
      toast('That file is too big (400 KB max)');
    }
  });
  e.target.value = '';
}

function paintAttachments(){
  const strip = $('attachStrip');
  strip.innerHTML = attachments.map((a, i) =>
    '<div class="attach-chip"><span>' + (a.kind === 'image' ? '🖼️ ' : '📄 ') + escapeHtml(a.name) + '</span>' +
    '<button onclick="removeAttachment(' + i + ')">×</button></div>').join('');
  strip.classList.toggle('open', attachments.length > 0);
}

function removeAttachment(i){
  attachments.splice(i, 1);
  paintAttachments();
}

function contextPayload(){
  const parts = [];
  if (activeProject){
    parts.push('Project: ' + activeProject.name +
      (activeProject.description ? '\n' + activeProject.description : ''));
  }
  if (rememberGh && ghStore && ghStore.summary){
    parts.push('MY GITHUB (what this person works on, use it when relevant):\n' + ghStore.summary);
  }
  attachments.forEach(a => {
    if (a.kind === 'text') parts.push('File ' + a.name + '\n' + a.text);
  });
  return parts.join('\n\n').slice(0, 24000);
}

/* ------------------------------------------------------------------ */
/* send                                                                */
/* ------------------------------------------------------------------ */
async function send(){
  const text = input.value.trim();
  if (!text || busy) return;

  // Route explicit YouTube publishing requests to the real upload UI.
  // The language model must never substitute a checklist for the upload action.
  const wantsYouTubeUpload = /\\b(?:youtube|yt)\\b/i.test(text) &&
    /\\b(?:upload|publish|post|put\\s+(?:this|it)\\s+on|share)\\b/i.test(text);
  if (wantsYouTubeUpload) {
    input.value = '';
    autogrow();
    ensureChat(text);
    hero.style.display = 'none';
    messagesEl.style.display = 'block';
    turns.push({role:'user', content:text});
    addUser(text);
    const reply = addAI();
    reply.innerHTML = plainRender('Choose your video file. Vector will verify the YouTube account connected through Bundle.social when you submit it. Review the details before confirming the upload.');
    turns.push({role:'assistant', content:'Choose your video file. Vector will verify the YouTube account connected through Bundle.social when you submit it. Review the details before confirming the upload.'});
    pickYouTubeVideo();
    syncChat();
    busy = false;
    autogrow();
    scrollBottom();
    input.focus();
    return;
  }

  busy = true;
  input.value = '';
  autogrow();

  ensureChat(text);
  const chips = $('suggestions');
  if (chips) chips.style.display = 'none';
  hero.style.display = 'none';
  messagesEl.style.display = 'block';

  turns.push({ role: 'user', content: text });
  addUser(text);
  syncChat();

  const history = turns.slice(0, -1).slice(-20).map(m => ({
    role: m.role,
    content: String(m.content || '').slice(0, 3500)
  }));

  const hasImages = attachments.some(a => a.kind === 'image');
  let answer = null;
  let failed = false;
  let answerInfo = null;
  const bodyEl = addAI();
  if (routeChoice === 'picture' || (routeChoice === 'auto' && wantsImageFromText(text, attachments))) {
    bodyEl.innerHTML = '<div class="img-placeholder">‘Making the picture…’</div>';
    const img = await makeImage(text, attachments);
    bodyEl.innerHTML = '';
    if (img && img.image) {
      turns.push({ role:'assistant', content:'', attachments: [{kind:'image', mime_type: 'image/png', data: img.image}] });
      renderAttachments(bodyEl, img.image);
    } else {
      turns.push({ role:'assistant', content: img || 'Vector could not make the picture just now.' });
      bodyEl.innerHTML = plainRender(turns.pop().content);
    }
    syncChat();
    attachActions(bodyEl.parentElement, turns.length - 1);
    attachments = [];
    paintAttachments();
    busy = false;
    autogrow();
    scrollBottom();
    input.focus();
    return;
  }
  const fileMode = routeChoice === 'files' || (routeChoice === 'auto' && isFileRequest(text));
  bodyEl.innerHTML = '<div class="work-log" id="wl"></div>';
  const wl = $('wl');
  wl && paintWorkLog(wl, text);

  try {
    const res = await credFetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        prompt: STYLE + '\n\n' + text + (fileMode ? FILE_RULE : ''),
        provider: hasImages ? 'gemini' : provider,
        history: history,
        memory: memoryPayload(),
        workspace_context: contextPayload(),
        images: attachments.filter(a => a.kind === 'image')
          .slice(0, 4)
          .map(a => ({ mime_type: a.mime_type, data: a.data }))
      })
    });

    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }

    if (!res.ok){
      const detail = data && data.detail;
      answer = (detail && detail.message) || (detail && detail.error) ||
               (typeof detail === 'string' ? detail : '') ||
               ('The server returned ' + res.status + '.');
      failed = true;
    } else {
      answer = (data && (data.response || data.output || data.message)) || 'I did not get an answer back.';
      answerInfo = data;
    }
  } catch (e) {
    answer = 'I could not reach the server just now. Check the connection and try again. 🙏';
    failed = true;
  }

  const last = turns.length - 1;
  if (!failed){
    turns.push({ role: 'assistant', content: String(answer) });
    bodyEl.innerHTML = plainRender(answer) + answerMetaHtml(answerInfo);
    attachFileCards(bodyEl, answer);
    if (answerInfo && answerInfo.video_suggestions) appendYouTubeSuggestionCards(bodyEl, answerInfo.video_suggestions);
  } else {
    bodyEl.innerHTML = plainRender(answer);
  }

  attachActions(bodyEl.parentElement, failed ? -1 : turns.length - 1);
  maybeProjectSuggestion(bodyEl.parentElement, text);

  wlogDone();

  attachments = [];
  paintAttachments();

  busy = false;
  autogrow();
  scrollBottom();
  input.focus();
}


/* ------------------------------------------------------------------ */
/* YouTube video suggestions in chat                                   */
/* ------------------------------------------------------------------ */
function appendYouTubeSuggestionCards(bodyEl, payload){
  const results = payload && Array.isArray(payload.results) ? payload.results : [];
  if (!results.length) return;
  const wrap = document.createElement('section');
  wrap.className = 'yt-suggestion-list';
  const heading = document.createElement('div');
  heading.className = 'yt-suggestion-heading';
  heading.textContent = 'Videos Vector found for ' + String(payload.query || 'this topic');
  wrap.appendChild(heading);
  results.slice(0, 8).forEach(video => {
    let videoUrl;
    try { videoUrl = new URL(String(video && video.url || '')); } catch (_) { return; }
    if (videoUrl.protocol !== 'https:' || videoUrl.hostname !== 'www.youtube.com' ||
        videoUrl.pathname !== '/watch' || !videoUrl.searchParams.get('v')) return;
    const card = document.createElement('a');
    card.className = 'yt-suggestion-card';
    card.href = videoUrl.href;
    card.target = '_blank';
    card.rel = 'noopener noreferrer';
    const img = document.createElement('img');
    try {
      const thumb = new URL(String(video.thumbnail_url || ''));
      if (thumb.protocol === 'https:' && (thumb.hostname === 'i.ytimg.com' || thumb.hostname.endsWith('.ytimg.com'))) img.src = thumb.href;
    } catch (_) {}
    img.alt = '';
    img.loading = 'lazy';
    const details = document.createElement('span');
    details.className = 'yt-suggestion-details';
    const title = document.createElement('strong');
    title.textContent = video.title || 'YouTube video';
    const channel = document.createElement('small');
    channel.textContent = (video.channel_title || 'YouTube creator') + (video.published_at ? ' · ' + String(video.published_at).slice(0,10) : '');
    details.append(title, channel);
    card.append(img, details);
    wrap.appendChild(card);
  });
  if (wrap.children.length > 1) bodyEl.appendChild(wrap);
}

/* ------------------------------------------------------------------ */
/* Multi-language IDE workspace                                        */
/* ------------------------------------------------------------------ */
let ideWorkspace = null;
let ideSelectedIndex = 0;

function openIDE(){
  closeAcctMenu();
  $('drawerTitle').textContent = 'Vector IDE';
  $('drawerBody').innerHTML =
    '<div class="ide-shell">' +
      '<p class="ide-intro">Inspect a GitHub project, browse its source in multiple languages, preview safe static HTML, and propose edits.</p>' +
      '<label class="ide-label">Repository (owner/name)</label>' +
      '<input id="ideRepo" class="ide-input" value="' + escapeAttr((ghStore && ghStore.repo) || '') + '" placeholder="owner/repository">' +
      '<button class="btn block" onclick="inspectIDERepo()">Inspect project</button>' +
      '<div id="ideStatus" class="ide-status">Connect GitHub and choose a repository to begin.</div>' +
      '<div id="ideReport"></div>' +
    '</div>';
  openDrawer();
}

async function inspectIDERepo(){
  const repo = String(($('ideRepo') && $('ideRepo').value) || '').trim();
  const repoParts = repo.split('/');
  if (repoParts.length !== 2 || !repoParts.every(part => /^[A-Za-z0-9_.-]+$/.test(part))){ toast('Enter a repository as owner/name'); return; }
  if (!(me && authProviders.github)){ openGate(); toast('Sign in with GitHub first'); return; }
  const status = $('ideStatus');
  const report = $('ideReport');
  status.textContent = 'Inspecting repository source…';
  report.innerHTML = '';
  try {
    const res = await credFetch('/api/ide/inspect', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({repository:repo})
    });
    const data = await res.json().catch(()=>null);
    if (!res.ok || !data || data.status !== 'success') throw new Error((data && data.detail && data.detail.message) || 'Could not inspect repository.');
    ideWorkspace = data;
    ideSelectedIndex = 0;
    renderIDEReport();
    status.textContent = 'Inspection complete · ' + data.file_count_inspected + ' source files';
  } catch(error){ status.textContent = error.message || 'Inspection failed'; }
}

function renderIDEReport(){
  const report = $('ideReport');
  if (!report || !ideWorkspace) return;
  const langs = Object.entries(ideWorkspace.languages || {}).sort((a,b)=>b[1]-a[1]);
  const diagnostics = ideWorkspace.diagnostics || [];
  const files = ideWorkspace.files || [];
  const langHtml = langs.map(x=>'<span class="ide-chip">'+escapeHtml(x[0])+' · '+x[1]+'</span>').join('');
  const diagnosticHtml = diagnostics.length ? diagnostics.map(x=>'<div class="ide-diagnostic '+(x.level==='error'?'error':'warning')+'"><b>'+escapeHtml(x.level.toUpperCase())+'</b> '+escapeHtml(x.file)+': '+escapeHtml(x.message)+'</div>').join('') : '<div class="ide-diagnostic">No Python syntax or package metadata errors found in the inspected snapshot. Other language runtimes were not executed.</div>';
  report.innerHTML =
    '<div class="ide-summary"><b>'+escapeHtml(ideWorkspace.repository)+'</b><div class="ide-chips">'+langHtml+'</div><div class="ide-muted">'+escapeHtml((ideWorkspace.frameworks||[]).join(' · ') || 'Framework not identified')+'</div></div>' +
    '<div class="ide-section-title">Project files</div><div class="ide-file-list">'+files.map((f,i)=>'<button class="ide-file '+(i===ideSelectedIndex?'active':'')+'" onclick="selectIDEFile('+i+')">'+escapeHtml(f.path)+'<small>'+escapeHtml(f.language)+'</small></button>').join('')+'</div>' +
    '<div id="ideEditorWrap"></div>' +
    '<div class="ide-section-title">Inspection results</div>'+diagnosticHtml+
    '<div class="ide-safety-note">'+escapeHtml(ideWorkspace.execution_safety || '')+'</div>' +
    '<div class="ide-section-title">Ask Vector to edit</div><textarea id="ideCommand" class="ide-command" placeholder="Example: Fix the mobile navigation without changing the desktop design."></textarea>' +
    '<button class="btn block" onclick="ideAskVector()">Ask Vector to make this change</button>';
  selectIDEFile(ideSelectedIndex);
}

function selectIDEFile(index){
  if (!ideWorkspace || !ideWorkspace.files || !ideWorkspace.files[index]) return;
  ideSelectedIndex = index;
  const file = ideWorkspace.files[index];
  const wrap = $('ideEditorWrap');
  if (!wrap) return;
  wrap.innerHTML = '<div class="ide-editor-head"><span>'+escapeHtml(file.path)+'</span><span>'+escapeHtml(file.language)+'</span></div><textarea id="ideCodeEditor" class="ide-code-editor" spellcheck="false" autocapitalize="off" autocomplete="off"></textarea><div class="ide-editor-actions"><button class="btn ghost" onclick="ideSaveCurrentFile()">Save file as pull request</button></div>' +
    (file.path === ideWorkspace.preview_path ? '<div class="ide-section-title">Live HTML preview (sandboxed)</div><iframe id="idePreview" class="ide-preview" sandbox="allow-scripts" title="Sandboxed HTML preview"></iframe>' : '');
  $('ideCodeEditor').value = file.content || '';
  const preview = $('idePreview');
  if (preview){
    const csp = '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data: blob:; style-src \'unsafe-inline\'; script-src \'unsafe-inline\'; font-src data:;">';
    let source = String(file.content || '');
    source = source.includes('</head>') ? source.replace('</head>', csp + '</head>') : csp + source;
    preview.srcdoc = source;
  }
  document.querySelectorAll('.ide-file').forEach((el,i)=>el.classList.toggle('active',i===index));
}

async function ideSaveCurrentFile(){
  if (!ideWorkspace) return;
  const file = ideWorkspace.files[ideSelectedIndex];
  const content = $('ideCodeEditor') ? $('ideCodeEditor').value : '';
  if (!content.trim()){ toast('The file cannot be empty'); return; }
  if (!confirm('Create a GitHub pull request containing this file change?')) return;
  const status = $('ideStatus');
  status.textContent = 'Creating a reviewable pull request…';
  try{
    const res = await credFetch('/api/ide/save',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({repository:ideWorkspace.repository,path:file.path,content,base_branch:ideWorkspace.base_branch})});
    const data = await res.json().catch(()=>null);
    if(!res.ok || !data || data.status!=='pull_request_created') throw new Error((data&&data.detail&&data.detail.message)||'Could not create pull request.');
    status.innerHTML = 'Pull request ready: <a href="'+escapeAttr(data.pull_request_url)+'" target="_blank" rel="noopener noreferrer">#'+data.pull_request_number+'</a> · review before merging';
  }catch(error){status.textContent=error.message||'Save failed';}
}

async function ideAskVector(){
  if (!ideWorkspace) return;
  const task = String(($('ideCommand')&&$('ideCommand').value)||'').trim();
  if (task.length < 8){ toast('Describe the change you want Vector to make'); return; }
  const status = $('ideStatus');
  status.textContent = 'Vector is preparing a proposed change…';
  const context = (ideWorkspace.files||[]).map(f=>'FILE: '+f.path+'\n'+f.content).join('\n\n').slice(0,12000);
  try{
    const res = await credFetch('/api/agent/build',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({repository:ideWorkspace.repository,base_branch:ideWorkspace.base_branch,task:task,project_context:context,provider:'groq'})});
    const data = await res.json().catch(()=>null);
    if(!res.ok || !data || data.status!=='pull_request_created') throw new Error((data&&data.detail&&data.detail.message)||'Vector could not prepare the change.');
    status.innerHTML = 'Proposed change ready: <a href="'+escapeAttr(data.pull_request_url)+'" target="_blank" rel="noopener noreferrer">Review pull request #'+data.pull_request_number+'</a>. No changes have been merged.';
  }catch(error){status.textContent=error.message||'Vector could not prepare the change.';}
}


/* ----------------------------- work log ----------------------------- */
let wlTimer = null;
let wlSteps = [];
let wlCurrent = 0;

function providerLabelFor(id){
  const p = providerList.find(x => x.id === id);
  if (p) return p.label;
  return id === 'groq' ? 'Groq' : 'Gemini';
}

function answerMetaHtml(info){
  if (!info || !info.provider) return '';
  const model = info.model ? ' · ' + escapeHtml(String(info.model)) : '';
  return '<div class="answer-meta">Answered by ' + escapeHtml(providerLabelFor(info.provider)) + model + '</div>';
}

let wlStarted = 0;
let dictRec = null;
function toggleDictation(btn){
  if (!SR){ toast('Voice typing is not supported in this browser'); return; }
  if (dictRec){ try { dictRec.stop(); } catch (e) {} dictRec = null; if (btn) btn.classList.remove('on'); return; }
  const rec = new SR();
  rec.lang = 'en-US';
  rec.interimResults = true;
  rec.continuous = true;
  const base = input.value ? input.value.replace(/\s*$/, ' ') : '';
  rec.onresult = ev => {
    let done = '', pending = '';
    for (let i = 0; i < ev.results.length; i++){
      const r = ev.results[i];
      if (r.isFinal) done += r[0].transcript; else pending += r[0].transcript;
    }
    input.value = base + done + pending;
    autogrow();
    input.dispatchEvent(new Event('input'));
  };
  rec.onerror = () => toast('Voice typing stopped');
  rec.onend = () => { dictRec = null; if (btn) btn.classList.remove('on'); };
  dictRec = rec;
  if (btn) btn.classList.add('on');
  try { rec.start(); } catch (e) { dictRec = null; if (btn) btn.classList.remove('on'); toast('Could not start voice typing'); }
}

function paintWorkLog(container, text){
  const info = providerList.find(p => p.id === provider) || {};
  const label = info.label || providerLabelFor(provider);
  const onGitHub = !!(ghStore && ghStore.repo) && /\b(github|repo|commit|push|upload|game)\b/i.test(text || '');
  const phases = onGitHub
    ? ['Reading your repo', 'Writing the code', 'Getting it ready']
    : ['Sending to ' + label, label + ' is thinking', 'Writing the answer'];
  wlStarted = Date.now();
  container.innerHTML = '<span class="wl"><span class="spin"></span><span class="wl-text"></span></span>';
  const paint = () => {
    const el = container.querySelector('.wl-text');
    if (!el) return;
    const s = Math.floor((Date.now() - wlStarted) / 1000);
    const phase = phases[Math.min(phases.length - 1, Math.floor(s / 5))];
    el.textContent = phase + '… ' + s + 's';
  };
  if (wlTimer) clearInterval(wlTimer);
  wlTimer = setInterval(paint, 1000);
  paint();
}

function tickWorkLog(container){
  wlTimer && clearInterval(wlTimer);
  if (wlTimer) wlTimer = null;
  if (wlCurrent >= wlSteps.length){
    container.innerHTML = '<span class="done">All done.</span>';
    return;
  }
  wlTimer = setInterval(() => {
    const i = wlCurrent++;
    const el = document.createElement('span');
    el.className = 'wl';
    el.innerHTML = '<span class="spin"></span>' + escapeHtml(wlSteps[i]);
    container.appendChild(el);
    if (container.parentNode){ container.parentNode.scrollTop = container.parentNode.scrollHeight; }
    if (i >= wlSteps.length - 1) {
      clearInterval(wlTimer); wlTimer = null;
      setTimeout(() => { const e = document.createElement('span'); e.className = 'wl done'; e.textContent = 'All done.'; if(container) container.appendChild(e); }, 260);
    }
  }, 430);
}

function wlogDone(){ wlTimer && clearInterval(wlTimer); wlTimer = null; const el = $('wl'); if (el) el.remove(); }

function workLogSteps(text, atts){
  const t = (text || '').toLowerCase();
  const steps = [];
  if (/[…∞]/.test(t) || /(infinite loop|never stops|crash loop)/.test(t) || /(hang|freezes?|stuck|lock)/.test(t)){
    steps.push('Checking what is stuck');
  }
  if (/(read|open|load|show|parse|inspect|line [0-9]|function|variable|file |`)/.test(t)) steps.push('Reading the file or code');
  if (/(write|fix|create|change|replace|update|add|build)/.test(t)) steps.push('Writing the fix or file');
  if (/(run|test|exec|compile|deploy|server|npm|node|python)/.test(t)) steps.push('Running the command');
  if (/(server|connection|api|endpoint|http|web|mcp|proxy)/i.test(t)) steps.push('Checking the server connection');
  if (/(browser|html|page|screenshot|visit|url|css|dom)/.test(t)) steps.push('Opening the browser view');
  if (/(diagram|map|draw|architecture|flow|chart)/.test(t)) steps.push('Drawing the diagram');
  if (/(debug|error|break|wrong|bug|throw|crash|fail)/.test(t)) steps.push('Looking for the bug');
  if (!steps.length) steps.push('Thinking about your message');
  steps.push('Building the answer');
  return steps;
}

function maybeProjectSuggestion(bodyEl, text){
  const t = (text || '').toLowerCase();
  if (activeProject) return;
  if (!/(build|make|create|program|project|code|app|website|game|bot|tool|dev|software)/.test(t)) return;
  const card = document.createElement('div');
  card.className = 'project-detect';
  card.innerHTML = '<div style="display:flex;align-items:center;gap:10px">' +
    '<b>This sounds like a build project 🧱</b>' +
    '<button class="set-btn" id="pdMake">Make it a project</button>' +
    '<button class="set-btn" id="pdSkip" style="margin-left:auto">Not right now</button>' +
    '</div>' +
    '<p>Turn this chat into a project so Vector can keep the details with every reply.</p>';
  if (bodyEl && bodyEl.parentNode) bodyEl.parentNode.appendChild(card);
  const close = () => { if(card && card.parentNode) card.remove(); };
  const makeBtn = card && card.querySelector('#pdMake');
  if (makeBtn) makeBtn.onclick = () => { newChat(); openProjects(); close(); toast('Project mode is on — tell me what to build. 🧱'); };
  const skipBtn = card && card.querySelector('#pdSkip');
  if (skipBtn) skipBtn.onclick = close;
}

/* ---------------------------- image ask ---------------------------- */
function wantsImageFromText(text, atts){
  if (atts && atts.some(a => a.kind === 'image')) return false;
  const t = String(text || '').trim();
  // Any file, code, app, document or repo word means the person wants something built,
  // even if the message also mentions images, pictures, photos or logos.
  const buildWord = /\b(files?|folders?|code|scripts?|games?|websites?|web ?pages?|pages?|apps?|projects?|repos?|repository|github|components?|functions?|documents?|reports?|slides?|decks?|pdfs?|charts?|diagrams?|architecture|spreadsheets?|excel|html|css|javascript|python|upload|commit|push)\b/i;
  if (buildWord.test(t)) return false;
  // Explicit picture requests only.
  if (/^\s*(please\s+)?((can|could) you\s+)?(draw|paint|sketch)\b/i.test(t)) return true;
  if (/\b(picture|image|photo|drawing|painting|illustration|wallpaper|logo)s?\s+(of|about|showing)\b/i.test(t)) return true;
  return /\b(generate|create|make|design)\s+(me\s+)?(an?\s+|some\s+)?(picture|image|photo|drawing|painting|illustration|wallpaper|logo)s?\b/i.test(t);
}

async function makeImage(text, atts){
  const prompt = (text || '').trim();
  try {
    const body = { prompt: prompt };
    if (atts && atts.some(a => a.kind === 'image')) {
      body.image = atts.find(a => a.kind === 'image').data;
      body.mime_type = 'image/png';
    }
    const res = await credFetch('/api/image/generate', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body) });
    const data = await res.json().catch(() => null);
    if (!res.ok || !data || data.status !== 'success') {
      return (data && data.detail && data.detail.message) || (data && data.message) || 'Vector could not make the picture.';
    }
    return data;
  } catch (e) {
    return 'Vector could not reach the picture maker.';
  }
}

function renderAttachments(bodyEl, dataUrl){
  const wrap = document.createElement('div');
  wrap.className = 'img-wrap';
  const img = document.createElement('img');
  img.src = dataUrl; img.alt = 'Generated image';
  const act = document.createElement('div');
  act.className = 'img-actions';
  const closeBtn = document.createElement('button');
  closeBtn.className = 'act'; closeBtn.innerHTML = ICONS.copy; closeBtn.title = 'Keep image';
  closeBtn.onclick = () => { if (navigator.clipboard && navigator.clipboard.write) {
    const raw = atob(dataUrl.split(',')[1]);
    const bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    const blob = new Blob([bytes], { type: 'image/png' });
    navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]).then(() => toast('Image kept')).catch(() => toast('Copying blocked'));
  } else { toast('Copying blocked'); } };
  act.appendChild(closeBtn);
  wrap.appendChild(img); wrap.appendChild(act); bodyEl.appendChild(wrap);
}

function shareChat(){
  if (!turns.length){ toast('Nothing to copy yet'); return; }
  const text = turns.map(m => (m.role === 'user' ? 'You: ' : 'Vector: ') + m.content).join('\n\n');
  if (navigator.clipboard && navigator.clipboard.writeText){
    navigator.clipboard.writeText(text)
      .then(() => toast('Chat copied — paste it anywhere'))
      .catch(() => toast('Copying is blocked in this browser'));
  } else {
    toast('Copying is not available in this browser');
  }
}

/* ------------------------------------------------------------------ */
/* drawer                                                              */
/* ------------------------------------------------------------------ */
function openDrawer(){
  $('drawer').classList.add('open');
  $('scrim').classList.add('open');
}
function closeDrawer(){
  $('drawer').classList.remove('settings-fullscreen');
  $('drawer').classList.remove('open');
  $('scrim').classList.remove('open');
}

/* ------------------------------------------------------------------ */
/* account and GitHub                                                  */
/* ------------------------------------------------------------------ */
function providerLabel(p){ return p === 'google' ? 'Google' : 'GitHub'; }

function providerReady(p){ return !!authProviders[p]; }

async function loadAuth(){
  try {
    const res = await credFetch('/api/me');
    if (res.ok){
      const data = await res.json();
      const list = data.providers || {};
      authProviders = {
        github: list.github !== undefined ? !!list.github : data.auth_configured !== false,
        google: !!list.google
      };
      me = data.signed_in ? data.user : null;
    } else {
      authProviders = { github: false, google: false };
    }
  } catch (e) { authProviders = { github: false, google: false }; }
  paintAccount();
}

function startSignIn(p){
  if (providerReady(p)) return true;
  openGate();
  showGateStep('signin');
  paintGateNote(p);
  toast(providerLabel(p) + ' sign-in needs ' + providerLabel(p) + ' keys on the server');
  return false;
}

function paintAccount(){
  const av = $('accountAvatar');
  const nm = $('accountName');
  const plan = $('accountPlan');

  av.style.backgroundImage = '';

  if (me){
    const name = me.name || me.login || 'Signed in';
    nm.textContent = name;
    plan.textContent = providerLabel(me.provider) + ' · ' + (me.login ? '@' + me.login : 'you');
    av.textContent = String(name).slice(0, 2).toUpperCase();
    if (me.avatar_url){
      av.textContent = '';
      av.style.backgroundImage = 'url(' + me.avatar_url + ')';
      av.style.backgroundSize = 'cover';
      av.style.backgroundPosition = 'center';
    }
    $('ghBadge').textContent = 'Connected';
    $('authAction').textContent = 'Sign out';
  } else {
    nm.textContent = memory.name || '';
    plan.textContent = 'Signed out';
    av.textContent = String(memory.name || 'V').slice(0, 1).toUpperCase() || 'V';
    $('ghBadge').textContent = (authProviders.github || authProviders.google) ? 'Connect' : 'Set up';
    $('authAction').textContent = 'Sign in';
  }
  paintGateNote();
}

function openGate(){
  closeAcctMenu();
  loadGateState();
  paintAccount();
  showGateStep(gateAnswers.done ? 'signin' : 'ask');
  $('gate').classList.add('open');
}
function closeGate(){ $('gate').classList.remove('open'); }

function paintHero(){
  const hero = $('hero');
  const messagesEl = $('messages');
  if (hero) hero.style.display = messagesEl && messagesEl.style.display === 'block' ? 'none' : '';
}

function loadGitHubState(){
  // re-read stored GitHub session for drawer display
  const st = readLS('vector.github.v1', {});
  if (st && st.repo){
    ghStore = Object.assign({}, { repo: '', remember: true, summary: '', name: '' }, st);
  }
  $('ghRepo')?.(textContent = ghStore.repo || '');
  $('ghStatus')?.(textContent = ghStore.summary ? 'Summary loaded' : (ghStore.repo ? 'Repo set' : 'Not connected'));
}

function ghBindDrawer(){
  // nothing extra needed; drawer content is built by openGitHubDrawer / paintAccount
}

function openGitHubDrawer(){
  closeAcctMenu();
  $('drawerTitle').textContent = 'GitHub';
  const connected = me && authProviders.github;
  const repo = ghStore.repo || '';
  $('drawerBody').innerHTML = '<div class="drawer-body">' +
    '<div style="padding:6px 0 14px">' +
      '<div style="font-size:13px;color:var(--text-faint);margin-bottom:6px">Your GitHub account, connected to Vector.</div>' +
      '<div style="font-size:15px;font-weight:600">' + (me && me.name ? escapeHtml(me.name) : (me && me.login ? '@' + escapeHtml(me.login) : 'your account')) + '</div>' +
      '<div style="font-size:12.5px;color:var(--text-faint);margin-top:2px">' + (me && me.login ? 'GitHub: @' + escapeHtml(me.login) : '') + '</div>' +
    '</div>' +
    '<div class="set-group">' +
      '<div class="set-row set-wide"><div><div class="lbl">Repo to work in</div><span class="sub">The GitHub repo Vector will read and edit files in.</span></div>' +
        '<input type="text" id="ghRepoInput" value="' + escapeHtml(repo) + '" placeholder="owner/repo" style="min-width:220px"></div></div>' +
      '<div class="set-row"><div><div class="lbl">Remember on this browser</div><span class="sub">Keep this repo bound to this browser.</span></div>' +
        '<label class="switch"><input type="checkbox" id="ghRemember" ' + (ghStore.remember ? 'checked' : '') + '><i></i></label></div></div>' +
      '<div class="set-row"><div><div class="lbl">Load my GitHub summary</div><span class="sub">Let Vector learn about you from GitHub.</span></div>' +
        '<label class="switch"><input type="checkbox" id="ghRememberOpt" ' + (ghStore.remember ? 'checked' : '') + '><i></i></label></div></div>' +
    '</div>' +
    '<div class="set-note">Vector can read your public repo files and make edits when you ask. It does not touch anything else.</div>' +
    '<div style="display:flex;gap:8px;margin-top:6px">' +
      '<button class="set-btn" id="ghSaveRepo" style="flex:1">Save repo</button>' +
      '<button class="set-btn" id="ghLoadSummary" style="flex:1">Refresh summary</button>' +
      '<button class="set-btn danger" id="ghDisconnect" style="flex:1">Disconnect</button>' +
    '</div>' +
    '<hr style="margin:18px 0;border:none;border-top:1px solid var(--border-soft)">' +
    '<div id="ghFileSection" style="display:' + (connected && repo ? 'block' : 'none') + '">' +
      '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px">' +
        '<div style="font-size:14px;font-weight:600">Repo files</div>' +
        '<button class="set-btn" id="ghUploadBtn">＋ Upload file</button>' +
      '</div>' +
      '<input type="file" id="ghUploadInput" hidden>' +
      '<div id="ghUploadStatus" style="font-size:12px;color:var(--text-faint);margin-bottom:8px"></div>' +
      '<div id="ghFileStatus" style="font-size:12.5px;color:var(--text-faint);margin-bottom:8px"></div>' +
      '<div id="ghFileList" style="max-height:180px;overflow:auto;border:1px solid var(--border-soft);border-radius:10px;background:var(--raise)"></div>' +
      '<div id="ghFileEditor" style="display:none;margin-top:10px">' +
        '<div style="font-size:12.5px;color:var(--text-faint);margin-bottom:4px">File: <span id="ghFilePath" style="color:var(--text);font-weight:600"></span></div>' +
        '<textarea id="ghFileContent" rows="8" style="width:100%;border:1px solid var(--border);border-radius:10px;background:var(--raise);color:var(--text);font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;padding:8px;resize:vertical"></textarea>' +
        '<div style="display:flex;gap:8px;margin-top:8px">' +
          '<button class="set-btn" id="ghEditFile" style="flex:1">Edit with AI</button>' +
          '<button class="set-btn" id="ghSaveFile" style="flex:1">Save to GitHub</button>' +
          '<button class="set-btn" id="ghCloseFile" style="flex:1">Close</button>' +
        '</div>' +
        '<div id="ghFileResult" style="margin-top:8px;font-size:12.5px;color:var(--text-faint)"></div>' +
      '</div>' +
      '<div id="ghFilePrompt" style="display:none;margin-top:10px">' +
        '<div style="font-size:12.5px;color:var(--text-faint);margin-bottom:4px">Ask Vector to change this file:</div>' +
        '<textarea id="ghEditPrompt" rows="3" style="width:100%;border:1px solid var(--border);border-radius:10px;background:var(--raise);color:var(--text);font-family:inherit;font-size:12.5px;padding:8px;resize:vertical" placeholder="e.g. fix the bug in the login function"></textarea>' +
        '<div style="display:flex;gap:8px;margin-top:8px">' +
          '<button class="set-btn" id="ghDoEdit" style="flex:1">Generate edit</button>' +
          '<button class="set-btn" id="ghCancelEdit" style="flex:1">Cancel</button>' +
        '</div>' +
      '</div>' +
    '</div>' +
  '</div>';
  $('drawerBody').dataset.setOpen = '1';
  // wire repo binding
  const repoInput = $('ghRepoInput');
  const saveBtn = $('ghSaveRepo');
  const loadBtn = $('ghLoadSummary');
  const disconnectBtn = $('ghDisconnect');
  const rememberChk = $('ghRemember');
  const rememberOpt = $('ghRememberOpt');
  if (rememberChk) rememberChk.checked = !!ghStore.remember;
  if (rememberOpt) rememberOpt.checked = !!ghStore.remember;
  function save(){
    const r = (repoInput && repoInput.value || '').trim();
    ghStore = Object.assign({}, ghStore, { repo: r, remember: !!(rememberChk && rememberChk.checked) });
    writeLS('vector.github.v1', ghStore);
    loadGitHubState();
    openGitHubDrawer();
    toast('GitHub repo saved: ' + (r || 'none'));
  }
  if (saveBtn) saveBtn.onclick = save;
  if (rememberChk) rememberChk.onchange = () => { if(rememberChk) ghStore.remember = rememberChk.checked; writeLS('vector.github.v1', ghStore); loadGitHubState(); toast(ghStore.remember ? 'GitHub remembered on this browser' : 'GitHub not remembered'); };
  if (rememberOpt) rememberOpt.onchange = () => { if(rememberOpt){ ghStore.remember = rememberOpt.checked; writeLS('vector.github.v1', ghStore); loadGitHubState(); } };
  if (loadBtn) loadBtn.onclick = () => {
    if (!(me && authProviders.github)) { toast('Connect GitHub first'); return; }
    loadBtn.textContent = 'Loading…'; loadBtn.disabled = true;
    credFetch('/api/github/summary')
      .then(r => r.json().catch(() => null))
      .then(data => {
        loadBtn.disabled = false; loadBtn.textContent = 'Refresh summary';
        if (data && data.summary) {
          ghStore.summary = data.summary;
          ghStore.name = data.name || ghStore.name;
          writeLS('vector.github.v1', ghStore);
          toast('GitHub summary loaded ✅');
        } else {
          toast('Could not load summary. Try again.');
        }
      })
      .catch(() => { loadBtn.disabled = false; loadBtn.textContent = 'Refresh summary'; toast('Could not reach GitHub.'); });
  };
  if (disconnectBtn) disconnectBtn.onclick = () => {
    ghStore = { repo: '', remember: false, summary: '', name: '' };
    writeLS('vector.github.v1', ghStore);
    loadGitHubState();
    toast('GitHub disconnected');
  };
  // Upload a new file to the selected GitHub repository.
  const uploadBtn = $('ghUploadBtn');
  const uploadInput = $('ghUploadInput');
  const uploadStatus = $('ghUploadStatus');
  if (uploadBtn && uploadInput) {
    uploadBtn.onclick = () => {
      if (!(me && authProviders.github)) { toast('Connect GitHub first'); return; }
      if (!ghStore.repo) { toast('Choose and save a GitHub repo first'); return; }
      uploadInput.click();
    };
    uploadInput.onchange = async () => {
      const file = uploadInput.files && uploadInput.files[0];
      if (!file) return;
      if (file.size > 8 * 1024 * 1024) {
        toast('Files must be 8 MB or smaller');
        uploadInput.value = '';
        return;
      }
      uploadBtn.disabled = true;
      uploadBtn.textContent = 'Uploading…';
      if (uploadStatus) uploadStatus.textContent = 'Reading ' + file.name + '…';
      try {
        const dataUrl = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result || ''));
          reader.onerror = () => reject(new Error('Could not read the selected file.'));
          reader.readAsDataURL(file);
        });
        const base64Data = dataUrl.split(',')[1] || '';
        if (!base64Data) throw new Error('The selected file could not be encoded.');
        if (uploadStatus) uploadStatus.textContent = 'Uploading to ' + ghStore.repo + '…';
        const response = await credFetch('/api/github/upload', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            repo: ghStore.repo,
            path: file.name,
            content_base64: base64Data,
            message: 'Upload ' + file.name + ' with Vector AI'
          })
        });
        const result = await response.json().catch(() => null);
        if (!response.ok || !result || result.status !== 'success') {
          throw new Error((result && (result.message || (result.detail && result.detail.message))) || 'GitHub rejected the upload.');
        }
        if (uploadStatus) uploadStatus.textContent = 'Uploaded ' + file.name + ' successfully.';
        toast('File uploaded to GitHub ✅');
        ghFileLoadList();
      } catch (error) {
        if (uploadStatus) uploadStatus.textContent = error.message || 'Upload failed.';
        toast(error.message || 'Upload failed');
      } finally {
        uploadBtn.disabled = false;
        uploadBtn.textContent = '＋ Upload file';
        uploadInput.value = '';
      }
    };
  }
  // wire file editor
  const fileSection = $('ghFileSection');
  if (fileSection && connected && repo){
    ghFileLoadList();
  }
  repoInput && (repoInput.onchange = () => { save(); });
}

let ghStore = { repo: '', remember: false, summary: '', name: '' };
let ghFileListData = [];
let ghCurrentFile = null;

function ghFileLoadList(){
  const listEl = $('ghFileList');
  const statusEl = $('ghFileStatus');
  const section = $('ghFileSection');
  if (!listEl || !section) return;
  const repo = ghStore.repo || '';
  if (!repo){ section.style.display = 'none'; return; }
  if (!(me && authProviders.github)){ toast('Connect GitHub first'); return; }
  section.style.display = 'block';
  listEl.innerHTML = '<div style="padding:10px;text-align:center;color:var(--text-faint)">Loading files…</div>';
  if (statusEl) statusEl.textContent = 'Reading your repo…';
  credFetch('/api/github/tree?repo=' + encodeURIComponent(repo))
    .then(r => r.json().catch(() => null))
    .then(data => {
      if (statusEl) statusEl.textContent = '';
      if (!data || data.status !== 'success'){
        listEl.innerHTML = '<div style="padding:10px;text-align:center;color:#ff6b6b">Could not read repo. ' + (data && data.message ? data.message : '') + '</div>';
        return;
      }
      ghFileListData = data.files || [];
      if (!ghFileListData.length){
        listEl.innerHTML = '<div style="padding:10px;text-align:center;color:var(--text-faint)">No files found.</div>';
        return;
      }
      listEl.innerHTML = ghFileListData.map(f =>
        '<div style="display:flex;justify-content:space-between;align-items:center;padding:6px 10px;border-bottom:1px solid var(--border-soft);cursor:pointer" onclick="ghFileOpen(\'' + escapeJs(f.path) + '\')">' +
          '<span style="font-family:ui-monospace,Menlo,Consolas,monospace;font-size:11.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:220px">' + escapeHtml(f.path) + '</span>' +
          '<span style="font-size:10.5px;color:var(--text-faint);flex:0 0 auto">' + (f.size > 1000 ? (f.size/1000).toFixed(1) + 'kb' : f.size + 'b') + '</span>' +
        '</div>'
      ).join('');
    })
    .catch(() => {
      if (statusEl) statusEl.textContent = '';
      listEl.innerHTML = '<div style="padding:10px;text-align:center;color:#ff6b6b">Could not reach GitHub.</div>';
    });
}

function ghFileOpen(path){
  const editor = $('ghFileEditor');
  const listEl = $('ghFileList');
  const statusEl = $('ghFileStatus');
  const filePrompt = $('ghFilePrompt');
  const pathEl = $('ghFilePath');
  const contentEl = $('ghFileContent');
  const resultEl = $('ghFileResult');
  if (!editor || !listEl) return;
  if (!(me && authProviders.github)) { toast('Connect GitHub first'); return; }
  ghCurrentFile = path;
  listEl.style.display = 'none';
  editor.style.display = 'block';
  if (filePrompt) filePrompt.style.display = 'none';
  if (pathEl) pathEl.textContent = path;
  if (contentEl) contentEl.value = '';
  if (resultEl) resultEl.textContent = '';
  if (statusEl) statusEl.textContent = 'Reading file…';
  credFetch('/api/github/file?repo=' + encodeURIComponent(ghStore.repo) + '&path=' + encodeURIComponent(path))
    .then(r => r.json().catch(() => null))
    .then(data => {
      if (statusEl) statusEl.textContent = '';
      if (!data || data.status !== 'success'){
        if (contentEl) contentEl.value = '';
        if (resultEl) resultEl.textContent = 'Could not read file. ' + (data && data.message ? data.message : '');
        return;
      }
      if (contentEl) contentEl.value = data.content || '';
    })
    .catch(() => {
      if (statusEl) statusEl.textContent = '';
      if (contentEl) contentEl.value = '';
    });
}

function ghFileClose(){
  const editor = $('ghFileEditor');
  const listEl = $('ghFileList');
  const filePrompt = $('ghFilePrompt');
  const resultEl = $('ghFileResult');
  if (editor) editor.style.display = 'none';
  if (listEl) listEl.style.display = 'block';
  if (filePrompt) filePrompt.style.display = 'none';
  if (resultEl) resultEl.textContent = '';
  ghCurrentFile = null;
  ghFileLoadList();
}

function ghFileEditOpen(){
  const editor = $('ghFileEditor');
  const filePrompt = $('ghFilePrompt');
  const resultEl = $('ghFileResult');
  if (!editor) return;
  editor.style.display = 'none';
  if (filePrompt) filePrompt.style.display = 'block';
  if (resultEl) resultEl.textContent = '';
}

function ghFileEditGenerate(){
  const promptEl = $('ghEditPrompt');
  const filePrompt = $('ghFilePrompt');
  const editor = $('ghFileEditor');
  const resultEl = $('ghFileResult');
  const contentEl = $('ghFileContent');
  const repo = ghStore.repo || '';
  const path = ghCurrentFile;
  if (!path){ toast('No file open'); return; }
  if (!(me && authProviders.github)) { toast('Connect GitHub first'); return; }
  const instruction = (promptEl && promptEl.value || '').trim();
  if (!instruction){ toast('Tell Vector what to change'); return; }
  if (!contentEl) return;
  const content = contentEl.value;
  if (!content){ toast('File is empty'); return; }
  filePrompt && (filePrompt.style.display = 'none');
  if (resultEl) resultEl.textContent = 'Vector is rewriting the file…';
  credFetch('/api/github/edit', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ repo: repo, path: path, instruction: instruction, content: content, language: '' })
  })
  .then(r => r.json().catch(() => null))
  .then(data => {
    if (!data || data.status !== 'success'){
      if (resultEl) resultEl.textContent = 'Edit failed. ' + (data && data.message ? data.message : 'The AI could not rewrite the file.');
      editor && (editor.style.display = 'block');
      return;
      }
    if (contentEl) contentEl.value = data.content || '';
    if (resultEl) resultEl.textContent = 'File rewritten. Press "Save to GitHub" to commit the change.';
    editor && (editor.style.display = 'block');
  })
  .catch(() => {
    if (resultEl) resultEl.textContent = 'Could not reach the editor.';
    editor && (editor.style.display = 'block');
  });
}

function ghFileSave(){
  const contentEl = $('ghFileContent');
  const resultEl = $('ghFileResult');
  const repo = ghStore.repo || '';
  const path = ghCurrentFile;
  if (!path){ toast('No file open'); return; }
  if (!(me && authProviders.github)) { toast('Connect GitHub first'); return; }
  const content = (contentEl && contentEl.value || '').trim();
  if (!content){ toast('File is empty'); return; }
  if (resultEl) resultEl.textContent = 'Saving to GitHub…';
  credFetch('/api/github/save', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ repo: repo, path: path, content: content, message: 'Update with Vector AI' })
  })
  .then(r => r.json().catch(() => null))
  .then(data => {
    if (!data || data.status !== 'success'){
      if (resultEl) resultEl.textContent = 'Save failed. ' + (data && data.message ? data.message : 'Could not save to GitHub.');
      return;
    }
    if (resultEl) resultEl.textContent = 'Saved to GitHub ✅ ' + (data.url || '');
    toast('File saved to GitHub');
  })
  .catch(() => {
    if (resultEl) resultEl.textContent = 'Could not reach GitHub.';
  });
}


function clearChatHistory(){
  if (!confirm('Clear the whole chat? This cannot be undone.')) return;
  turns = [];
  attachments = [];
  paintAttachments();
  $('messages').innerHTML = '';
  $('messages').style.display = 'none';
  $('hero').style.display = '';
  $('suggestions') && ($('suggestions').style.display = '');
  writeLS(LS.chat, null);
  toast('Chat cleared');
}

function resetMemory(){
  if (!confirm('Forget my name, age, and notes? This cannot be undone.')) return;
  memory = {};
  gateAnswers = { name: '', age: '', build: '', done: false };
  notes = [];
  writeLS(LS.mem, memory);
  writeLS(GATE_LS, gateAnswers);
  writeLS(LS.notes, notes);
  paintAccount();
  paintMemoryBadge();
  toast('Memory reset');
}

function clearSavedFiles(){
  attachments = [];
  paintAttachments();
  toast('Saved files cleared');
}

function viewSessions(){
  toast('Sessions are managed on the server. Sign out here to leave this browser.');
}


function authAction(){
  if (me) signOut();
  else openGate();
}

async function signOut(){
  try { await credFetch('/auth/logout', { method: 'POST' }); } catch (e) {}
  me = null;
  paintAccount();
  toast('Signed out');
}

function toggleAcctMenu(e){
  if (e) e.stopPropagation();
  $('acctMenu').classList.toggle('open');
}
function closeAcctMenu(){ $('acctMenu').classList.remove('open'); }

document.addEventListener('click', e => {
  const menu = $('acctMenu');
  if (menu.classList.contains('open') && !menu.contains(e.target)) closeAcctMenu();
});

/* ------------------------------------------------------------------ */
/* sidebar escape                                                      */
/* ------------------------------------------------------------------ */
function syncSide(){
  const closed = sidebar.classList.contains('hidden');
  const scrim = $('sideScrim');
  if (scrim) scrim.classList.toggle('open', !closed && window.innerWidth <= 900);
  document.body.classList.toggle('side-open', !closed);
}

function closeSidebar(){
  sidebar.classList.add('hidden');
  syncSide();
}

function closeSidebarOnMobile(){
  if (window.innerWidth <= 900) closeSidebar();
}

window.addEventListener('resize', syncSide);

/* ----------------------------- github remember helper ----------------------------- */
function rememberGh(){
  return !!(ghStore && ghStore.remember);
}

/* ----------------------------- agents ---------------------------- */
const AGENTS = [
  { id:'chat', name:'Agent', tip:'General help, calm and clear' },
  { id:'code', name:'Code', tip:'Write, change, and explain code' },
  { id:'debug', name:'Debug', tip:'Find why things break' },
  { id:'review', name:'Review', tip:'Review your code and suggest fixes' },
  { id:'diagram', name:'Diagram', tip:'Draw architecture and flow pictures' },
  { id:'image', name:'Image', tip:'Make and edit pictures' }
];

function openAgents(){
  const menu = $('agentsMenu');
  if (!menu) return;
  menu.classList.toggle('open');
}

function chooseAgent(id){
  mode = id;
  $('modeLabel').textContent = (AGENTS.find(a => a.id === id) || {}).name || 'Agent';
  setGreeting(mode);
  const a = AGENTS.find(x => x.id === id);
  toast('Using Agent: ' + (a ? a.name : 'Agent') + (a && a.tip ? ' — ' + a.tip : ''));
  closeAgents();
}

function closeAgents(){
  const menu = $('agentsMenu');
  if (menu) menu.classList.remove('open');
}

document.addEventListener('click', e => {
  if (e.target && e.target.closest && !e.target.closest('#agentsBtn') && !e.target.closest('#agentsMenu')) closeAgents();
});

/* ------------------------------------------------------------------ */
/* sign-in questions and buttons                                       */
/* ------------------------------------------------------------------ */
const GATE_LS = 'vector.gate.v1';
let gateAnswers = { name: '', age: '', build: '', done: false };

function loadGateState(){
  const saved = readLS(GATE_LS, null);
  if (saved && typeof saved === 'object') gateAnswers = Object.assign(gateAnswers, saved);

  const nameEl = $('gName');
  const ageEl = $('gAge');
  const buildEl = $('gBuild');
  if (nameEl) nameEl.value = gateAnswers.name || memory.name || '';
  if (ageEl) ageEl.value = gateAnswers.age || memory.age || '';
  if (buildEl) buildEl.value = gateAnswers.build || '';
}

function showGateStep(step){
  const ask = $('gateAsk');
  const signin = $('gateSignin');
  if (!ask || !signin) return;
  ask.style.display = step === 'ask' ? 'block' : 'none';
  signin.style.display = step === 'signin' ? 'block' : 'none';
}

function paintGateNote(provider){
  const note = $('gateNote');
  if (!note) return;

  if (me){
    note.textContent = 'Signed in as ' + (me.name || me.login || 'you') +
      ' with ' + providerLabel(me.provider) + ' ✅';
    return;
  }

  const missing = ['github', 'google'].filter(p => !authProviders[p]);
  if (!missing.length){
    note.textContent = 'Both buttons are ready. Pick whichever account you like. 👇';
    return;
  }
  if (provider && !authProviders[provider]){
    note.textContent = providerLabel(provider) + ' sign-in is not switched on: the app owner still has to add ' +
      (provider === 'google' ? 'GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET' : 'GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET') +
      ' on the server. You can still use Vector without signing in.';
    return;
  }
  if (missing.length === 2){
    note.textContent = 'Sign-in is not switched on yet. The app owner still has to add GitHub or Google keys on the server. You can still use Vector without signing in.';
    return;
  }
  note.textContent = providerLabel(missing[0]) + ' sign-in needs keys on the server, but ' +
    providerLabel(missing[0] === 'github' ? 'google' : 'github') + ' is ready to use.';
}

function openGateAsk(){
  loadGateState();
  showGateStep('ask');
}

function saveGateAnswers(){
  const name = ($('gName').value || '').trim();
  const age = ($('gAge').value || '').trim();
  const build = ($('gBuild').value || '').trim();

  if (!name){ toast('Tell me your name first 🙂'); $('gName').focus(); return; }

  memory.name = name;
  if (age) memory.age = age;
  if (build) memory.about = build;
  writeLS(LS.mem, memory);

  gateAnswers = { name: name, age: age, build: build, done: true };
  writeLS(GATE_LS, gateAnswers);

  notes = notes.filter(n => n.indexOf('Wants to build:') !== 0);
  if (build) notes.unshift('Wants to build: ' + build);
  notes = notes.slice(0, 20);
  writeLS(LS.notes, notes);

  paintMemoryBadge();
  paintAccount();
  showGateStep('signin');
  toast('Thanks ' + name + ' 👋 I will remember that');
}

function skipGateQuestions(){
  gateAnswers.done = true;
  writeLS(GATE_LS, gateAnswers);
  showGateStep('signin');
}

/* ------------------------------------------------------------------ */
/* live voice                                                          */
/* ------------------------------------------------------------------ */
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let liveOn = false;
let recState = 'idle';
let rec = null;
let micTapCount = 0;
let micTimer = null;
let micStream = null;
let camStream = null;
let soundActive = false;
let soundAnim = null;

function openLive(){
  closeAcctMenu();
  closeDrawer();
  liveOn = true;
  $('liveAnswer').textContent = '';
  $('live').classList.add('open');
  micTapCount = 0;
  if (micTimer) clearTimeout(micTimer);
  micTimer = null;
  soundActive = false;
  if (soundAnim) clearInterval(soundAnim);
  soundAnim = null;
  $('liveStatus').textContent = SR
    ? 'Tap the circle twice to use the microphone.'
    : 'This browser has no voice input, so type below and Vector will answer out loud.';
  $('liveTools').innerHTML = liveToolsHtml();
  $('liveCamWrap').classList.remove('on');
  $('soundBar').classList.remove('on');
  stopRec();
  stopSound();
  if (micStream) { micStream.getTracks().forEach(t => t.stop()); micStream = null; }
  if (camStream) { camStream.getTracks().forEach(t => t.stop()); camStream = null; }
  $('liveCamVideo').srcObject = null;
}

function closeLive(){
  liveOn = false;
  $('live').classList.remove('open');
  stopRec();
  stopSound();
  if (micStream) { micStream.getTracks().forEach(t => t.stop()); micStream = null; }
  if (camStream) { camStream.getTracks().forEach(t => t.stop()); camStream = null; }
  $('liveCamVideo').srcObject = null;
  $('liveCamWrap').classList.remove('on');
  if ('speechSynthesis' in window){
    try { speechSynthesis.cancel(); } catch (e) {}
  }
}

function setOrb(on){ $('liveOrb').classList.toggle('rec', !!on); }

function liveToggle(){
  if (recState === 'listening'){
    stopRec();
    $('liveStatus').textContent = 'Paused. Tap the circle again to resume.';
    return;
  }
  handleMicTap();
}

function handleMicTap(){
  micTapCount++;
  if (micTapCount === 1){
    $('liveStatus').textContent = 'Tap the circle one more time to turn on the microphone.';
    if (micTimer) clearTimeout(micTimer);
    micTimer = setTimeout(() => { micTapCount = 0; $('liveStatus').textContent = SR ? 'Tap the circle twice to use the microphone.' : 'This browser has no voice input.'; }, 1400);
    return;
  }
  if (micTapCount === 2){
    if (micTimer) clearTimeout(micTimer);
    micTapCount = 0;
    startMic();
  }
}

function startMic(){
  liveMicEnabled = true;
  if (!SR){
    $('liveStatus').textContent = 'This browser has no voice input. Type below instead.';
    $('liveText').focus();
    return;
  }
  if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia){
    navigator.mediaDevices.getUserMedia({ audio: true })
      .then(stream => { micStream = stream; beginListening(); })
      .catch(err => {
        if (err.name === 'NotAllowedError' || err.name === 'PermissionDeniedError'){
          $('liveStatus').textContent = 'Microphone is blocked. Allow it in the browser, or type below.';
        } else {
          $('liveStatus').textContent = 'I could not start the microphone. Type below instead.';
        }
      });
  } else {
    beginListening();
  }
}

function beginListening(){
  try { rec = new SR(); } catch (e) { $('liveStatus').textContent = 'I could not start the microphone.'; return; }
  rec.lang = 'en-IN';
  rec.interimResults = true;
  rec.continuous = false;
  rec.onstart = () => { recState = 'listening'; setOrb(true); startSound(); $('liveStatus').textContent = 'Listening…'; };
  rec.onresult = ev => {
    let said = '';
    for (let i = 0; i < ev.results.length; i++) said += ev.results[i][0].transcript;
    $('liveStatus').textContent = said;
    const last = ev.results[ev.results.length - 1];
    if (last && last.isFinal){
      stopRec();
      stopSound();
      liveSend(said);
    }
  };
  rec.onerror = ev => {
    stopRec();
    stopSound();
    setOrb(false);
    recState = 'idle';
    $('liveStatus').textContent = ev.error === 'not-allowed'
      ? 'Microphone is blocked. Allow it in the browser, or type below.'
      : 'I did not catch that — tap the circle twice and try again.';
  };
  rec.onend = () => { setOrb(false); if (recState === 'listening') recState = 'idle'; };
  try { rec.start(); } catch (e) { $('liveStatus').textContent = 'Tap the circle twice to start listening.'; }
}

function stopRec(){
  if (rec){
    try { rec.onend = null; rec.stop(); } catch (e) {}
    rec = null;
  }
  recState = 'idle';
  setOrb(false);
}

function liveToolsHtml(){
  return '<div class="live-tools">' +
    '<button class="live-tool" id="liveMicBtn" title="Microphone (tap twice)">' +
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="22"/></svg>' +
    '</button>' +
    '<button class="live-tool" id="liveCamBtn" title="Camera">' +
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M23 7 16 12 23 17 23 7Z"/><rect x="1" y="5" width="14" height="14" rx="2"/></svg>' +
    '</button>' +
    '</div>' +
    '<div class="sound-bar" id="soundBar">' +
      '<i></i><i></i><i></i><i></i><i></i><i></i>' +
    '</div>' +
    '<div class="live-cam-wrap" id="liveCamWrap">' +
      '<video id="liveCamVideo" autoplay playsinline muted></video>' +
      '<button class="set-btn" id="liveCamOff" style="margin-top:8px">Turn off camera</button>' +
    '</div>' +
    '<div class="live-hint">Tap the circle twice for the mic. Turn on the camera to include a photo with your voice note.</div>';
}

function startSound(){
  if (soundActive) return;
  soundActive = true;
  $('soundBar').classList.add('on');
  const bars = $('soundBar').querySelectorAll('i');
  if (soundAnim) clearInterval(soundAnim);
  soundAnim = setInterval(() => {
    bars.forEach((b, i) => {
      const h = 3 + Math.floor(Math.random() * 22);
      b.style.height = h + 'px';
      b.style.opacity = 0.4 + Math.random() * 0.6;
    });
  }, 90);
}

function stopSound(){
  soundActive = false;
  if (soundAnim) clearInterval(soundAnim);
  soundAnim = null;
  $('soundBar').classList.remove('on');
  const bars = $('soundBar').querySelectorAll('i');
  bars.forEach(b => { b.style.height = '4px'; b.style.opacity = '0.4'; });
}

function startCamera(){
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia){
    toast('This browser cannot use the camera');
    return;
  }
  $('liveCamBtn').disabled = true;
  navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user' } })
    .then(stream => {
      camStream = stream;
      $('liveCamVideo').srcObject = stream;
      $('liveCamWrap').classList.add('on');
      $('liveCamBtn').classList.add('on');
      $('liveCamBtn').disabled = false;
      toast('Camera on — your photo will be included');
    })
    .catch(err => {
      $('liveCamBtn').disabled = false;
      if (err.name === 'NotAllowedError' || err.name === 'PermissionDeniedError'){
        toast('Camera is blocked. Allow it in the browser, or turn it off.');
      } else {
        toast('I could not start the camera.');
      }
    });
}

function stopCamera(){
  if (camStream){ camStream.getTracks().forEach(t => t.stop()); camStream = null; }
  $('liveCamVideo').srcObject = null;
  $('liveCamWrap').classList.remove('on');
  const camBtn = $('liveCamBtn');
  if (camBtn) camBtn.classList.remove('on');
}

function liveToggleMic(){
  if (recState === 'listening'){
    liveMicEnabled = false;
    stopRec(); stopSound();
    $('liveMicBtn').classList.remove('on');
    $('liveStatus').textContent = 'Paused. Tap the circle again to resume.';
    return;
  }
  handleMicTap();
}

$('liveMicBtn') && ($('liveMicBtn').onclick = liveToggleMic);
$('liveCamBtn') && ($('liveCamBtn').onclick = () => {
  if ($('liveCamWrap').classList.contains('on')){ stopCamera(); toast('Camera off'); }
  else { startCamera(); }
});
$('liveCamOff') && ($('liveCamOff').onclick = () => { stopCamera(); toast('Camera off'); });

async function liveSend(text){
  const question = String(text || '').trim();
  if (!question) return;
  $('liveText').value = '';
  $('liveStatus').textContent = 'Thinking…';
  $('liveAnswer').textContent = '';
  stopSound();
  let imageData = null;
  if (camStream){
    try {
      const track = camStream.getVideoTracks()[0];
      if (track){
        const blob = new Blob([], { type: 'video/webm' });
        const recorder = new MediaRecorder(track, { mimeType: MediaRecorder.isTypeSupported('video/webm;codecs=vp8') ? 'video/webm;codecs=vp8' : 'video/webm' });
        const chunks = [];
        recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
        recorder.onstop = () => {
          const b = new Blob(chunks, { type: recorder.mimeType });
          const fr = new FileReader();
          fr.onload = () => { imageData = fr.result.split(',')[1] || null; };
          fr.readAsDataURL(b);
        };
        recorder.start();
        setTimeout(() => { try { recorder.stop(); } catch (e) {} }, 180);
      }
    } catch (e) { imageData = null; }
  }
  ensureChat(question);
  turns.push({ role: 'user', content: question });
  syncChat();
  try {
    const body = { prompt: STYLE + '\n\nAnswer fully, in clear plain sentences that are easy to hear. Question: ' + question };
    if (imageData){ body.images = [{ mime_type: 'image/png', data: imageData }]; }
    const res = await credFetch('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (!res.ok){
      const detail = data && data.detail;
      $('liveStatus').textContent = (detail && (detail.message || detail.error)) || 'The server did not answer.';
      return;
    }
    const answer = (data && (data.response || data.output || data.message)) || 'No answer came back.';
    $('liveAnswer').innerHTML = plainRender(answer);
    $('liveStatus').textContent = 'Tap the circle to talk again.';
    turns.push({ role: 'assistant', content: String(answer) });
    syncChat();
    paintThread();
    speakOut(answer, () => { if (liveOn && liveMicEnabled) startMic(); });
  } catch (e) {
    $('liveStatus').textContent = 'I could not reach the server just now.';
  }
}

let liveMicEnabled = false;
function speakOut(text, done){
  if (!('speechSynthesis' in window)){ if (done) done(); return; }
  const clean = String(text)
    .replace(/[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/gu, '')
    .replace(/[•*#`]/g, '');
  const sentences = clean.match(/[^.!?\n]+[.!?]*\s*|\n+/g) || [clean];
  const chunks = [];
  let cur = '';
  sentences.forEach(x => {
    if (cur && (cur + x).length > 220){ chunks.push(cur); cur = x; } else { cur += x; }
  });
  if (cur.trim()) chunks.push(cur);
  speechSynthesis.cancel();
  const voice = speechSynthesis.getVoices().find(v => /orion/i.test(v.name));
  let i = 0;
  const next = () => {
    if (i >= chunks.length){ if (done) done(); return; }
    const u = new SpeechSynthesisUtterance(chunks[i++]);
    if (voice) u.voice = voice;
    u.onend = next;
    u.onerror = next;
    speechSynthesis.speak(u);
  };
  next();
}
/* ----------------------------- settings wiring ----------------------------- */
function bindSetRows(name){
  const nav = $('setNav');
  const main = $('setMain');
  if (!nav || !main) return;
  nav.onclick = (e) => { const b = e.target.closest('[data-set-id]'); if (!b) return; selectSection(b.getAttribute('data-set-id')); };
  const item = readLS('vector.settings.v1', {});
  selectSection(item.section || 'General');
}

function stAccentsPick(value){
  const shades = ['#ffffff','#60a5fa','#22d3ee','#34d399','#fbbf24','#fb923c','#f87171','#a78bfa'];
  const wrap = $('stAccents');
  if (!wrap) return;
  wrap.innerHTML = shades.map(c => '<span class="swatch' + (c.toLowerCase() === value.toLowerCase() ? ' on' : '') + '" style="background:' + c + '" onclick="setAccent(\'' + c + '\')" />').join('');
}

function setAccent(value){
  writeLS('vector.settings.v1', Object.assign({}, readLS('vector.settings.v1', {}), { accent: value }));
  applySettings();
  stAccentsPick(value);
  toast('Accent colour saved');
}

function applySettings(){
  const item = readLS('vector.settings.v1', {});
  const theme = item.theme || 'System';
  const accent = item.accent || '#ffffff';
  document.documentElement.setAttribute('data-theme', theme === 'System' ? 'dark' : theme.toLowerCase());
  document.documentElement.style.setProperty('--accent', accent);
}

function setTheme(value){
  writeLS('vector.settings.v1', Object.assign({}, readLS('vector.settings.v1', {}), { theme: value }));
  applySettings();
  toast('Theme applied');
}

function setLang(value){
  writeLS('vector.settings.v1', Object.assign({}, readLS('vector.settings.v1', {}), { language: value }));
  toast('Language set to ' + value);
}

function setVoice(value){
  writeLS('vector.settings.v1', Object.assign({}, readLS('vector.settings.v1', {}), { voice: value }));
  toast('Voice: ' + value);
}

function bindSettingsButton(){
  const button = $('acctSettingsBtn');
  if (!button || button.dataset.bound === '1') return;
  button.dataset.bound = '1';
  button.addEventListener('click', function(event){
    event.preventDefault();
    event.stopPropagation();
    openSettings();
  });
}

function showVectorSettings(){
  const menu = document.getElementById('acctMenu');
  const title = document.getElementById('drawerTitle');
  const body = document.getElementById('drawerBody');
  const drawer = document.getElementById('drawer');
  const scrim = document.getElementById('scrim');
  if (menu) menu.classList.remove('open');
  if (title) title.textContent = 'Settings';
  if (drawer) { drawer.classList.add('settings-fullscreen'); drawer.classList.add('open'); }
  if (scrim) scrim.classList.add('open');
  if (!body) return;
  try {
    body.dataset.setOpen = '1';
    body.innerHTML = settingsTemplate();
    paintSettings();
  } catch (error) {
    console.error('Settings panel error:', error);
    body.innerHTML = '<p class="hint">Settings panel could not load. Please reload Vector and try again.</p>';
  }
}

function openSettings(){
  closeAcctMenu();
  const title = $('drawerTitle');
  const body = $('drawerBody');
  if (!title || !body) return;
  title.textContent = 'Settings';
  body.dataset.setOpen = '1';
  body.innerHTML = '<div class="settings-card"><div class="settings-main">Loading settings…</div></div>';
  const drawer = $('drawer');
  if (drawer) drawer.classList.add('settings-fullscreen');
  openDrawer();
  try {
    body.innerHTML = settingsTemplate();
    paintSettings();
  } catch (error) {
    console.error('Vector Settings failed to render:', error);
    body.innerHTML = '<div class="settings-card"><div class="settings-main"><h3>Settings could not load</h3><p id="settingsRenderError" style="white-space:pre-wrap;overflow-wrap:anywhere"></p><button type="button" class="set-btn" onclick="openSettings()">Try again</button></div></div>';
    const errorText = document.getElementById('settingsRenderError');
    if (errorText) errorText.textContent = (error && error.message) ? error.message : String(error || 'Unknown settings error');
  }
}

function closeSettings(){
  const drawer = $('drawer');
  if (drawer) drawer.classList.remove('settings-fullscreen');
  const body = $('drawerBody');
  if (body) body.dataset.setOpen = '';
  closeDrawer();
}

/* ----------------------------- settings template ----------------------------- */
const SET_SECTIONS = [
  { id:'General', label:'General' },
  { id:'Personalization', label:'Personalization' },
  { id:'Apps', label:'Apps & connectors' },
  { id:'GrowthAgency', label:'Growth Agency' },
  { id:'Data', label:'Data controls' },
  { id:'Security', label:'Security' },
  { id:'Account', label:'Account' },
  { id:'Parental', label:'Parental controls' }
];

function settingsTemplate(){
  return '<div class="settings-card">' +
    '<button class="icon-btn settings-close" onclick="closeSettings()" title="Close settings">' +
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="m6 6 12 12M18 6 6 18"/></svg>' +
    '</button>' +
    '<nav class="settings-nav" id="setNav">' +
      SET_SECTIONS.map(s => '<button data-set-id="' + s.id + '">' + s.label + '</button>').join('') +
    '</nav>' +
    '<div class="settings-main" id="setMain"><div class="set-note">Loading your settings…</div></div>' +
  '</div>';
}

function paintSettings(){
  const nav = $('setNav');
  const main = $('setMain');
  if (!nav || !main) throw new Error('Settings navigation or content area is missing.');
  nav.onclick = (e) => {
    const button = e.target.closest('[data-set-id]');
    if (button) selectSection(button.getAttribute('data-set-id'));
  };
  const saved = readLS('vector.settings.v1', {});
  const initial = SET_SECTIONS.some(section => section.id === saved.section) ? saved.section : 'General';
  selectSection(initial);
  if (!main.innerHTML.trim()) selectSection('General');
}

let currentSetSection = null;

function selectSection(id){
  currentSetSection = id;
  const nav = $('setNav');
  if (nav){
    nav.querySelectorAll('button[data-set-id]').forEach(b => b.classList.toggle('active', b.getAttribute('data-set-id') === id));
  }
  const main = $('setMain');
  if (!main) return;
  writeLS('vector.settings.v1', Object.assign({}, readLS('vector.settings.v1', {}), { section: id }));
  const item = readLS('vector.settings.v1', {});
  const render = {
    'General': () => '<div class="set-group">' +
      '<div class="set-row set-wide"><div><div class="lbl">Name</div><span class="sub">What Vector calls you</span></div>' +
        '<input type="text" id="stName" value="' + (memory.name || '') + '" placeholder="Your name"></div></div>' +
      '<div class="set-row set-wide"><div><div class="lbl">How old are you?</div><span class="sub">Helps Vector give better answers</span></div>' +
        '<input type="text" id="stAge" value="' + (memory.age || '') + '" placeholder="e.g. 12"></div></div>' +
      '<div class="set-row set-wide"><div><div class="lbl">About you</div><span class="sub">Anything you want Vector to know</span></div>' +
        '<textarea id="stAbout" rows="3" placeholder="e.g. I like building games">' + (memory.about || '') + '</textarea></div></div>' +
      '<div class="set-row set-wide"><div><div class="lbl">Language</div><span class="sub">The language Vector uses with you</span></div>' +
        '<select id="stLang">' +
          '<option value="English"' + (item.language === 'English' ? ' selected' : '') + '>English</option>' +
          '<option value="Hindi"' + (item.language === 'Hindi' ? ' selected' : '') + '>Hindi</option>' +
          '<option value="Tamil"' + (item.language === 'Tamil' ? ' selected' : '') + '>Tamil</option>' +
        '</select></div></div>' +
      '<div class="set-row"><div><div class="lbl">Start Vector when you open the page</div><span class="sub">Opens the chat right away</span></div>' +
        '<label class="switch"><input type="checkbox" id="stAutoStart" ' + (item.auto_start ? 'checked' : '') + '><i></i></label></div></div>' +
      '<div class="set-row"><div><div class="lbl">Play sound when Vector answers</div><span class="sub">A small beep when it is done</span></div>' +
        '<label class="switch"><input type="checkbox" id="stSound" ' + (item.sound_on ? 'checked' : '') + '><i></i></label></div></div>' +
    '</div>' +
    '<button class="set-btn" onclick="saveGeneral()">Save changes</button>',
    'Personalization': () => '<div class="set-group">' +
      '<div class="set-row set-wide"><div><div class="lbl">Theme</div><span class="sub">Light, dark, or follow your device</span></div>' +
        '<select id="stTheme">' +
          '<option value="System"' + (item.theme === 'System' ? ' selected' : '') + '>System default</option>' +
          '<option value="Dark"' + (item.theme === 'Dark' ? ' selected' : '') + '>Dark</option>' +
          '<option value="Light"' + (item.theme === 'Light' ? ' selected' : '') + '>Light</option>' +
        '</select></div></div>' +
      '<div class="set-row set-wide"><div><div class="lbl">Accent colour</div><span class="sub">The blue-purple in buttons and bars</span></div>' +
        '<div class="swatches" id="stAccents"></div></div>' +
      '<div class="set-row set-wide"><div><div class="lbl">How Vector sounds</div><span class="sub">Friendly, calm, and clear for you</span></div>' +
        '<select id="stVoice">' +
          '<option value="Friendly"' + (item.voice === 'Friendly' ? ' selected' : '') + '>Friendly</option>' +
          '<option value="Calm"' + (item.voice === 'Calm' ? ' selected' : '') + '>Calm</option>' +
          '<option value="Curious"' + (item.voice === 'Curious' ? ' selected' : '') + '>Curious</option>' +
        '</select></div></div>' +
      '<div class="set-row"><div><div class="lbl">Show suggestion chips at the start</div><span class="sub">Quick ideas when you open a chat</span></div>' +
        '<label class="switch"><input type="checkbox" id="stChips" ' + (item.show_chips !== false ? 'checked' : '') + '><i></i></label></div></div>' +
    '</div>' +
    '<button class="set-btn" type="button" id="stPersonalizationSave">Save personalization</button>' +
    '<div class="set-note">Your accent, theme, and voice are saved on this device only.</div>',
    'Apps': () => '<div class="set-group">' +
      '<div class="set-row set-wide"><div><div class="lbl">GitHub</div><span class="sub">Edit files in your GitHub repos and let Vector learn about you from GitHub.</span></div>' +
        '<button class="set-btn" id="ghConnectBtn">' +
          ((authProviders.github && me) ? 'Connected' : 'Connect GitHub') +
        '</button></div></div>' +
      '<div class="set-row set-wide"><div><div class="lbl">Google</div><span class="sub">Sign in with your Google account.</span></div>' +
        '<button class="set-btn" id="glConnectBtn">' +
          ((authProviders.google && me) ? 'Connected' : 'Connect Google') +
        '</button></div></div>' +
      '<div class="set-row"><div><div class="lbl">Remember GitHub on this browser</div><span class="sub">Keep your GitHub repo bound to this browser</span></div>' +
        '<label class="switch"><input type="checkbox" id="stGhRemember" ' + (ghStore && ghStore.remember ? 'checked' : '') + '><i></i></label></div></div>' +
    '</div>' +
    '<div class="set-note">GitHub and Google are used only to sign you in and make the features you choose work.</div>',
    'GrowthAgency': () => '<div class="set-group">' +
      '<div class="set-row set-wide"><div><div class="lbl">Automatic bug-fix policy</div><span class="sub">Choose how Vector handles bugs in projects linked to your account.</span></div>' +
        '<select id="stBugFixMode" disabled><option value="approval" selected>Ask for approval (default)</option><option value="automatic">Automatic fixes</option></select></div></div>' +
      '<div class="set-note" id="stBugFixStatus">Loading your saved Growth Agency preference…</div>' +
      '<button class="set-btn" id="stBugFixSave" disabled onclick="saveGrowthAgencyAutomationSettings()">Save automation setting</button>' +
      '<div class="set-note">Approval mode lets Vector diagnose issues and prepare/test a fix, then asks before deployment. Automatic mode is a preference for future automation; production deployments must still pass safety checks.</div>',
    'Data': () => '<div class="set-group">' +
      '<div class="set-row set-wide"><div><div class="lbl">Clear chat history</div><span class="sub">Start fresh. This cannot be undone.</span></div>' +
        '<button class="set-btn danger" onclick="clearChatHistory()">Clear history</button></div></div>' +
      '<div class="set-row set-wide"><div><div class="lbl">Reset memory</div><span class="sub">Forget your name, age, and notes.</span></div>' +
        '<button class="set-btn danger" onclick="resetMemory()">Reset memory</button></div></div>' +
      '<div class="set-row set-wide"><div><div class="lbl">Delete saved files</div><span class="sub">Remove files you attached before.</span></div>' +
        '<button class="set-btn danger" onclick="clearSavedFiles()">Clear files</button></div></div>' +
    '</div>' +
    '<div class="set-note">Your chats are kept on this device and in your signed-in account when you sign in.</div>',
    'Security': () => '<div class="set-group">' +
      '<div class="set-row set-wide"><div><div class="lbl">Sign-in key</div><span class="sub">' +(me ? providerLabel(me.provider) + ' is connected. ' : '') +
          'Only you can sign in on this browser.</div></div>' +
        '<button class="set-btn" onclick="viewSessions()">Manage sessions</button></div></div>' +
      '<div class="set-row"><div><div class="lbl">Two-step sign-in</div><span class="sub">Extra protection when you sign in.</span></div>' +
        '<label class="switch"><input type="checkbox" id="st2fa" ' + (item.twofa ? 'checked' : '') + '><i></i></label></div></div>' +
      '<div class="set-row"><div><div class="lbl">Lock Vector after inactivity</div><span class="sub">Ask for sign-in again after a while.</span></div>' +
        '<label class="switch"><input type="checkbox" id="stLock" ' + (item.lock_after ? 'checked' : '') + '><i></i></label></div></div>' +
    '</div>' +
    '<div class="set-note">Your sign-in is protected by ' + providerLabel(me && me.provider) + '.</div>',
    'Account': () => '<div class="set-group">' +
      '<div class="set-row set-wide"><div><div class="lbl">Signed in as</div><span class="sub">Your account on this browser</span></div>' +
        '<div style="font-size:13px">' + (me ? (me.name || me.login) + ' (' + providerLabel(me.provider) + ')' : 'Signed out') + '</div></div></div>' +
      '<div class="set-row set-wide"><div><div class="lbl">Email</div><span class="sub">The email on your account</span></div>' +
        '<div style="font-size:13px">' + (me && me.email ? me.email : '—') + '</div></div></div>' +
      '<div class="set-row set-wide"><div><div class="lbl">Plan</div><span class="sub">Free</span></div>' +
        '<div style="font-size:13px">Free</div></div></div>' +
    '</div>' +
    '<div class="set-note">Your account is kept safe by your sign-in provider.</div>',
    'Parental': () => '<div class="set-group">' +
      '<div class="set-row set-wide"><div><div class="lbl">Parental controls</div><span class="sub">Help keep things safe when you are younger.</span></div>' +
        '<label class="switch"><input type="checkbox" id="stParental" ' + (item.parental ? 'checked' : '') + '><i></i></label></div></div>' +
      '<div class="set-row set-wide"><div><div class="lbl">Who can message you</div><span class="sub">Only people you know.</span></div>' +
        '<select id="stWhoCanMessage">' +
          '<option value="Everyone"' + (item.who_can_message === 'Everyone' ? ' selected' : '') + '>Everyone</option>' +
          '<option value="People you know"' + (item.who_can_message === 'People you know' ? ' selected' : '') + '>People you know</option>' +
          '<option value="No one"' + (item.who_can_message === 'No one' ? ' selected' : '') + '>No one</option>' +
        '</select></div></div>' +
      '<div class="set-row set-wide"><div><div class="lbl">Ask a parent before sharing</div><span class="sub">Vector will ask before sharing anything.</span></div>' +
        '<label class="switch"><input type="checkbox" id="stAskParent" ' + (item.ask_parent ? 'checked' : '') + '><i></i></label></div></div>' +
    '</div>' +
    '<div class="set-note">These settings help keep your experience safe.</div>',
  }[id] || (() => '<div class="set-note">This section is not ready yet.</div>');
  main.innerHTML = render();
  // wire accent re-paint after render
  if (id === 'Personalization'){
    stAccentsPick(item.accent || '#ffffff');
    const theme = $('stTheme');
    if (theme) theme.addEventListener('change', () => setTheme(theme.value));
    const savePersonal = $('stPersonalizationSave');
    if (savePersonal) savePersonal.addEventListener('click', () => {
      const current = readLS('vector.settings.v1', {});
      writeLS('vector.settings.v1', Object.assign({}, current, {
        theme: theme ? theme.value : (current.theme || 'System'),
        voice: $('stVoice') ? $('stVoice').value : (current.voice || 'Friendly'),
        show_chips: $('stChips') ? $('stChips').checked : current.show_chips
      }));
      applySettings();
      toast('Personalization saved');
    });
  }
  if (id === 'GrowthAgency') loadGrowthAgencyAutomationSettings();
  // wire GitHub connect button
  const ghBtn = $('ghConnectBtn');
  if (ghBtn){
    ghBtn.onclick = () => { if (me && authProviders.github){ openGitHubDrawer(); } else { openGate(); showGateStep('signin'); paintGateNote('github'); toast('Connect GitHub to use this feature'); } };
  }
  const glBtn = $('glConnectBtn');
  if (glBtn){
    glBtn.onclick = () => { if (me && authProviders.google){ toast('Google is already connected'); } else { openGate(); showGateStep('signin'); paintGateNote('google'); toast('Connect Google to use this feature'); } };
  }
}

async function loadGrowthAgencyAutomationSettings(){
  const select = $('stBugFixMode');
  const status = $('stBugFixStatus');
  const save = $('stBugFixSave');
  if (!select || !status || !save) return;
  try {
    const response = await credFetch('/api/growth-agency/automation-settings');
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Sign in to load this setting.');
    select.value = data.bug_fix_mode === 'automatic' ? 'automatic' : 'approval';
    select.disabled = false;
    save.disabled = false;
    status.textContent = 'Saved for your signed-in account. Current mode: ' +
      (select.value === 'automatic' ? 'Automatic fixes' : 'Ask for approval') + '.';
  } catch (error) {
    select.disabled = true;
    save.disabled = true;
    status.textContent = error.message || 'Could not load your saved setting.';
  }
}

async function saveGrowthAgencyAutomationSettings(){
  const select = $('stBugFixMode');
  const status = $('stBugFixStatus');
  const save = $('stBugFixSave');
  if (!select || !status || !save) return;
  save.disabled = true;
  status.textContent = 'Saving your preference…';
  try {
    const response = await credFetch('/api/growth-agency/automation-settings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ bug_fix_mode: select.value })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Could not save your setting.');
    status.textContent = 'Saved to your account. Vector will use ' +
      (data.bug_fix_mode === 'automatic' ? 'Automatic fixes' : 'Ask for approval') +
      ' as the default policy for your projects.';
    toast('Growth Agency setting saved');
  } catch (error) {
    status.textContent = error.message || 'Could not save your setting.';
  } finally {
    save.disabled = false;
  }
}

function saveGeneral(){
  const name = ($('stName').value || '').trim();
  const age = ($('stAge').value || '').trim();
  const about = ($('stAbout').value || '').trim();
  const lang = ($('stLang').value || 'English');
  const autoStart = $('stAutoStart').checked;
  const sound = $('stSound').checked;
  if (name){ memory.name = name; } else { toast('Tell me your name first 🙂'); $('stName').focus(); return; }
  if (age) memory.age = age;
  if (about) memory.about = about;
  writeLS(LS.mem, memory);
  writeLS('vector.settings.v1', Object.assign(readLS('vector.settings.v1', {}), {
    language: lang, auto_start: autoStart, sound_on: sound
  }));
  gateAnswers.name = name; gateAnswers.age = age; gateAnswers.build = about;
  writeLS(GATE_LS, gateAnswers);
  paintAccount(); paintMemoryBadge();
  toast('Saved');
  setTimeout(() => selectSection('General'), 50);
}

/* ------------------------------------------------------------------ */
/* keyboard and boot                                                   */
/* ------------------------------------------------------------------ */
document.addEventListener('keydown', e => {
  if (e.key === 'Escape'){
    closeDrawer(); closeGate(); closeLive(); closeAcctMenu(); closeSidebar();
  }
});

function boot(){
  loadState();
  paintAttachments();
  paintProject();
  setGreeting(mode);
  autogrow();

  closeSidebarOnMobile();

  applySettings();
  ghStore = readLS('vector.github.v1', {}) || {};
  if (!ghStore) ghStore = { repo: '', remember: true, summary: '', name: '' };
  else ghStore = Object.assign({ repo: '', remember: true, summary: '', name: '' }, ghStore);
  loadAuth();
  loadProviders();
  loadGitHubState();
  ghBindDrawer();
  syncSide();
  paintHero();
  $('liveMicBtn') && ($('liveMicBtn').onclick = liveToggleMic);
  $('liveCamBtn') && ($('liveCamBtn').onclick = () => {
    if ($('liveCamWrap').classList.contains('on')){ stopCamera(); toast('Camera off'); }
    else { startCamera(); }
  });
  $('liveCamOff') && ($('liveCamOff').onclick = () => { stopCamera(); toast('Camera off'); });

  const params = new URLSearchParams(window.location.search);
  const auth = params.get('auth');
  const who = providerLabel(params.get('provider'));
  if (auth === 'ok'){
    toast('Signed in with ' + who + ' 🎉');
  } else if (auth === 'unconfigured'){
    openGate();
    showGateStep('signin');
    paintGateNote(params.get('provider'));
    toast(who + ' sign-in needs ' + who + ' keys on the server');
  } else if (auth === 'error'){
    openGate();
    showGateStep('signin');
    toast(who + ' sign-in did not finish — try again');
  }
  if (auth){
    params.delete('auth');
    params.delete('provider');
    const q = params.toString();
    window.history.replaceState({}, '', window.location.pathname + (q ? '?' + q : ''));
  }
}

boot();


/* ------------------------------------------------------------------ */
/* YouTube video upload from the Vector chat composer                  */
/* ------------------------------------------------------------------ */
let vectorYouTubeVideo = null;

function pickYouTubeVideo(){
  const picker = $('youtubeChatFile');
  if (picker) picker.click();
}

function onYouTubeVideoSelected(event){
  const file = event.target.files && event.target.files[0];
  event.target.value = '';
  if (!file) return;
  if (!file.type || file.type.indexOf('video/') !== 0){
    toast('Choose a video file.');
    return;
  }
  if (file.size > 64 * 1024 * 1024){
    toast('This first upload version supports videos up to 64 MB.');
    return;
  }
  vectorYouTubeVideo = file;
  $('ytUploadFileName').textContent = file.name + ' · ' + (file.size / (1024 * 1024)).toFixed(1) + ' MB';
  const base = file.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ').trim();
  $('ytUploadTitle').value = base.slice(0, 100);
  $('ytUploadDescription').value = '';
  $('ytUploadTags').value = '';
  $('ytUploadPrivacy').value = 'private';
  $('ytUploadStatus').textContent = '';
  $('ytUploadSubmit').disabled = false;
  $('ytUploadSubmit').textContent = 'Upload to YouTube';
  $('ytUploadModal').classList.add('open');
}

function closeYouTubeUpload(){
  const modal = $('ytUploadModal');
  if (modal) modal.classList.remove('open');
  const submit = $('ytUploadSubmit');
  if (submit) submit.disabled = false;
}

async function publishYouTubeFromChat(){
  if (!vectorYouTubeVideo){ toast('Choose a video first.'); return; }
  const title = ($('ytUploadTitle').value || '').trim();
  if (!title){ $('ytUploadStatus').textContent = 'Add a video title first.'; return; }
  const submit = $('ytUploadSubmit');
  const status = $('ytUploadStatus');
  submit.disabled = true;
  status.textContent = 'Uploading video to YouTube… Keep Vector open until the upload finishes.';
  const form = new FormData();
  form.append('video', vectorYouTubeVideo, vectorYouTubeVideo.name);
  form.append('title', title);
  form.append('description', $('ytUploadDescription').value || '');
  form.append('tags', $('ytUploadTags').value || '');
  form.append('privacy', $('ytUploadPrivacy').value || 'private');
  try{
    const response = await credFetch('/api/agency/publish/youtube-bundle', {method:'POST', body:form});
    let data = {};
    try{ data = await response.json(); }catch(e){}
    if (!response.ok){
      const detail = data.detail || data.message || ('YouTube returned HTTP ' + response.status);
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
    }
    const url = data.url || ('https://youtube.com/watch?v=' + data.video_id);
    status.innerHTML = 'YouTube accepted the upload. <a href="' + escapeAttr(url) + '" target="_blank" rel="noopener noreferrer" style="color:#fff;text-decoration:underline">Open video</a>. It may take time to finish processing.';
    vectorYouTubeVideo = null;
    submit.textContent = 'Uploaded';
  }catch(error){
    status.textContent = 'Upload failed: ' + (error && error.message ? error.message : 'Unknown error');
    submit.disabled = false;
  }
}


/* ------------------------------------------------------------------ */
/* Image post workflow: choose image, select channels, review, approve */
/* ------------------------------------------------------------------ */
let vectorImagePostFile = null;
let vectorImagePostPrepared = false;
let vectorImagePostTargets = [];

function pickImagePost(){
  const picker = $('imagePostFile');
  if (picker) picker.click();
}

async function onImagePostSelected(event){
  const file = event.target.files && event.target.files[0];
  event.target.value = '';
  if (!file) return;
  if (!['image/jpeg','image/png','image/webp'].includes((file.type || '').toLowerCase())){
    toast('Choose a JPG, PNG, or WebP image.');
    return;
  }
  if (file.size > 10 * 1024 * 1024){
    toast('Images must be 10 MB or smaller.');
    return;
  }
  vectorImagePostFile = file;
  vectorImagePostPrepared = false;
  vectorImagePostTargets = [];
  $('imagePostFileName').textContent = file.name + ' · ' + (file.size / (1024 * 1024)).toFixed(2) + ' MB';
  $('imagePostPreview').src = URL.createObjectURL(file);
  $('imagePostPreviewWrap').style.display = 'block';
  $('imagePostStatus').textContent = 'Loading your connected platforms…';
  $('imagePostAction').disabled = true;
  $('imagePostAction').textContent = 'Prepare post';
  $('imagePostPlatforms').textContent = 'Loading connected accounts…';
  $('imagePostModal').classList.add('open');
  try{
    const response = await credFetch('/api/agency/image-post/accounts');
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Could not load connected accounts.');
    const accounts = data.accounts || [];
    const wrap = $('imagePostPlatforms');
    wrap.innerHTML = '';
    if (!accounts.length){
      wrap.textContent = 'No image-capable connected accounts found. Connect accounts in Growth Agency.';
      $('imagePostStatus').textContent = '';
      return;
    }
    accounts.forEach(account => {
      const label = document.createElement('label');
      label.style.cssText = 'display:flex;align-items:center;gap:7px;margin:0;padding:8px;border:1px solid #303030;border-radius:9px';
      const checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.value = account.platform;
      checkbox.checked = true;
      checkbox.style.cssText = 'width:auto;margin:0;accent-color:#fff';
      label.appendChild(checkbox);
      const span = document.createElement('span');
      span.textContent = account.platform.replace(/_/g,' ') + (account.name && account.name !== account.platform ? ' · ' + account.name : '');
      label.appendChild(span);
      wrap.appendChild(label);
    });
    $('imagePostStatus').textContent = 'Review the image, caption and selected channels before preparing.';
    $('imagePostAction').disabled = false;
  }catch(error){
    $('imagePostStatus').textContent = 'Could not load platforms: ' + (error.message || 'Unknown error');
    $('imagePostPlatforms').textContent = 'Try again after checking your connection.';
  }
}

function closeImagePost(){
  const modal = $('imagePostModal');
  if (modal) modal.classList.remove('open');
  if (!vectorImagePostPrepared){
    vectorImagePostFile = null;
    if ($('imagePostPreview')) $('imagePostPreview').removeAttribute('src');
  }
}

async function handleImagePostAction(){
  const button = $('imagePostAction');
  const status = $('imagePostStatus');
  button.disabled = true;
  if (!vectorImagePostPrepared){
    if (!vectorImagePostFile){ status.textContent = 'Choose an image first.'; button.disabled = false; return; }
    const selected = Array.from($('imagePostPlatforms').querySelectorAll('input[type="checkbox"]:checked')).map(x => x.value);
    if (!selected.length){ status.textContent = 'Select at least one platform.'; button.disabled = false; return; }
    const form = new FormData();
    form.append('image', vectorImagePostFile, vectorImagePostFile.name);
    form.append('caption', $('imagePostCaption').value || '');
    form.append('platforms', JSON.stringify(selected));
    status.textContent = 'Uploading image and preparing your post…';
    try{
      const response = await credFetch('/api/agency/image-post/prepare', {method:'POST', body:form});
      let data = {};
      try{ data = await response.json(); }catch(e){}
      if (!response.ok) throw new Error(data.detail || ('Vector returned HTTP ' + response.status));
      vectorImagePostTargets = data.targets || [];
      vectorImagePostPrepared = true;
      status.textContent = 'Image uploaded. Ready to publish to: ' + vectorImagePostTargets.join(', ') + '. Tap Approve & publish to continue.';
      button.textContent = 'Approve & publish';
      button.disabled = false;
    }catch(error){
      status.textContent = 'Could not prepare image post: ' + (error.message || 'Unknown error');
      button.disabled = false;
    }
    return;
  }
  status.textContent = 'Submitting your approved image post…';
  try{
    const response = await credFetch('/api/agency/image-post/confirm', {method:'POST'});
    let data = {};
    try{ data = await response.json(); }catch(e){}
    if (!response.ok) throw new Error(data.detail || ('Vector returned HTTP ' + response.status));
    status.textContent = 'Submitted to ' + (data.targets || vectorImagePostTargets).join(', ') + '. Check Growth Agency for each platform’s final publishing status.';
    button.textContent = 'Submitted';
    vectorImagePostPrepared = false;
    vectorImagePostFile = null;
  }catch(error){
    status.textContent = 'Publishing failed: ' + (error.message || 'Unknown error');
    button.disabled = false;
  }
}
