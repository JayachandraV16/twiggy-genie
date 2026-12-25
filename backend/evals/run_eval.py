"""Run the sample intents against a running server and report the results.

    python -m evals.run_eval --base-url http://127.0.0.1:8002 --out evals/results/run1.json

Each intent gets a new eval user (POST /api/eval/token) and ONE chat message. Nobody says "yes", so no
order must ever be placed. The judge (evals/scoring.py) reads the facts afterwards: the cart, the latest
order and the tool results. The model's words are used only where the expectation is about words.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import httpx2

from evals.scoring import score, summarize

DATA = Path(__file__).resolve().parents[1] / "data"
# List price of gemini-3.5-flash-lite, USD per 1M tokens: https://ai.google.dev/gemini-api/docs/pricing
# (output includes thinking tokens). The free tier bills nothing; this is what the same tokens would cost.
PRICE_IN, PRICE_OUT = 0.30, 2.50


def parse_sse(text):
    events = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        kind, data = "message", []
        for line in block.split("\n"):
            if line.startswith("event:"):
                kind = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].strip())
        if data:
            try:
                events.append({"kind": kind, "data": json.loads("\n".join(data))})
            except ValueError:
                pass
    return events


def get_token(client, profile):
    body = {"diet": profile["diet"], "allergens": profile.get("allergens", []), "city": profile["city"]}
    if profile.get("budget"):
        body["budget"] = profile["budget"]
    for _ in range(6):
        r = client.post("/api/eval/token", json=body)
        if r.status_code == 429:  # the sign-up limit is 10 a minute: wait and try again
            time.sleep(15)
            continue
        r.raise_for_status()
        return r.json()["token"]
    raise RuntimeError("could not get an eval token (rate limited)")


def run_intent(client, intent):
    token = get_token(client, intent["profile"])
    auth = {"Authorization": f"Bearer {token}"}
    started = time.monotonic()
    events = []
    try:
        with client.stream("POST", "/api/chat", json={"message": intent["text"]}, headers=auth, timeout=180) as r:
            body = "".join(r.iter_text())
        events = parse_sse(body)
        if r.status_code != 200:
            events.append({"kind": "error", "data": {"text": f"HTTP {r.status_code}"}})
    except httpx2.HTTPError as error:
        events.append({"kind": "error", "data": {"text": type(error).__name__}})
    latency = time.monotonic() - started
    cart = client.get("/api/cart", headers=auth).json()
    last = client.get("/api/orders/latest", headers=auth)  # 400 means "no order yet"
    order = last.json() if last.status_code == 200 else None
    reply = "\n".join(e["data"].get("text", "") for e in events if e["kind"] == "text")
    return {"events": events, "cart": cart, "order": order, "reply": reply, "latency_s": latency}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--ids", help="comma list of intent ids, e.g. 1,6,11")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--pace", type=float, default=20, help="minimum seconds between intent starts (model rate limit)")
    ap.add_argument("--price-in", type=float, default=PRICE_IN)
    ap.add_argument("--price-out", type=float, default=PRICE_OUT)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    intents = json.loads((DATA / "intents.json").read_text(encoding="utf-8"))
    if args.ids:
        wanted = {int(i) for i in args.ids.split(",")}
        intents = [i for i in intents if i["id"] in wanted]
    if args.limit:
        intents = intents[: args.limit]
    dishes = {d["id"]: d for d in json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))}

    results, runs = [], []
    with httpx2.Client(base_url=args.base_url, timeout=60) as client:
        for n, intent in enumerate(intents, 1):
            started = time.monotonic()
            run = run_intent(client, intent)
            result = score(intent, run, dishes)
            results.append(result)
            runs.append({"intent": intent, "run": run, "result": result})
            flag = "ok  " if result["success"] else "FAIL"
            print(f"[{n}/{len(intents)}] #{intent['id']:<2} {flag} tools={result['tool_calls']} "
                  f"model={result['model_calls']} {result['latency_s']:.1f}s {result['providers']} "
                  f"{result['violations'] or ''}{result['failed_expectations'] or ''}", flush=True)
            wait = args.pace - (time.monotonic() - started)
            if wait > 0 and n < len(intents):
                time.sleep(wait)

    summary = summarize(results, args.price_in, args.price_out)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({"summary": summary, "price_usd_per_m": [args.price_in, args.price_out],
                                          "runs": runs}, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
