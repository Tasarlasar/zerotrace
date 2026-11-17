"""End-to-end checks against a RUNNING API after `zerotrace-cli demo-replay` (scenario 1 and 2).

Prints each check with the evidence it saw and exits 1 if any fails. Read-only except for the human
actions it performs as named demo users (check plan, containment recommendation, refused approvals).
Usage: backend/.venv/bin/python scripts/verify_live.py [base_url]
"""
from __future__ import annotations

import sys

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000") + "/api/v1"
PW = "ChangeMe-demo1"
failed: list[str] = []
http = httpx.Client(timeout=60)
tokens: dict[str, dict] = {}


def h(role: str) -> dict:
    if role not in tokens:
        r = http.post(f"{BASE}/auth/login", json={"username": role.lower(), "password": PW})
        r.raise_for_status()
        tokens[role] = {"authorization": f"Bearer {r.json()['token']}"}
    return tokens[role]


def get(role: str, path: str):
    r = http.get(BASE + path, headers=h(role))
    r.raise_for_status()
    return r.json()


def post(role: str, path: str, body: dict | None = None) -> httpx.Response:
    return http.post(BASE + path, headers=h(role), json=body or {})


def check(name: str, ok: bool, evidence: str) -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}\n        {evidence}")
    if not ok:
        failed.append(name)


def incident_with(source_id: str) -> dict:
    for i in get("QM", "/incidents?include_closed=true&limit=200")["items"]:
        mem = {m["source_id"]: m for m in get("QM", f"/incidents/{i['id']}/members")["members"]}
        if source_id in mem and mem[source_id]["membership"] in ("member", "pending_batch"):
            return i
    raise SystemExit(f"no incident contains {source_id}")


# ---------------------------------------------------------------- scenario 1
s1 = incident_with("C-S1-2")
members = {m["source_id"]: m for m in get("QM", f"/incidents/{s1['id']}/members")["members"]}
live = {k: v["membership"] for k, v in members.items() if v["membership"] in ("member", "pending_batch")}
check("S1 a single candidate incident links C-S1-1..5", {"C-S1-1", "C-S1-2", "C-S1-3", "C-S1-4", "C-S1-5"} <= set(live),
      f"incident {s1['id'][:8]} members: {live}")
check("S1 negative controls are not members", not ({"C-S1-NC1", "C-S1-NC2"} & set(live)),
      f"NC1 membership: {members.get('C-S1-NC1', {}).get('membership')}")
ex = get("QM", f"/incidents/{s1['id']}/explanation")
link = next(x for x in ex["links"] if {x["a"], x["b"]} == {"C-S1-1", "C-S1-3"})
terms = {t["term"]: t for t in link["terms"]}
check("S1 link explanation cites lot L-7701 and supplier S-07 with weights",
      "L-7701" in terms["shared_material_lot"]["shared"] and "S-07" in terms["shared_supplier"]["shared"],
      f"C-S1-1 / C-S1-3 score {link['score']}: lot weight {terms['shared_material_lot']['weight']}, "
      f"supplier weight {terms['shared_supplier']['weight']}, text weight {terms['text_similarity']['weight']}")
c4 = members["C-S1-4"]
codes = [c["batch_code"] for c in c4["batch"]["candidates"]]
check("S1 missing-batch complaint C-S1-4: ambiguous candidates, needs a person",
      c4["membership"] == "pending_batch" and c4["batch"]["needs_human_confirmation"] and codes[:2] == ["B402", "B380"]
      and not c4["batch"]["confirmed_batches"],
      f"membership {c4['membership']}, candidates {[(c['batch_code'], c['probability']) for c in c4['batch']['candidates']]}, "
      f"confirmed {c4['batch']['confirmed_batches']}")
sc = get("QM", f"/incidents/{s1['id']}/scope")
by = lambda lst, st, k: sorted({x[k] for x in lst if x["status"] == st})  # noqa: E731
check("S1 impacted batches: confirmed / unverified",
      by(sc["batch"], "confirmed", "batch_code") == ["B205", "B206", "B401", "B402"]
      and by(sc["batch"], "unverified", "batch_code") == ["B380"],
      f"confirmed {by(sc['batch'], 'confirmed', 'batch_code')}, unverified {by(sc['batch'], 'unverified', 'batch_code')}, "
      f"lead suspect lot {sc['lead_suspect_lots']}")
check("S1 impacted customers: confirmed A,B,C,E; potential D",
      by(sc["customer"], "confirmed", "customer_ref") == [f"CUST-S1-{x}" for x in "ABCE"]
      and by(sc["customer"], "potential", "customer_ref") == ["CUST-S1-D"],
      f"confirmed {by(sc['customer'], 'confirmed', 'customer_ref')}, potential {by(sc['customer'], 'potential', 'customer_ref')}, "
      f"units {sc['units_exposed']}")
plan = post("QM", f"/incidents/{s1['id']}/check-plan").json()
checks = plan["checks"]
check("S1 check engine proposes ordered checks with reasons",
      [c["rank"] for c in checks] == list(range(1, len(checks) + 1)) and all(c["why"] for c in checks[:8]),
      "top 5: " + "; ".join(f"{c['rank']}. {c['code']} ({c['domain']})" for c in checks[:5]) + f" of {len(checks)}")
res = get("CSA", f"/incidents/{s1['id']}/resolutions")["resolutions"]
check("S1 remedies recommended and blocked until approved",
      len(res) == 5 and all(r["status"] == "proposed" and r["blocked_reason"] for r in res),
      f"{len(res)} remedies, statuses {sorted({r['status'] for r in res})}, e.g. '{res[0]['blocked_reason']}', "
      f"tiers {sorted({r['tier'] for r in res})}, drafts sent: {sum(d['status'] == 'sent' for r in res for d in r['drafts'])}")
offer = next(d for d in res[0]["drafts"] if d["kind"] == "remedy_offer")
r_adv = post("CSA", f"/resolutions/{res[0]['id']}/advance", {"to": "offered", "note": "try"})
r_send = post("CSA", f"/drafts/{offer['id']}/send")
r_qi = post("QI", f"/resolutions/{res[0]['id']}/approve", {"reason": "try"})
r_ex = post("EXEC", f"/resolutions/{res[0]['id']}/approve", {"reason": "try"})
check("S1 money actions refused before a person approves, and for the wrong roles",
      (r_adv.status_code, r_send.status_code, r_qi.status_code, r_ex.status_code) == (403, 403, 403, 403),
      f"advance={r_adv.status_code} send={r_send.status_code} QI approve={r_qi.status_code} EXEC approve={r_ex.status_code}")
cont = post("QM", f"/incidents/{s1['id']}/containment/recommend").json()
r_c = post("QI", f"/approval-tasks/{cont['task_id']}/containment", {"approve": True, "reason": "try"})
check("S1 containment is a pending QM decision; QI refused",
      cont["status"] == "pending" and r_c.status_code == 403 and cont["payload"]["external_write"] is False,
      f"hold list {[b['batch_code'] for b in cont['payload']['batches']]}, QI decision={r_c.status_code}")
alerts = get("QM", "/alerts?limit=100")["alerts"]
kinds = sorted({a["kind"] for a in alerts})
check("Alerts raised for new incidents and batch confirmation", {"incident_candidate", "batch_confirmation_needed"} <= set(kinds),
      f"alert kinds seen by QM: {kinds}")

# ---------------------------------------------------------------- scenario 2
s2 = incident_with("C-S2-2")
m2 = {m["source_id"]: m["membership"] for m in get("QM", f"/incidents/{s2['id']}/members")["members"]}
check("S2 a separate incident groups C-S2-1..4; negative control only a watch link",
      s2["id"] != s1["id"] and all(m2.get(k) in ("member", "pending_batch") for k in ("C-S2-1", "C-S2-2", "C-S2-3", "C-S2-4"))
      and m2.get("C-S2-N", "watch") == "watch", f"incident {s2['id'][:8]} members {m2}")
sc2 = get("QM", f"/incidents/{s2['id']}/scope")
rng = sorted((x["from"], x["to"], x["status"]) for x in sc2["serial_range"])
check("S2 one batch, one run; suspect serial range potential, rest unverified",
      by(sc2["batch"], "confirmed", "batch_code") == ["B310"] and {x["run_ref"] for x in sc2["production_run"]} == {"R-L3-1207"}
      and (4412, 4701, "potential") in rng, f"batch B310, run R-L3-1207, ranges {rng}")
plan2 = post("QM", f"/incidents/{s2['id']}/check-plan").json()["checks"]
check("S2 check engine leads with process checks", [c["code"] for c in plan2[:3]] == ["PRC-01", "PKG-01", "EQP-01"],
      "top 3: " + ", ".join(f"{c['code']} {c['title']}" for c in plan2[:3]))
lw = post("QI", f"/incidents/{s2['id']}/evidence/log-window", {"run_ref": "R-L3-1207", "parameter": "capper_head_4_torque"})
rng2 = sorted((x["from"], x["to"], x["status"]) for x in get("QM", f"/incidents/{s2['id']}/scope")["serial_range"])
check("S2 process-log evidence widens the suspect range to 4410-4730", lw.status_code == 200 and (4410, 4730, "potential") in rng2,
      f"log-window status {lw.status_code}; ranges now {rng2}")
res2 = get("CSA", f"/incidents/{s2['id']}/resolutions")["resolutions"]
check("S2 remedies recommended and blocked", res2 and all(r["status"] == "proposed" and r["blocked_reason"] for r in res2),
      f"{len(res2)} remedies, all proposed and blocked")
pro = post("CSA", f"/incidents/{s2['id']}/resolutions/propose", {"proactive": True}).json()["resolutions"]
n_pro = sum(r["origin"] == "proactive" for r in pro)
check("S2 proactive outreach drafts for 12 customers in range, none sent", n_pro == 12 and
      all(d["status"] == "draft" for r in pro if r["origin"] == "proactive" for d in r["drafts"]), f"{n_pro} proactive remedies, drafts unsent")

# ---------------------------------------------------------------- safety, audit
health = http.get(f"{BASE}/health").json()
check("Audit hash chain verifies", health["audit_chain_ok"] is True, f"health: {health}")
print(f"\n{len(failed)} failed" if failed else "\nall checks passed")
sys.exit(1 if failed else 0)
