"""Measures how well the AI reads replies.

    python -m app.evals sample          the 41 given replies
    python -m app.evals held_out        our own replies, set 1
    python -m app.evals held_out_2      our own replies, set 2, written after set 1 found a problem
    python -m app.evals sample --repeat asks 3 times, to see if the answers change
"""

import argparse
import csv
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from app.config import ROOT, get_settings
from app.understand import Context, NotSafe, OpenInvoice, Unavailable, ask, check

STOPS_EMAILS = {"promise", "says_paid", "dispute"}


def contexts(cases: list[dict]) -> list[Context]:
    rows = list(csv.DictReader((ROOT / "invoices.csv").open()))
    owner = {r["invoice_no"]: r["customer"] for r in rows}
    by_id = {c["id"]: c for c in cases}
    out = []
    for case in cases:
        before = [e for i in case.get("after", []) for e in by_id[i]["expected"]]
        customer = owner[case["thread"][0]]
        invoices = []
        for r in rows:
            if r["customer"] != customer:
                continue
            mine = [e for e in before if e["invoice"] == r["invoice_no"]]
            promises = [(e["amount"] * 100, date.fromisoformat(e["date"])) for e in mine if e["action"] == "promise"]
            dispute = any(e["action"] == "dispute" for e in mine)
            invoices.append(OpenInvoice(
                r["invoice_no"], int(r["amount_inr"]) * 100, date.fromisoformat(r["due_date"]),
                "disputed" if dispute else "promised" if promises else "chasing", promises,
                "Customer raised a problem earlier" if dispute else None))
        out.append(Context(date.fromisoformat(case["received"]), customer, case["thread"], invoices, case["text"]))
    return out


def answer(c: Context, temperature: float = 0) -> list[dict]:
    """The same path the real agent uses: ask, then check."""
    try:
        found = check(c, ask(c, get_settings(), temperature))
    except NotSafe as why:
        return [dict(invoice=n, action="hand_to_person", why=str(why)) for n in c.about]
    except Unavailable as why:
        return [dict(invoice=n, action="no_answer", why=str(why)) for n in c.about]
    return [dict(invoice=d.invoice_no, action=d.action,
                 **({"amount": d.amount_paise / 100} if d.amount_paise else {}),
                 **({"date": str(d.promised_date)} if d.promised_date else {})) for d in found]


def score(expected: list[dict], got: list[dict]) -> dict:
    key = lambda items: sorted((e["invoice"], e["action"]) for e in items)
    want, have = key(expected), key(got)
    right = want == have
    order = lambda items: sorted(items, key=lambda e: (e["invoice"], e["action"], e.get("date", "")))
    pairs = list(zip(order(expected), order(got))) if right else []
    return dict(
        right=right,
        amount=all(a.get("amount") == b.get("amount") for a, b in pairs if "amount" in a) if right else None,
        date=all(a.get("date") == b.get("date") for a, b in pairs) if right else None,
        harmful=any(e["action"] in STOPS_EMAILS and (e["invoice"], e["action"]) not in want for e in got),
        person="hand_to_person" in {a for _, a in have} and not right,
        no_answer="no_answer" in {a for _, a in have})


def run(name: str, repeat: bool) -> bool:
    cases = json.loads((ROOT / "evals" / f"{name}.json").read_text())
    ready = contexts(cases)
    with ThreadPoolExecutor(12) as pool:
        got = list(pool.map(answer, ready))
        again = [list(pool.map(lambda c: answer(c, 0.7), ready)) for _ in range(3)] if repeat else []
    scores = [score(c["expected"], g) for c, g in zip(cases, got)]
    for case, g, s in zip(cases, got, scores):
        if not (s["right"] and s["amount"] and s["date"]):
            print(f"\n[{case['id']}] {case['text']}\n   want {case['expected']}\n   got  {g}")
    n, right = len(cases), sum(s["right"] for s in scores)
    print(f"\n{name}: {n} replies")
    print(f"  Right action:                {right}/{n}")
    print(f"  Right amount, of those:      {sum(bool(s['amount']) for s in scores)}/{right}")
    print(f"  Right date, of those:        {sum(bool(s['date']) for s in scores)}/{right}")
    print(f"  Harmful mistakes:            {sum(s['harmful'] for s in scores)}")
    print(f"  Sent to a person needlessly: {sum(s['person'] for s in scores)}")
    print(f"  AI gave no answer:           {sum(s['no_answer'] for s in scores)}")
    if repeat:
        plain = lambda items: sorted(json.dumps({k: v for k, v in e.items() if k != "why"}, sort_keys=True)
                                     for e in items)
        same = sum(plain(a) == plain(b) == plain(c) for a, b, c in zip(*again))
        bad = sum(score(c["expected"], g)["harmful"] for r in again for c, g in zip(cases, r))
        print(f"  Same answer 3 times (temperature 0.7): {same}/{n}, harmful in those runs: {bad}")
    return not any(s["harmful"] or s["no_answer"] for s in scores)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m app.evals")
    parser.add_argument("set", choices=["sample", "held_out", "held_out_2"])
    parser.add_argument("--repeat", action="store_true")
    args = parser.parse_args()
    if not get_settings().ai_is_set:
        raise SystemExit("Put LLM_API_KEY in .env first. See .env.example.")
    raise SystemExit(0 if run({"sample": "sample_replies"}.get(args.set, args.set), args.repeat) else 1)
