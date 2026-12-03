"""Web server: demo page, chat widget, /api/chat, and the widget customizer.

Run:  .venv/bin/uvicorn server:app --port 8001
Open: http://localhost:8001            (demo page)
      http://localhost:8001/customize  (change the chatbot's look)
"""

import hashlib
import html
import json
import os
import secrets
import time
from collections import OrderedDict, defaultdict, deque
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE = Path(__file__).parent
load_dotenv(BASE / ".env")

import anthropic  # noqa: E402  (import after .env is loaded)

from alerts import LABELS as LEAD_LABELS  # noqa: E402
from bot import DATA_DIR, LEADS_FILE, LEADS_LOCK, ResellBot  # noqa: E402

app = FastAPI()
bot = ResellBot()

# ---- Hosting settings (environment variables) -----------------------------
# ADMIN_PASSWORD: password for /customize (username "admin"). Unset = no password (local dev only).
# ALLOWED_ORIGINS: comma-separated sites allowed to embed the chat, e.g.
#   "https://vsresell.com,https://www.vsresell.com". This server's own pages always work.
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

basic = HTTPBasic(auto_error=False)


def require_admin(creds: HTTPBasicCredentials | None = Depends(basic)) -> None:
    if not ADMIN_PASSWORD:
        return
    ok = creds is not None and secrets.compare_digest(
        creds.username.encode() + b":" + creds.password.encode(),
        b"admin:" + ADMIN_PASSWORD.encode(),
    )
    if not ok:
        raise HTTPException(401, "Password required", headers={"WWW-Authenticate": 'Basic realm="customizer"'})


@app.middleware("http")
async def no_stale_widget(request, call_next):
    """Make browsers re-check the widget files and config every time, so a saved
    design shows up on the next page load instead of an old cached copy."""
    response = await call_next(request)
    if request.url.path.startswith(("/static/", "/api/widget-config")):
        response.headers["Cache-Control"] = "no-cache"
    return response

# One conversation history per browser session, kept in memory. Capped so it can't
# grow forever; the oldest chats are dropped first.
MAX_SESSIONS = 2000
sessions: OrderedDict[str, list] = OrderedDict()

# Per-visitor message limits, to stop spam from running up the AI bill.
LIMITS = [(60, 15), (86400, 150)]  # (window in seconds, max messages)
hits: defaultdict[str, deque] = defaultdict(deque)


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "?")


def check_rate_limit(ip: str) -> None:
    now = time.time()
    q = hits[ip]
    while q and q[0] < now - LIMITS[-1][0]:
        q.popleft()
    for window, cap in LIMITS:
        if sum(1 for t in q if t > now - window) >= cap:
            raise HTTPException(429, "You're sending messages too fast. Please wait a bit and try again.")
    q.append(now)


class ChatRequest(BaseModel):
    session_id: str = Field(min_length=8, max_length=64)
    message: str = Field(min_length=1, max_length=1000)


@app.post("/api/chat")
def chat(req: ChatRequest, request: Request) -> dict:
    check_rate_limit(client_ip(request))
    if req.session_id in sessions:
        sessions.move_to_end(req.session_id)
    else:
        sessions[req.session_id] = []
        while len(sessions) > MAX_SESSIONS:
            sessions.popitem(last=False)
    history = sessions[req.session_id]
    if len(history) > 60:
        return {"reply": "This chat is getting long! Refresh the page to start a new one."}
    try:
        return {"reply": bot.chat(history, req.message)}
    except anthropic.RateLimitError:
        raise HTTPException(429, "Busy right now, please try again in a moment.")
    except anthropic.APIStatusError as e:
        print(f"[api error] {e.status_code}: {e.message}")
        raise HTTPException(502, "The assistant is unavailable right now.")
    except anthropic.APIConnectionError:
        raise HTTPException(503, "Couldn't reach the assistant. Please try again.")


# ---- Widget look & feel ---------------------------------------------------
# Saved design lives in DATA_DIR (survives restarts when hosted). Until the first
# save there, the copy shipped with the code is used as the starting design.
CONFIG_FILE = DATA_DIR / "widget_config.json"
SEED_CONFIG_FILE = BASE / "widget_config.json"
Color = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class WidgetConfig(BaseModel):
    """Everything about how the chat widget looks. Validated so nothing unsafe reaches the CSS."""

    brand_color: str = Color
    brand_text_color: str = Color
    user_bubble_color: str = Color
    user_text_color: str = Color
    bot_bubble_color: str = Color
    bot_text_color: str = Color
    background_color: str = Color
    font: Literal["system", "Inter", "Poppins", "Space Grotesk", "DM Sans", "Georgia", "Courier"]
    font_size: int = Field(ge=12, le=18)
    corner_radius: int = Field(ge=0, le=28)
    panel_width: int = Field(ge=300, le=460)
    position: Literal["right", "left"]
    launcher_style: Literal["circle", "square", "pill"]
    launcher_icon: str = Field(max_length=4)
    launcher_label: str = Field(max_length=30)
    title: str = Field(min_length=1, max_length=40)
    subtitle: str = Field(max_length=60)
    greeting: str = Field(min_length=1, max_length=300)
    placeholder: str = Field(max_length=40)
    chips: list[str] = Field(max_length=6)
    show_chips: bool


DEFAULT_CONFIG = WidgetConfig(
    brand_color="#111111",
    brand_text_color="#ffffff",
    user_bubble_color="#111111",
    user_text_color="#ffffff",
    bot_bubble_color="#ffffff",
    bot_text_color="#222222",
    background_color="#f5f5f5",
    font="system",
    font_size=14,
    corner_radius=16,
    panel_width=360,
    position="right",
    launcher_style="circle",
    launcher_icon="💬",
    launcher_label="Chat with us",
    title="VS. Resell Assistant",
    subtitle="Stock checks, selling & trading, store info",
    greeting="Hey! 👟 Ask me what we have in stock (brand + size), how selling or trading works, or anything about the shop.",
    placeholder="Ask a question…",
    chips=["Got Jordan 4s in a 10?", "How does selling work?", "Cash or store credit?", "Hours & parking"],
    show_chips=True,
)


@app.get("/api/widget-config")
def get_widget_config() -> dict:
    for f in (CONFIG_FILE, SEED_CONFIG_FILE):
        if f.exists():
            try:
                return WidgetConfig(**json.loads(f.read_text())).model_dump()
            except Exception:
                pass  # corrupted or outdated file: try the next one
    return DEFAULT_CONFIG.model_dump()


@app.get("/api/widget-config/defaults")
def get_widget_defaults() -> dict:
    return DEFAULT_CONFIG.model_dump()


@app.post("/api/widget-config", dependencies=[Depends(require_admin)])
def save_widget_config(cfg: WidgetConfig) -> dict:
    cfg.chips = [c.strip()[:60] for c in cfg.chips if c.strip()]
    CONFIG_FILE.write_text(json.dumps(cfg.model_dump(), indent=2, ensure_ascii=False))
    return {"ok": True}


# ---- Pages ------------------------------------------------------------------
@app.get("/")
def home() -> FileResponse:
    return FileResponse(BASE / "static" / "index.html")


def read_lead_lines() -> list[str]:
    return LEADS_FILE.read_text().splitlines() if LEADS_FILE.exists() else []


def lead_id(line: str) -> str:
    """Stable id for one saved lead, so a delete can't hit the wrong row if new leads arrived."""
    return hashlib.sha256(line.encode()).hexdigest()[:16]


@app.get("/leads", dependencies=[Depends(require_admin)])
def leads_page() -> HTMLResponse:
    """Every captured lead, newest first. Backup for the email alerts."""
    leads = []
    for line in read_lead_lines():
        try:
            leads.append((lead_id(line), json.loads(line)))
        except json.JSONDecodeError:
            pass
    e = html.escape
    rows = "".join(
        f"<tr><td>{e(str(l.get('received_at', '')))}</td><td>{e(LEAD_LABELS.get(l.get('request_type', ''), str(l.get('request_type', ''))))}</td>"
        f"<td>{e(str(l.get('name', '')))}</td><td>{e(str(l.get('contact', '')))}</td><td>{e(str(l.get('details', '')))}</td>"
        f"<td><form method=post action=/leads/delete onsubmit=\"return confirm('Delete this lead? This can\\'t be undone.')\">"
        f"<input type=hidden name=id value={lid}><button>Delete</button></form></td></tr>"
        for lid, l in reversed(leads)
    ) or '<tr><td colspan="6">No leads yet.</td></tr>'
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
        "<title>Leads</title><style>body{font-family:system-ui,sans-serif;margin:24px;color:#121212}"
        "table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #ddd;padding:8px;text-align:left;"
        "vertical-align:top;white-space:pre-wrap}th{background:#f3f3f3}</style>"
        f"<h1>Leads ({len(leads)})</h1><table><tr><th>Received</th><th>Type</th><th>Name</th><th>Contact</th>"
        f"<th>Details</th><th></th></tr>{rows}</table>",
        headers={"Cache-Control": "no-store"},
    )


@app.post("/leads/delete", dependencies=[Depends(require_admin)])
async def delete_lead(request: Request) -> RedirectResponse:
    # Only accept the button on our own /leads page (stops other sites from posting here
    # with the browser's saved login).
    origin = request.headers.get("origin")
    if origin and origin.split("://", 1)[-1] != request.headers.get("host"):
        raise HTTPException(403, "Delete must come from the leads page")
    target = parse_qs((await request.body()).decode()).get("id", [""])[0]
    with LEADS_LOCK:
        lines = read_lead_lines()
        kept = [l for l in lines if lead_id(l) != target]
        if len(kept) != len(lines):
            tmp = LEADS_FILE.with_suffix(".tmp")
            tmp.write_text("".join(l + "\n" for l in kept))
            tmp.replace(LEADS_FILE)
    return RedirectResponse("/leads", status_code=303)


@app.get("/customize", dependencies=[Depends(require_admin)])
def customize() -> FileResponse:
    return FileResponse(BASE / "admin" / "customize.html")


app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
