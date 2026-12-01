// Embeddable chat widget. On a client's site this is one line:
//   <script src="https://YOUR-SERVER/static/widget.js" data-api="https://YOUR-SERVER"></script>
// The look comes from /api/widget-config (edit it at /customize).
// data-preview="true" puts it in preview mode: panel open, sample chat, and live
// config updates via postMessage from the customizer.
(function () {
  const script = document.currentScript;
  const API = (script && script.dataset.api) || "";
  const PREVIEW = script && script.dataset.preview === "true";

  const FONTS = {
    system: 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", "Noto Sans", "Liberation Sans", Arial, sans-serif',
    Inter: '"Inter", system-ui, sans-serif',
    Poppins: '"Poppins", system-ui, sans-serif',
    "Space Grotesk": '"Space Grotesk", system-ui, sans-serif',
    "DM Sans": '"DM Sans", system-ui, sans-serif',
    Georgia: 'Georgia, "Times New Roman", serif',
    Courier: '"Courier New", Courier, monospace',
  };
  const WEB_FONTS = ["Inter", "Poppins", "Space Grotesk", "DM Sans"];

  let sessionId;
  try { sessionId = sessionStorage.getItem("wb_session"); } catch (e) {}
  if (!sessionId) {
    sessionId = (crypto.randomUUID && crypto.randomUUID()) || String(Date.now()) + Math.random();
    try { sessionStorage.setItem("wb_session", sessionId); } catch (e) {}
  }

  let root = null; // everything we add to the page lives under this, so we can re-render

  function loadFont(name) {
    if (!WEB_FONTS.includes(name) || document.getElementById("wb-font-" + name)) return;
    const link = document.createElement("link");
    link.id = "wb-font-" + name;
    link.rel = "stylesheet";
    link.href = "https://fonts.googleapis.com/css2?family=" + name.replace(/ /g, "+") + ":wght@400;600&display=swap";
    document.head.appendChild(link);
  }

  function css(c) {
    const side = c.position === "left" ? "left" : "right";
    const r = c.corner_radius;
    const launcherRadius = c.launcher_style === "square" ? Math.min(r, 16) + "px" : "999px";
    const launcherSize = c.launcher_style === "pill" ? "height:54px;padding:0 20px;" : "width:60px;height:60px;";
    return `
    .wb-root{font-family:${FONTS[c.font] || FONTS.system};font-size:${c.font_size}px}
    .wb-btn{position:fixed;${side}:20px;bottom:20px;${launcherSize}border-radius:${launcherRadius};border:none;
      background:${c.brand_color};color:${c.brand_text_color};font:inherit;font-size:${c.launcher_style === "pill" ? "15px" : "26px"};
      font-weight:600;cursor:pointer;box-shadow:0 6px 20px rgba(0,0,0,.25);z-index:99999;display:flex;align-items:center;gap:8px;justify-content:center}
    .wb-btn .wb-ic{font-size:22px}
    .wb-panel{position:fixed;${side}:20px;bottom:92px;width:${c.panel_width}px;max-width:calc(100vw - 32px);height:540px;
      max-height:calc(100vh - 120px);background:#fff;border-radius:${r}px;box-shadow:0 12px 40px rgba(0,0,0,.25);
      display:none;flex-direction:column;overflow:hidden;z-index:99999}
    .wb-panel.open{display:flex}
    .wb-head{background:${c.brand_color};color:${c.brand_text_color};padding:14px 16px;font-weight:600;font-size:1.1em}
    .wb-head small{display:block;font-weight:400;opacity:.85;font-size:.8em;margin-top:2px}
    .wb-msgs{flex:1;overflow-y:auto;padding:14px;display:flex;flex-direction:column;gap:10px;background:${c.background_color}}
    .wb-msg{max-width:85%;padding:9px 12px;border-radius:${Math.max(4, r - 2)}px;line-height:1.45;white-space:pre-wrap;overflow-wrap:anywhere}
    .wb-bot{background:${c.bot_bubble_color};color:${c.bot_text_color};border:1px solid rgba(0,0,0,.07);align-self:flex-start;border-bottom-left-radius:4px}
    .wb-user{background:${c.user_bubble_color};color:${c.user_text_color};align-self:flex-end;border-bottom-right-radius:4px}
    .wb-msg a{color:inherit}
    .wb-typing{opacity:.6;font-style:italic}
    .wb-form{display:flex;border-top:1px solid #eee;background:#fff}
    .wb-form input{flex:1;border:none;padding:14px;font:inherit;outline:none;background:#fff;color:#222}
    .wb-form button{border:none;background:none;color:${c.brand_color};font:inherit;font-weight:600;padding:0 16px;cursor:pointer}
    .wb-chips{display:flex;flex-wrap:wrap;gap:6px;padding:0 14px 10px;background:${c.background_color}}
    .wb-chips button{border:1px solid ${c.brand_color};color:${c.brand_color};background:#fff;border-radius:999px;
      padding:5px 10px;font:inherit;font-size:.85em;cursor:pointer}`;
  }

  // Render text with clickable links, built from DOM nodes (never innerHTML).
  function setText(el, text) {
    el.textContent = "";
    text.split(/(https?:\/\/[^\s)]+)/g).forEach((part, i) => {
      if (i % 2 === 1) {
        const a = document.createElement("a");
        a.href = part;
        a.target = "_blank";
        a.rel = "noopener";
        a.textContent = part.replace(/^https?:\/\/(www\.)?vsresell\.com\/products\//, "view item: ");
        el.appendChild(a);
      } else {
        el.appendChild(document.createTextNode(part));
      }
    });
  }

  // Flat speech-bubble icon, drawn in the button's text colour. Used when launcher_icon is "chat".
  function chatIcon(size) {
    const NS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("width", size);
    svg.setAttribute("height", size);
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(NS, "path");
    path.setAttribute("d", "M7.9 20A9 9 0 1 0 4 16.1L2 22Z");
    path.setAttribute("fill", "none");
    path.setAttribute("stroke", "currentColor");
    path.setAttribute("stroke-width", "2");
    path.setAttribute("stroke-linecap", "round");
    path.setAttribute("stroke-linejoin", "round");
    svg.appendChild(path);
    return svg;
  }

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function mount(c) {
    const wasOpen = root && root.querySelector(".wb-panel.open");
    if (root) root.remove();
    loadFont(c.font);

    root = el("div", "wb-root");
    const style = el("style");
    style.textContent = css(c);

    const btn = el("button", "wb-btn");
    btn.setAttribute("aria-label", "Open chat");
    const icon = c.launcher_icon === "chat" ? chatIcon(c.launcher_style === "pill" ? 22 : 28) : null;
    if (c.launcher_style === "pill") {
      btn.append(icon || el("span", "wb-ic", c.launcher_icon), el("span", null, c.launcher_label));
    } else if (icon) {
      btn.appendChild(icon);
    } else {
      btn.textContent = c.launcher_icon;
    }

    const panel = el("div", "wb-panel");
    const head = el("div", "wb-head", c.title);
    if (c.subtitle) head.appendChild(el("small", null, c.subtitle));
    const msgs = el("div", "wb-msgs");
    const chips = el("div", "wb-chips");
    const form = el("form", "wb-form");
    const input = el("input");
    input.placeholder = c.placeholder;
    input.maxLength = 1000;
    form.append(input, el("button", null, "Send"));
    panel.append(head, msgs, chips, form);
    root.append(style, btn, panel);
    document.body.appendChild(root);

    function add(text, who) {
      const m = el("div", "wb-msg " + (who === "user" ? "wb-user" : "wb-bot"));
      setText(m, text);
      msgs.appendChild(m);
      msgs.scrollTop = msgs.scrollHeight;
      return m;
    }

    if (c.show_chips) {
      c.chips.forEach((q) => {
        const b = el("button", null, q);
        b.type = "button";
        b.onclick = () => send(q);
        chips.appendChild(b);
      });
    }

    let greeted = false;
    function open() {
      panel.classList.add("open");
      if (!greeted) { add(c.greeting, "bot"); greeted = true; }
    }
    btn.onclick = () => {
      if (panel.classList.contains("open")) panel.classList.remove("open");
      else { open(); input.focus(); }
    };

    if (PREVIEW) {
      // Sample conversation so you can see every bubble style while customizing.
      open();
      add("Got any Jordan 4s in a 10?", "user");
      add("Yep! Jordan 4 Retro Red Cement, size 10, $180: https://vsresell.com/products/jordan-4-retro-red-cement", "bot");
    } else if (wasOpen) {
      open();
    }

    let busy = false;
    async function send(text) {
      if (busy || !text.trim()) return;
      busy = true;
      chips.style.display = "none";
      add(text, "user");
      input.value = "";
      const typing = add("Typing…", "bot");
      typing.classList.add("wb-typing");
      try {
        const res = await fetch(API + "/api/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ session_id: sessionId, message: text }),
        });
        const data = await res.json();
        setText(typing, res.ok ? data.reply : data.detail || "Sorry, something went wrong.");
      } catch (e) {
        setText(typing, "Sorry, I couldn't connect. Please try again in a moment.");
      }
      typing.classList.remove("wb-typing");
      busy = false;
      input.focus();
    }
    form.onsubmit = (e) => { e.preventDefault(); send(input.value); };
  }

  if (PREVIEW) {
    // The customizer sends the draft config on every change.
    window.addEventListener("message", (e) => {
      if (e.origin === location.origin && e.data && e.data.type === "wb-config") mount(e.data.config);
    });
  }

  function loadConfig(force) {
    fetch(API + "/api/widget-config", { cache: "no-store" })
      .then((r) => r.json())
      .then((cfg) => { if (!root || force) mount(cfg); })
      .catch(() => {});
  }
  loadConfig(false);

  // When you click Save in the customizer, other open tabs on the same site
  // (e.g. the demo page) re-load the design instantly, without a refresh.
  if (!PREVIEW && "BroadcastChannel" in window) {
    new BroadcastChannel("wb-config").onmessage = (e) => {
      if (e.data === "saved") loadConfig(true);
    };
  }
})();
