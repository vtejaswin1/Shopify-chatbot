/**
 * Shopify Support Chat Widget
 *
 * Embed with a single <script> tag anywhere in your Shopify theme:
 *   <script src="https://your-server.com/widget.js"
 *           data-merchant-id="<your-merchant-id>"></script>
 *
 * The script self-injects all CSS + HTML, then opens a WebSocket to the
 * same server it was loaded from. No build step. No dependencies.
 */
(function () {
  'use strict';

  /* ── 1. Derive config from <script> tag ─────────────────────────────────── */
  const scriptEl   = document.currentScript;
  const merchantId = scriptEl.dataset.merchantId || '';
  const scriptSrc  = scriptEl.src;                        // e.g. https://host/widget.js
  const apiBase    = scriptSrc.replace(/\/widget\.js.*$/, '');
  const wsBase     = apiBase.replace(/^http/, 'ws');      // http→ws / https→wss
  const LS_KEY     = `swc_session_${merchantId}`;

  let sessionId    = localStorage.getItem(LS_KEY) || _uuid();
  let ws           = null;
  let isOpen       = false;
  let isThinking   = false;
  let cfg          = { store_name: 'Support', theme_color: '#2C7BE5', welcome_message: 'Hello! How can I help?' };

  /* ── 2. Inject CSS ──────────────────────────────────────────────────────── */
  const style = document.createElement('style');
  style.textContent = `
    #_swc-root *{box-sizing:border-box;margin:0;padding:0}
    #_swc-root{position:fixed;bottom:24px;right:24px;z-index:2147483647;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif}
    .swc-bubble{width:56px;height:56px;border-radius:50%;background:var(--swc-c,#2C7BE5);color:#fff;border:none;cursor:pointer;display:flex;align-items:center;justify-content:center;box-shadow:0 4px 16px rgba(0,0,0,.18);transition:transform .2s,box-shadow .2s;font-size:1.5rem;position:relative}
    .swc-bubble:hover{transform:scale(1.07);box-shadow:0 6px 20px rgba(0,0,0,.22)}
    .swc-unread{position:absolute;top:-4px;right:-4px;background:#e53e3e;color:#fff;border-radius:50%;width:18px;height:18px;font-size:11px;font-weight:700;display:flex;align-items:center;justify-content:center}
    .swc-window{width:360px;max-height:580px;background:#fff;border-radius:16px;box-shadow:0 8px 40px rgba(0,0,0,.16);display:flex;flex-direction:column;overflow:hidden;margin-bottom:12px;animation:swc-up .25s ease}
    @keyframes swc-up{from{opacity:0;transform:translateY(20px)}to{opacity:1;transform:translateY(0)}}
    .swc-win-hidden{display:none!important}
    .swc-header{background:var(--swc-c,#2C7BE5);color:#fff;padding:14px 16px;display:flex;align-items:center;gap:10px}
    .swc-av{width:36px;height:36px;border-radius:50%;background:rgba(255,255,255,.25);display:flex;align-items:center;justify-content:center;font-size:1.1rem}
    .swc-htext{flex:1}
    .swc-hname{font-weight:700;font-size:.95rem}
    .swc-hstatus{font-size:.72rem;opacity:.85}
    .swc-hstatus.offline{opacity:.6}
    .swc-close{background:none;border:none;color:#fff;cursor:pointer;font-size:1.2rem;opacity:.8;padding:4px;border-radius:4px;transition:opacity .15s;line-height:1}
    .swc-close:hover{opacity:1}
    .swc-msgs{flex:1;overflow-y:auto;padding:14px;display:flex;flex-direction:column;gap:10px;scroll-behavior:smooth}
    .swc-msgs::-webkit-scrollbar{width:4px}
    .swc-msgs::-webkit-scrollbar-thumb{background:#ddd;border-radius:4px}
    .swc-msg{display:flex;gap:8px;max-width:90%}
    .swc-msg.u{align-self:flex-end;flex-direction:row-reverse}
    .swc-mav{width:28px;height:28px;border-radius:50%;background:#e9ecef;display:flex;align-items:center;justify-content:center;font-size:.75rem;flex-shrink:0;margin-top:2px}
    .swc-msg.u .swc-mav{background:var(--swc-c,#2C7BE5);color:#fff}
    .swc-bbl{background:#f0f2f5;padding:9px 13px;border-radius:16px;font-size:.875rem;line-height:1.5;color:#222;max-width:260px;word-break:break-word;white-space:pre-wrap}
    .swc-msg.u .swc-bbl{background:var(--swc-c,#2C7BE5);color:#fff}
    .swc-time{font-size:.65rem;color:#aaa;margin-top:3px;text-align:right}
    .swc-msg.u .swc-time{text-align:left}
    .swc-badge{align-self:center;background:#fff3cd;color:#856404;border:1px solid #ffc107;padding:5px 12px;border-radius:20px;font-size:.75rem;display:flex;align-items:center;gap:6px}
    .swc-spin{width:12px;height:12px;border:2px solid #ffc107;border-top-color:transparent;border-radius:50%;animation:swc-sp .8s linear infinite}
    @keyframes swc-sp{to{transform:rotate(360deg)}}
    .swc-typing-wrap{display:flex;gap:4px;align-items:center;padding:10px 13px}
    .swc-typing-wrap span{width:7px;height:7px;background:#bbb;border-radius:50%;animation:swc-b 1.2s ease-in-out infinite}
    .swc-typing-wrap span:nth-child(2){animation-delay:.2s}
    .swc-typing-wrap span:nth-child(3){animation-delay:.4s}
    @keyframes swc-b{0%,80%,100%{transform:scale(.7);opacity:.5}40%{transform:scale(1);opacity:1}}
    .swc-input-area{padding:10px 12px;border-top:1px solid #eee;display:flex;gap:8px;align-items:flex-end}
    .swc-input{flex:1;border:1px solid #ddd;border-radius:20px;padding:9px 14px;font-size:.875rem;outline:none;resize:none;max-height:100px;line-height:1.4;font-family:inherit;transition:border-color .2s}
    .swc-input:focus{border-color:var(--swc-c,#2C7BE5)}
    .swc-send{width:36px;height:36px;border-radius:50%;background:var(--swc-c,#2C7BE5);border:none;cursor:pointer;color:#fff;display:flex;align-items:center;justify-content:center;flex-shrink:0;transition:opacity .15s}
    .swc-send:disabled{opacity:.4;cursor:default}
    .swc-powered{text-align:center;font-size:.65rem;color:#ccc;padding:5px 0 8px}
    .swc-conn-bar{background:#fef3cd;color:#856404;font-size:.75rem;text-align:center;padding:4px;border-bottom:1px solid #ffc107}
    @media(max-width:400px){
      #_swc-root{bottom:0;right:0}
      .swc-window{width:100vw;max-height:90dvh;border-radius:16px 16px 0 0;margin-bottom:0}
    }
  `;
  document.head.appendChild(style);

  /* ── 3. Inject HTML ─────────────────────────────────────────────────────── */
  const root = document.createElement('div');
  root.id = '_swc-root';
  root.innerHTML = `
    <div class="swc-window swc-win-hidden" id="_swc-win">
      <div id="_swc-conn-bar" class="swc-conn-bar" style="display:none">Reconnecting…</div>
      <div class="swc-header">
        <div class="swc-av">🛍️</div>
        <div class="swc-htext">
          <div class="swc-hname" id="_swc-store">Support</div>
          <div class="swc-hstatus" id="_swc-status">● Online</div>
        </div>
        <button class="swc-close" id="_swc-close" aria-label="Close">✕</button>
      </div>
      <div class="swc-msgs" id="_swc-msgs"></div>
      <div class="swc-input-area">
        <textarea class="swc-input" id="_swc-inp" rows="1" placeholder="Type a message…" aria-label="Chat input"></textarea>
        <button class="swc-send" id="_swc-send" aria-label="Send">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
            <line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/>
          </svg>
        </button>
      </div>
      <div class="swc-powered">Powered by Shopify Support AI</div>
    </div>
    <button class="swc-bubble" id="_swc-bubble" aria-label="Open support chat">
      💬
    </button>
  `;
  document.body.appendChild(root);

  /* ── 4. Element refs ────────────────────────────────────────────────────── */
  const winEl     = document.getElementById('_swc-win');
  const bubble    = document.getElementById('_swc-bubble');
  const msgArea   = document.getElementById('_swc-msgs');
  const inputEl   = document.getElementById('_swc-inp');
  const sendBtn   = document.getElementById('_swc-send');
  const closeBtn  = document.getElementById('_swc-close');
  const storeEl   = document.getElementById('_swc-store');
  const statusEl  = document.getElementById('_swc-status');
  const connBar   = document.getElementById('_swc-conn-bar');

  /* ── 5. Theme ────────────────────────────────────────────────────────────── */
  function applyTheme(color) {
    root.style.setProperty('--swc-c', color);
  }

  /* ── 6. Load merchant config ─────────────────────────────────────────────── */
  async function loadConfig() {
    try {
      const res = await fetch(`${apiBase}/widget/config?merchant_id=${encodeURIComponent(merchantId)}`);
      if (res.ok) {
        cfg = await res.json();
        storeEl.textContent = cfg.store_name;
        applyTheme(cfg.theme_color);
      }
    } catch (_) {}
  }

  /* ── 7. WebSocket ────────────────────────────────────────────────────────── */
  let reconnectDelay = 1000;
  let wsReady = false;

  function connectWS() {
    const url = `${wsBase}/ws/${encodeURIComponent(merchantId)}/${encodeURIComponent(sessionId)}`;
    ws = new WebSocket(url);

    ws.onopen = () => {
      wsReady = true;
      reconnectDelay = 1000;
      connBar.style.display = 'none';
      statusEl.textContent  = '● Online';
      statusEl.className    = 'swc-hstatus';
      sendBtn.disabled      = false;
      console.debug('[SWC] WS connected');
    };

    ws.onmessage = (event) => {
      const data = JSON.parse(event.data);
      _handleServerFrame(data);
    };

    ws.onerror = () => { wsReady = false; };

    ws.onclose = () => {
      wsReady = false;
      sendBtn.disabled    = true;
      statusEl.textContent = '○ Reconnecting…';
      statusEl.className  = 'swc-hstatus offline';
      connBar.style.display = 'block';
      _removeTyping();
      setTimeout(() => {
        reconnectDelay = Math.min(reconnectDelay * 2, 30000);
        connectWS();
      }, reconnectDelay);
    };
  }

  function _handleServerFrame(data) {
    switch (data.type) {
      case 'connected':
        // Server confirmed session
        sessionId = data.session_id;
        localStorage.setItem(LS_KEY, sessionId);
        break;
      case 'typing':
        _showTyping();
        break;
      case 'message':
      case 'validation':
      case 'error':
        _removeTyping();
        _removeBadge();
        if (data.requires_action) _showBadge('Verifying your identity…');
        _addMsg('bot', data.reply);
        isThinking = false;
        sendBtn.disabled = false;
        inputEl.focus();
        break;
    }
  }

  /* ── 8. Message rendering ────────────────────────────────────────────────── */
  function _addMsg(role, text) {
    const isUser = role === 'user';
    const wrap = document.createElement('div');
    wrap.className = `swc-msg${isUser ? ' u' : ''}`;
    wrap.innerHTML = `
      <div class="swc-mav">${isUser ? '👤' : '🤖'}</div>
      <div>
        <div class="swc-bbl">${_esc(text)}</div>
        <div class="swc-time">${_time()}</div>
      </div>`;
    msgArea.appendChild(wrap);
    _scrollBottom();
  }

  function _showTyping() {
    if (document.getElementById('_swc-typing')) return;
    const el = document.createElement('div');
    el.className = 'swc-msg';
    el.id = '_swc-typing';
    el.innerHTML = `<div class="swc-mav">🤖</div><div class="swc-bbl swc-typing-wrap"><span></span><span></span><span></span></div>`;
    msgArea.appendChild(el);
    _scrollBottom();
  }

  function _removeTyping() {
    const el = document.getElementById('_swc-typing');
    if (el) el.remove();
  }

  function _showBadge(text) {
    _removeBadge();
    const el = document.createElement('div');
    el.className = 'swc-badge';
    el.id = '_swc-badge';
    el.innerHTML = `<div class="swc-spin"></div>${_esc(text)}`;
    msgArea.appendChild(el);
    _scrollBottom();
  }

  function _removeBadge() {
    const el = document.getElementById('_swc-badge');
    if (el) el.remove();
  }

  function _scrollBottom() { msgArea.scrollTop = msgArea.scrollHeight; }
  function _time() { return new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }); }
  function _esc(s) {
    return String(s)
      .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
      .replace(/"/g,'&quot;').replace(/\n/g,'<br>');
  }
  function _uuid() {
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
      const r = Math.random() * 16 | 0;
      return (c === 'x' ? r : (r & 0x3 | 0x8)).toString(16);
    });
  }

  /* ── 9. Send ─────────────────────────────────────────────────────────────── */
  async function sendMessage() {
    const text = inputEl.value.trim();
    if (!text || isThinking) return;

    inputEl.value = '';
    inputEl.style.height = 'auto';
    isThinking = true;
    sendBtn.disabled = true;

    _addMsg('user', text);

    if (wsReady && ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ message: text }));
    } else {
      // Fallback: HTTP POST if WS unavailable
      try {
        _showTyping();
        const res = await fetch(`${apiBase}/chat`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ message: text, session_id: sessionId, merchant_id: merchantId }),
        });
        _removeTyping();
        if (res.ok) {
          const data = await res.json();
          sessionId = data.session_id;
          localStorage.setItem(LS_KEY, sessionId);
          if (data.requires_action) _showBadge('Verifying your identity…');
          _addMsg('bot', data.reply);
        } else {
          _addMsg('bot', 'Connection error. Please try again.');
        }
      } catch (err) {
        _removeTyping();
        _addMsg('bot', 'Connection error. Please check your network.');
      } finally {
        isThinking = false;
        sendBtn.disabled = false;
      }
    }
  }

  /* ── 10. Open / Close ────────────────────────────────────────────────────── */
  function openWidget() {
    isOpen = true;
    winEl.classList.remove('swc-win-hidden');
    bubble.style.display = 'none';
    if (msgArea.children.length === 0) {
      setTimeout(() => _addMsg('bot', cfg.welcome_message), 250);
    }
    inputEl.focus();
  }

  function closeWidget() {
    isOpen = false;
    winEl.classList.add('swc-win-hidden');
    bubble.style.display = 'flex';
  }

  /* ── 11. Events ─────────────────────────────────────────────────────────── */
  bubble.addEventListener('click', openWidget);
  closeBtn.addEventListener('click', closeWidget);
  sendBtn.addEventListener('click', sendMessage);
  inputEl.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMessage(); }
  });
  inputEl.addEventListener('input', () => {
    inputEl.style.height = 'auto';
    inputEl.style.height = Math.min(inputEl.scrollHeight, 100) + 'px';
  });

  /* ── 12. Init ────────────────────────────────────────────────────────────── */
  loadConfig().then(() => applyTheme(cfg.theme_color));
  connectWS();

})();
