#!/usr/bin/env python3
"""Validate a SiteTopology document and run simple queries on it.

JSON Schema covers shape; this script covers what JSON Schema cannot:
  - node ids unique (case-insensitive, as OCPP names are)
  - OCPP node ids equal the canonical id derived from their ComponentType/VariableType
  - OCPP tier parents are correct; containment tree resolves and is acyclic
  - OCPP 2.1 reported XxxParent values resolve, and are lifted into derived hyperedges
  - hyperedge members resolve; directed edges have disjoint sources/targets
  - cross-domain (site <-> OCPP) edges land on the right OCPP boundary components (warning)
  - cross-domain edges carry evidence (warning: these links are not observable over OCPP)

Usage:
  validate_site_topology.py SCHEMA DOC                 validate, print summary
  validate_site_topology.py SCHEMA DOC --impact NODE   what goes down / is inhibited if NODE fails or operates
  validate_site_topology.py SCHEMA DOC --incidence OUT.csv   write node x hyperedge incidence table
Exit code 1 on errors (warnings do not fail).
"""
import argparse
import csv
import json
import sys
from collections import defaultdict, deque

from jsonschema import Draft202012Validator

TOPOLOGY = {"ChargingStation", "EVSE", "Connector"}

# OCPP components a cross-domain edge of each type should land on (case-insensitive).
# Physical links from site equipment can only reach a station through these device-model stubs;
# control/data links reach the station (or EVSE) as a whole via the CSMS or a LocalController.
BOUNDARY = {
    "feeds": {"electricalfeed"},
    "protects": {"electricalfeed"},
    "trips": {"upstreamprotectiontrigger"},
    "gates": {"localavailabilitysensor", "switch", "emergencystopsensor"},
    "limits": {"chargingstation", "evse", "localcontroller"},
    "communicates": {"chargingstation", "localcontroller", "datalink", "networkconfiguration"},
}

LIFT = {  # OCPP 2.1 hierarchy variable -> hyperedge type
    "ElectricalParent": "feeds",
    "CommunicationParent": "communicates",
    "PhysicalParent": "contains",
    "LogicalParent": "logical",
}


def shorthand(component):
    """OCPP 2.1 Part 2 §2.20 format: [EvseId[#ConnectorId]/]Component[#Instance]."""
    s = ""
    evse = component.get("evse")
    if evse:
        s = str(evse["id"])
        if "connectorId" in evse:
            s += f"#{evse['connectorId']}"
        s += "/"
    s += component["name"]
    if "instance" in component:
        s += f"#{component['instance']}"
    return s


def canonical_id(ref):
    cid = f"{ref['stationId']}::{shorthand(ref['component'])}"
    var = ref.get("variable")
    if var:
        cid += f".{var['name']}"
        if "instance" in var:
            cid += f"#{var['instance']}"
        if "attributeType" in ref:
            cid += f"@{ref['attributeType']}"
    return cid


def canonical_parent(node):
    """Expected tier parent for an OCPP node; None for ChargingStation (free: site node or root)."""
    ref, kind = node["ocpp"], node["kind"]
    st, comp = ref["stationId"], ref["component"]
    evse = comp.get("evse")
    if kind == "Variable":
        return f"{st}::{shorthand(comp)}"
    if kind == "ChargingStation":
        return None
    if kind == "EVSE":
        return f"{st}::ChargingStation"
    if kind == "Connector":
        return f"{st}::{evse['id']}/EVSE"
    # plain Component: attach at its tier
    if evse and "connectorId" in evse:
        return f"{st}::{evse['id']}#{evse['connectorId']}/Connector"
    if evse:
        return f"{st}::{evse['id']}/EVSE"
    return f"{st}::ChargingStation"


class Topology:
    def __init__(self, doc):
        self.doc = doc
        self.errors, self.warnings = [], []
        self.nodes = {}          # lower(id) -> node
        self.derived = []        # lifted hyperedges

    def err(self, m): self.errors.append(m)
    def warn(self, m): self.warnings.append(m)

    def resolve(self, nid):
        return self.nodes.get(nid.lower())

    def check(self):
        d = self.doc
        for n in d["nodes"]:
            k = n["id"].lower()
            if k in self.nodes:
                self.err(f"duplicate node id (case-insensitive): {n['id']}")
            self.nodes[k] = n

        for n in d["nodes"]:
            p = n["parent"]
            if n["domain"] == "ocpp":
                want = canonical_id(n["ocpp"])
                if n["id"] != want:
                    self.err(f"{n['id']}: id must be canonical '{want}'")
                exp = canonical_parent(n)
                if exp is not None:
                    if p is None or p.lower() != exp.lower():
                        self.err(f"{n['id']}: parent must be '{exp}' (got {p!r})")
                elif p is not None:
                    pn = self.resolve(p)
                    if pn is not None and pn["domain"] != "site":
                        self.err(f"{n['id']}: a ChargingStation's parent must be a site node")
            if p is not None:
                pn = self.resolve(p)
                if pn is None:
                    self.err(f"{n['id']}: parent '{p}' does not exist")
                elif n["domain"] == "site" and pn["domain"] != "site":
                    self.err(f"{n['id']}: site node cannot be contained in OCPP node '{p}'")

        # acyclic containment
        for n in d["nodes"]:
            seen, cur = set(), n
            while cur is not None and cur["parent"] is not None:
                if cur["id"].lower() in seen:
                    self.err(f"containment cycle through {n['id']}")
                    break
                seen.add(cur["id"].lower())
                cur = self.resolve(cur["parent"])

        # lift OCPP 2.1 reported parents into derived hyperedges (one per parent+type)
        grouped = defaultdict(list)
        for n in d["nodes"]:
            for var, values in n.get("reportedParents", {}).items():
                for v in values:
                    pid = f"{n['ocpp']['stationId']}::{v}"
                    pn = self.resolve(pid)
                    if pn is None:
                        self.err(f"{n['id']}: {var}='{v}' does not resolve to a node ({pid})")
                        continue
                    grouped[(LIFT[var], pn["id"])].append(n["id"])
        for (etype, src), tgts in grouped.items():
            self.derived.append({"id": f"~{etype}:{src}", "type": etype, "sources": [src],
                                 "targets": tgts, "derived": True})

        # hyperedges
        hids = set()
        for e in d["hyperedges"]:
            if e["id"].lower() in hids:
                self.err(f"duplicate hyperedge id: {e['id']}")
            hids.add(e["id"].lower())
            ends = e.get("sources", []) + e.get("targets", []) + e.get("members", [])
            missing = [m for m in ends if self.resolve(m) is None]
            for m in missing:
                self.err(f"hyperedge {e['id']}: unknown node '{m}'")
            if missing:
                continue
            if "sources" in e:
                both = {s.lower() for s in e["sources"]} & {t.lower() for t in e["targets"]}
                if both:
                    self.err(f"hyperedge {e['id']}: node(s) both source and target: {sorted(both)}")
            domains = {self.resolve(m)["domain"] for m in ends}
            if domains == {"site", "ocpp"}:
                allowed = BOUNDARY.get(e["type"])
                if allowed:
                    for m in ends:
                        n = self.resolve(m)
                        if n["domain"] == "ocpp" and n["ocpp"]["component"]["name"].lower() not in allowed:
                            self.warn(f"hyperedge {e['id']} ({e['type']}): OCPP end '{m}' is not a "
                                      f"boundary component for this type {sorted(allowed)}")
                if not e.get("evidence"):
                    self.warn(f"hyperedge {e['id']}: crosses site/OCPP boundary without evidence "
                              f"(not observable over OCPP)")

    # ---------- queries ----------
    def all_edges(self):
        return self.doc["hyperedges"] + self.derived

    def children(self):
        ch = defaultdict(list)
        for n in self.doc["nodes"]:
            if n["parent"]:
                ch[n["parent"].lower()].append(n["id"])
        return ch

    def impact(self, start):
        """Effect of `start` failing/operating.
        down: de-energized (feeds, trips, containment); inhibited: blocked by a gates edge;
        offline: lost data path (communicates) - charging may continue but the CSMS sees an outage.
        Precedence down > inhibited > offline."""
        sn = self.resolve(start)
        if sn is None:
            raise SystemExit(f"unknown node: {start}")
        ch = self.children()
        mode_of = {"feeds": "down", "trips": "down", "gates": "inhibited", "communicates": "offline"}
        out = defaultdict(list)
        for e in self.all_edges():
            if e["type"] in mode_of and "sources" in e:
                for s in e["sources"]:
                    out[s.lower()].append(e)
        hier = {n["ocpp"]["stationId"].lower() for n in self.doc["nodes"]
                if n["domain"] == "ocpp" and "ElectricalParent" in n.get("reportedParents", {})}
        rank = {"offline": 1, "inhibited": 2, "down": 3}
        state, assumptions = {sn["id"]: "down"}, []
        q = deque([sn["id"]])
        while q:
            cur = q.popleft()
            cm = state[cur]
            nxt = [(c, cm) for c in ch[cur.lower()]]          # containment shares fate
            if cm == "down":
                for e in out[cur.lower()]:
                    nxt += [(t, mode_of[e["type"]]) for t in e["targets"]]
            cn = self.resolve(cur)
            if cn["domain"] == "ocpp" and cn["kind"] == "Component":
                st = f"{cn['ocpp']['stationId']}::ChargingStation"
                name = cn["ocpp"]["component"]["name"].lower()
                if cm == "down" and name == "electricalfeed" and cn["ocpp"]["stationId"].lower() not in hier:
                    assumptions.append(f"{cur}: station reports no ElectricalParent hierarchy -> whole {st} assumed down")
                    nxt.append((st, "down"))
                elif cm in ("inhibited", "offline"):
                    nxt.append((st, cm))                       # sensor/link state applies to its station
            for t, m in nxt:
                t = self.resolve(t)["id"]
                if rank[m] > rank.get(state.get(t), 0):
                    state[t] = m; q.append(t)
        # roll-up: a station whose EVSEs are all down is down
        for n in self.doc["nodes"]:
            if n.get("kind") == "ChargingStation":
                evses = [c for c in ch[n["id"].lower()] if self.resolve(c).get("kind") == "EVSE"]
                if evses and all(state.get(c) == "down" for c in evses):
                    state[n["id"]] = "down"
        state.pop(sn["id"], None)
        return state, assumptions

    def incidence(self, path):
        edges = self.all_edges()
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["node", "domain", "class_or_kind"] + [f"{e['id']} ({e['type']})" for e in edges])
            for n in self.doc["nodes"]:
                row = [n["id"], n["domain"], n.get("class") or n.get("kind")]
                for e in edges:
                    k = n["id"].lower()
                    cell = ""
                    if k in {s.lower() for s in e.get("sources", [])}: cell = "S"
                    elif k in {t.lower() for t in e.get("targets", [])}: cell = "T"
                    elif k in {m.lower() for m in e.get("members", [])}: cell = "M"
                    row.append(cell)
                w.writerow(row)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("schema"); ap.add_argument("doc")
    ap.add_argument("--impact"); ap.add_argument("--incidence")
    a = ap.parse_args()
    schema = json.load(open(a.schema)); doc = json.load(open(a.doc))
    v = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    serr = sorted(v.iter_errors(doc), key=lambda e: list(e.absolute_path))
    for e in serr:
        print(f"SCHEMA  /{'/'.join(map(str, e.absolute_path))}: {e.message[:200]}")
    if serr:
        sys.exit(1)
    t = Topology(doc); t.check()
    for m in t.errors: print("ERROR  ", m)
    for m in t.warnings: print("WARN   ", m)
    nd = doc["nodes"]
    print(f"OK schema | {len(nd)} nodes ({sum(n['domain']=='ocpp' for n in nd)} ocpp, "
          f"{sum(n['domain']=='site' for n in nd)} site) | {len(doc['hyperedges'])} hyperedges "
          f"+ {len(t.derived)} derived from OCPP 2.1 XxxParent | {len(t.errors)} errors, {len(t.warnings)} warnings")
    if t.errors:
        sys.exit(1)
    if a.incidence:
        t.incidence(a.incidence); print(f"incidence table -> {a.incidence}")
    if a.impact:
        state, assume = t.impact(a.impact)
        pick = lambda m, f: sorted(x for x, v in state.items() if v == m and f(t.resolve(x)))
        topo = lambda n: n.get("kind") in ("ChargingStation", "EVSE")
        print(f"\nIMPACT of {a.impact}")
        for m in ("down", "inhibited", "offline"):
            print(f"  {m:9} stations/EVSEs:", pick(m, topo) or "-")
        print("  site assets de-energized:  ", pick("down", lambda n: n["domain"] == "site") or "-")
        for m in assume: print("  assumption:", m)

if __name__ == "__main__":
    main()
