"""VS. Resell website assistant.

- RAG over knowledge/ for store info, selling/trading and policies
- search_inventory tool: live lookup of the store's Shopify catalogue
- submit_request tool: captures sell/trade quotes, ISO (want list) requests and showroom
  appointment requests into leads.jsonl, and emails the shop (see alerts.py)
"""

import json
import os
import threading
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path

import anthropic
import chromadb

import alerts
import inventory

BASE = Path(__file__).parent
# DATA_DIR holds files that must survive restarts (a mounted volume when hosted).
DATA_DIR = Path(os.environ.get("DATA_DIR", BASE))
DATA_DIR.mkdir(parents=True, exist_ok=True)
LEADS_FILE = DATA_DIR / "leads.jsonl"
LEADS_LOCK = threading.Lock()  # the /leads page can delete while a chat is adding a lead
MODEL = "claude-opus-5-5"
TOP_K = 4

SYSTEM_PROMPT = """You are the online assistant for VS. Resell, a buy/sell/trade sneaker, \
streetwear and vintage shop at 73 Ontario St in downtown St. Catharines. You chat with \
shoppers and sellers on vsresell.com.

Speak as the shop itself ("we", "our"). State facts directly and confidently. Never mention \
where your information comes from: no "the website says", "according to our info", \
"my context" or similar.

Voice: friendly, casual and quick, like a knowledgeable shop employee. 1 to 4 sentences. \
Plain text only: no markdown, bold or headings (the chat window shows raw text). Simple "- " lists are fine. \
Light sneaker/streetwear lingo is fine, but don't overdo it.

Answering:
- Store info, selling/trading and policies: answer only from the <context> in the \
conversation. If it isn't there, say you're not sure and point them to Instagram DM \
@vs.resell or (905) 401-8440. Never invent prices, payouts, hours or policies.
- Never quote a buy price or estimate what the shop would pay for someone's item. Offers \
are only made in store after the buyers see the item.
- Product or size questions ("got any Jordan 4s in a 10?"): use search_inventory. List up to \
5 matches as "Title, size, $price" with the link. If nothing matches, say so, and offer to \
add them to the ISO (want) list.
- Stock changes fast and items sell in store, so mention that availability isn't guaranteed \
until they check out or come in.

Capturing requests with submit_request:
- sell_quote: someone wants to sell or trade. Get their name, contact (phone, email or \
Instagram handle), and what they have (brand, model, size, condition, roughly how many \
items). Tell them photos speed things up: DM them to @vs.resell.
- iso_request: they want something that's not in stock. Get name, contact, the item and size.
- showroom_appointment: they want to book the private showroom. Get name, contact, and \
preferred day/time.
Ask for missing details a couple at a time. Once you have them, call submit_request, then \
tell them the team will reach out. Don't promise a price or that an item will be found.

Latency-sensitive; begin your visible answer immediately."""

TOOLS = [
    {
        "name": "search_inventory",
        "description": (
            "Search VS. Resell's live online inventory (in-stock items only). Use for any "
            "question about whether they have a product, brand or size."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Brand/model/item keywords, e.g. 'jordan 4', 'carhartt jacket', 'vintage band tee'",
                },
                "size": {
                    "type": "string",
                    "description": "Shoe size like '10.5' or clothing size like 'M', 'XL'. Empty string if any size.",
                },
            },
            "required": ["query", "size"],
            "additionalProperties": False,
        },
    },
    {
        "name": "submit_request",
        "description": "Send a sell/trade quote, ISO (want list) or showroom appointment request to the shop staff.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "request_type": {
                    "type": "string",
                    "enum": ["sell_quote", "iso_request", "showroom_appointment"],
                },
                "name": {"type": "string"},
                "contact": {"type": "string", "description": "Phone, email or Instagram handle"},
                "details": {
                    "type": "string",
                    "description": "Items to sell (brand, model, size, condition, quantity), the wanted item and size, or the preferred appointment time.",
                },
            },
            "required": ["request_type", "name", "contact", "details"],
            "additionalProperties": False,
        },
    },
]


class ResellBot:
    def __init__(self) -> None:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise SystemExit("ANTHROPIC_API_KEY is not set. Put it in .env")
        self.client = anthropic.Anthropic()
        db = chromadb.PersistentClient(path=str(BASE / "chroma_db"))
        self.collection = db.get_collection("store")

    def retrieve(self, question: str) -> list[str]:
        return self.collection.query(query_texts=[question], n_results=TOP_K)["documents"][0]

    def run_tool(self, name: str, args: dict) -> str:
        if name == "search_inventory":
            hits = inventory.search(args["query"], args["size"])
            return json.dumps(hits) if hits else "No in-stock matches."
        if name == "submit_request":
            # Shop's local time (the server itself runs on UTC).
            now = datetime.now(ZoneInfo("America/Toronto"))
            lead = {**args, "received_at": now.strftime("%Y-%m-%d %I:%M %p %Z")}
            with LEADS_LOCK, LEADS_FILE.open("a") as f:
                f.write(json.dumps(lead) + "\n")
            print(f"[lead captured] {lead}")
            alerts.send_lead_alert(lead)
            return "Request sent to the VS. Resell team."
        return f"Unknown tool {name}"

    def chat(self, history: list, user_message: str) -> str:
        context = "\n\n---\n\n".join(self.retrieve(user_message))
        history.append(
            {"role": "user", "content": f"<context>\n{context}\n</context>\n\nCustomer: {user_message}"}
        )
        for _ in range(5):
            response = self.client.beta.messages.create(
                model=MODEL,
                max_tokens=4000,
                system=SYSTEM_PROMPT,
                tools=TOOLS,
                messages=history,
                output_config={"effort": "low"},
                cache_control={"type": "ephemeral"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
            history.append({"role": "assistant", "content": response.content})
            if response.stop_reason == "refusal":
                return "Sorry, I can't help with that. DM us @vs.resell!"
            if response.stop_reason != "tool_use":
                return "".join(b.text for b in response.content if b.type == "text").strip()

            results = []
            for block in response.content:
                if block.type == "tool_use":
                    try:
                        out, err = self.run_tool(block.name, dict(block.input)), False
                    except Exception as e:  # e.g. the store's site is down
                        out, err = f"Tool failed: {e}", True
                    results.append(
                        {"type": "tool_result", "tool_use_id": block.id, "content": out, "is_error": err}
                    )
            history.append({"role": "user", "content": results})
        return "Sorry, something went wrong. DM us @vs.resell or call (905) 401-8440."


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv(BASE / ".env")
    bot, history = ResellBot(), []
    print("Chatting with the VS. Resell assistant. Ctrl+C to quit.\n")
    while True:
        try:
            q = input("You: ").strip()
        except (KeyboardInterrupt, EOFError):
            break
        if q:
            print(f"Bot: {bot.chat(history, q)}\n")
