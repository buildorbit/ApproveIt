const pending = document.querySelector('#pending');
const history = document.querySelector('#history');
const sessionsBar = document.querySelector('#sessions');
const terminal = document.querySelector('#terminal');
const terminalTitle = document.querySelector('#terminal-title');
const terminalStatus = document.querySelector('#terminal-status');
const terminalNote = document.querySelector('#terminal-note');
const error = document.querySelector('#error');
let selectedSession = null;
let sessionData = [];
let requestData = [];
let refreshId = 0;
function element(tag, text, cls) { const e = document.createElement(tag); e.textContent = text; if (cls) e.className = cls; return e; }
// Display control characters explicitly in proposed input so the reviewer can see them.
function visibleInput(text) { return text.replace(/[\x00-\x09\x0b-\x1f\x7f]/g, c => `⟦${c.charCodeAt(0).toString(16).padStart(2, '0')}⟧`); }
// This is a plain output log, not a terminal emulator. Remove common styling sequences.
function plainOutput(text) { return text.replace(/\x1b\][^\x07]*(?:\x07|\x1b\\)/g, '').replace(/\x1b\[[0-?]*[ -/]*[@-~]/g, '').replace(/\r\n/g, '\n').replace(/\r/g, '\n').replace(/[\x00-\x08\x0b-\x1f\x7f]/g, ''); }
function chooseSession(id) { selectedSession = id; render(); loadTerminal(id); }
function card(request, actionable) {
  const box = element('div', '', 'card' + (request.session_id === selectedSession ? ' selected' : ''));
  const meta = element('div', '', 'meta');
  meta.append(element('span', `Session ${request.session_id.slice(0, 8)}`), element('span', new Date(request.created * 1000).toLocaleString()));
  box.append(meta, element('pre', visibleInput(request.input), 'input'));
  const actions = element('div', '', 'actions');
  if (actionable) {
    for (const decision of ['approve', 'deny']) {
      const button = element('button', decision === 'approve' ? 'Approve & send' : 'Deny', decision);
      button.onclick = async () => {
        box.querySelectorAll('button').forEach(b => b.disabled = true);
        try {
          const response = await fetch(`/api/requests/${request.id}/decision`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({decision})});
          const result = await response.json(); if (!response.ok) throw new Error(result.error);
          selectedSession = request.session_id;
          await refresh();
        } catch (e) { error.textContent = e.message; box.querySelectorAll('button').forEach(b => b.disabled = false); }
      };
      actions.append(button);
    }
  } else actions.append(element('span', request.status + (request.error ? `: ${request.error}` : ''), 'status'));
  const view = element('button', 'View session', 'view');
  view.onclick = () => chooseSession(request.session_id);
  actions.append(view); box.append(actions);
  return box;
}
function render() {
  const open = requestData.filter(r => r.status === 'pending');
  const done = requestData.filter(r => r.status !== 'pending');
  document.querySelector('#count').textContent = open.length;
  pending.replaceChildren(...(open.length ? open.map(r => card(r, true)) : [element('div', 'No pending requests.', 'empty')]));
  history.replaceChildren(...(done.length ? done.map(r => card(r, false)) : [element('div', 'No activity yet.', 'empty')]));
  sessionsBar.replaceChildren(...(sessionData.length ? sessionData.map(s => {
    const button = element('button', `${s.status === 'open' ? '●' : '○'} ${s.id.slice(0, 8)}`, 'session' + (s.id === selectedSession ? ' active' : ''));
    button.title = `${s.id} · ${s.status}`; button.onclick = () => chooseSession(s.id); return button;
  }) : [element('span', 'No sessions yet', 'muted')]));
  const session = sessionData.find(s => s.id === selectedSession);
  terminalTitle.textContent = session ? `Session ${session.id.slice(0, 8)}` : 'No session selected';
  terminalStatus.textContent = session ? session.status : '';
}
async function loadTerminal(id) {
  if (!id) return;
  try {
    const response = await fetch(`/api/sessions/${id}/output?cursor=0`);
    const data = await response.json();
    if (id !== selectedSession) return;
    if (!response.ok) throw new Error(data.error);
    const atBottom = terminal.scrollHeight - terminal.scrollTop - terminal.clientHeight < 30;
    const text = plainOutput(data.output);
    terminal.classList.toggle('terminal-placeholder', !text);
    if (terminal.textContent !== (text || 'Waiting for terminal output…')) {
      terminal.textContent = text || 'Waiting for terminal output…';
      if (atBottom) terminal.scrollTop = terminal.scrollHeight;
    }
    terminalNote.textContent = (data.truncated ? 'Earlier output was truncated. ' : '') + 'This is a plain output log, not an interactive terminal. Output is held in memory while the server runs; it may contain sensitive data.';
  } catch (e) {
    if (id !== selectedSession) return;
    terminal.textContent = 'Terminal output is unavailable for this session.';
    terminal.classList.add('terminal-placeholder');
    terminalNote.textContent = 'Output is kept in memory only and is not restored after restarting approveIt.';
  }
}
async function refresh() {
  const refreshNumber = ++refreshId;
  try {
    const [requests, sessions] = await Promise.all([fetch('/api/requests'), fetch('/api/sessions')]);
    if (!requests.ok || !sessions.ok) throw new Error('Could not load sessions or requests');
    const [rd, sd] = await Promise.all([requests.json(), sessions.json()]);
    if (refreshNumber !== refreshId) return;
    requestData = rd.requests; sessionData = sd.sessions; error.textContent = '';
    if (!selectedSession) selectedSession = (requestData.find(r => r.status === 'pending') || {}).session_id || (sessionData[0] || {}).id || null;
    render(); await loadTerminal(selectedSession);
  } catch (e) { if (refreshNumber === refreshId) error.textContent = e.message; }
}
refresh(); setInterval(refresh, 2000);
