"""Phase 24 spike: write the CPQ booked amounts into the RCA pricing fields of the Draft historical order lines
(your decision: write CPQ amounts, no pricing engine). NetUnitPrice = CPQ net unit price, TotalLineAmount = CPQ line total."""
import json
import sys
from sfapi import OUT, Sf

fixture = sys.argv[1]
sf = Sf(f"spike_{fixture}")
state = json.loads((OUT / f"{fixture}_state.json").read_text(encoding="utf-8"))
src = {r["Id"]: r for r in sf.query("SELECT Id, UnitPrice, TotalPrice FROM OrderItem WHERE Id IN ('" + "','".join(state["items"].keys()) + "')")}
for source_id, target_id in state["items"].items():
    s = src[source_id]
    body = {"NetUnitPrice": s["UnitPrice"], "TotalLineAmount": s["TotalPrice"]}
    r = sf.call("PATCH", f"sobjects/OrderItem/{target_id}", body=body)
    print(target_id, body, r.status_code, r.text[:300])
