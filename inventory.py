"""Live inventory lookup from the store's public Shopify product feed.

Every Shopify store exposes /products.json. We download the whole catalogue (about 1,000
items, 5 requests), cache it for 10 minutes, and do a simple keyword search locally.
"""

import re
import time

import httpx

STORE = "https://vsresell.com"
CACHE_SECONDS = 600

_cache: dict = {"at": 0.0, "products": []}


def _load_products() -> list[dict]:
    if time.time() - _cache["at"] < CACHE_SECONDS and _cache["products"]:
        return _cache["products"]
    products = []
    with httpx.Client(timeout=15, headers={"User-Agent": "vsresell-chat-demo"}) as http:
        for page in range(1, 20):
            r = http.get(f"{STORE}/products.json", params={"limit": 250, "page": page})
            r.raise_for_status()
            batch = r.json()["products"]
            if not batch:
                break
            products += batch
    _cache.update(at=time.time(), products=products)
    return products


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9.]+", text.lower())


def search(query: str, size: str = "", limit: int = 8) -> list[dict]:
    """Return in-stock items whose title/tags/brand match the query words (and size, if given)."""
    q_tokens = _tokens(query)
    size = size.strip().lower()
    results = []
    for p in _load_products():
        haystack = " ".join([p["title"], p.get("vendor", ""), " ".join(p.get("tags", []))])
        h_tokens = set(_tokens(haystack))
        score = sum(1 for t in q_tokens if t in h_tokens)
        if not q_tokens or score < max(1, len(q_tokens) - 1):  # allow one missing word
            continue
        for v in p["variants"]:
            if not v.get("available"):
                continue
            if size:
                # Shoes: the size is the variant title ("11").
                # Clothing: one "Default Title" variant, size at the end of the product
                # title ("... Hoodie M", "... T-Shirt XL").
                if v["title"] == "Default Title":
                    if size not in _tokens(p["title"])[-3:]:
                        continue
                elif size not in _tokens(v["title"]):
                    continue
            results.append(
                {
                    "title": p["title"],
                    "size": v["title"] if v["title"] != "Default Title" else "",
                    "price_cad": v["price"],
                    "url": f"{STORE}/products/{p['handle']}",
                    "_score": score,
                }
            )
            break
    results.sort(key=lambda r: -r["_score"])
    for r in results:
        del r["_score"]
    return results[:limit]


if __name__ == "__main__":
    for q, s in [("jordan 4", ""), ("jordan", "11"), ("carhartt jacket", ""), ("vintage band tee", "")]:
        hits = search(q, s)
        print(f"\n{q!r} size={s!r}: {len(hits)} hits")
        for h in hits[:4]:
            print("  ", h["title"], "|", h["size"], "|", h["price_cad"])
