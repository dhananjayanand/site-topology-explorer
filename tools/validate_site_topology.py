#!/usr/bin/env python3
"""Validate a SiteTopology document and run simple queries on it.

JSON Schema covers shape; this script covers what JSON Schema cannot:
  - node ids unique (case-insensitive, as OCPP names are)
  - ids equal the canonical id derived from the node's own keys (ocpp, ocppObject, iec61850)
  - containment: tier parents, station-scoped objects live in their own station, IED > LD > LN; acyclic
  - OCPP 2.1 reported XxxParent values resolve, are acyclic per variable, and are lifted into derived hyperedges
  - OCPP component / variable names are checked against the standardized list (data/ocpp21_components.json, from the
    OCPP 2.1 Appendices CSV); vendor-specific names only warn
  - hyperedge members resolve; directed edges have disjoint sources/targets
  - endpoint kinds per hyperedge type (e.g. 'authorizes' goes IdToken -> EVSE; 'session' has exactly one EVSE)
  - ChargingProfile purpose vs target (ChargingStationMaxProfile -> station, TxProfile -> EVSE) and transactionId agreement
  - IEC 61850: logical-node class vs the equipment it 'represents'; SCL sclType and CIM class vs site class, and each other (warnings), unique CIM mRIDs (error)
  - cross-domain (site <-> OCPP) edges land on the right OCPP boundary components (warning)
  - redundancy groups: >= 2 distinct sources, 1 <= minWorking <= n, no node both source and target
  - assets: asset.modelRef resolves to assetModels[]; part number / manufacturer agree with the model (warning); unused models (warning)
  - cross-domain edges carry evidence (warning: these links are not observable over OCPP)

Usage:
  validate_site_topology.py SCHEMA DOC                 validate, print summary
  validate_site_topology.py SCHEMA DOC --impact NODE[,NODE...]   what goes down / is inhibited / offline if NODE fails or operates
  validate_site_topology.py SCHEMA DOC --incidence OUT.csv   write node x hyperedge incidence table
  validate_site_topology.py SCHEMA DOC --impact-all OUT.json write the impact result for every node (parity test with index.html)
Exit code 1 on errors (warnings do not fail).
"""
import argparse
import csv
import json
import sys
from collections import defaultdict, deque
from pathlib import Path

from jsonschema import Draft202012Validator

# OCPP components a cross-domain (site <-> ocpp) edge of each type should land on (case-insensitive).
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

CATALOG_PATH = Path(__file__).resolve().parent.parent / "data" / "ocpp21_components.json"

LIFT = {  # OCPP 2.1 hierarchy variable -> hyperedge type
    "ElectricalParent": "feeds",
    "CommunicationParent": "communicates",
    "PhysicalParent": "contains",
    "LogicalParent": "logical",
}

# --- impact semantics (index.html implements the same table; change both together) ---
MODE_OF = {"feeds": "down", "trips": "down", "gates": "inhibited", "communicates": "offline"}
RANK = {"offline": 1, "inhibited": 2, "down": 3}
# An iec61850 or ocppObject child of a de-energized parent only loses function ('offline'): an IED losing its
# supply does not operate its breaker, and a ChargingProfile survives a station outage. OCPP device-model
# components (including ConnectedEV) share fate as before.
SWITCHING_LN = {"XCBR", "XSWI"}      # an LN of these classes in state 'down' has opened its equipment
AFFECTED_TYPES = ("session", "reserves")

# --- IEC 61850 mapping tables ---
# LN class -> site classes it may be bound to by 'represents' (only classes that identify one device type).
LN_EQUIPMENT = {
    "XCBR": {"CircuitBreaker"},
    "XSWI": {"Disconnector", "TransferSwitch", "Contactor"},
    "TCTR": {"CurrentTransformer"},
    "TVTR": {"VoltageTransformer"},
    "YPTR": {"Transformer"},
    "ZBAT": {"BatteryStorage"},
    "ZINV": {"BatteryStorage", "PVInverter", "Generator"},
}
# IEC TR 61850-90-8 E-mobility LNs -> the OCPP node they model: (kind, component name or None).
# DEEV (electric vehicle) maps to the OCPP 2.1 ConnectedEV component.
LN_OCPP = {"DESE": ("EVSE", None), "DEAO": ("Connector", None), "DEDO": ("Connector", None), "DEEV": ("Component", "connectedev")}
SCL_TYPE = {  # site class -> SCL ConductingEquipment / PowerTransformer type
    "CircuitBreaker": {"CBR"}, "Disconnector": {"DIS"}, "CurrentTransformer": {"CTR"}, "VoltageTransformer": {"VTR"},
    "Transformer": {"PTR"}, "BatteryStorage": {"BAT"}, "Generator": {"GEN"}, "PVInverter": {"CON", "GEN"},
}
# Site class -> IEC 61970-301 CIM classes it may be annotated with (`cim.class`). A class absent here (Meter, EMS,
# gateways, ...) has no CIM topology equivalent. Switchboard / Panelboard are not ConductingEquipment: they are
# modelled in CIM as EquipmentContainers, and which one is a modelling choice.
CIM_CLASS = {
    "Site": {"Substation"}, "Switchboard": {"Substation", "VoltageLevel", "Bay"}, "Panelboard": {"VoltageLevel", "Bay"},
    "UtilityService": {"EnergySource"}, "Transformer": {"PowerTransformer"}, "Busbar": {"BusbarSection"},
    "CircuitBreaker": {"Breaker", "LoadBreakSwitch", "Recloser"}, "Disconnector": {"Disconnector", "GroundDisconnector"},
    "Fuse": {"Fuse"}, "Contactor": {"Switch"}, "TransferSwitch": {"Switch", "LoadBreakSwitch"},
    "CurrentTransformer": {"CurrentTransformer"}, "VoltageTransformer": {"PotentialTransformer"},
    "BatteryStorage": {"PowerElectronicsConnection", "BatteryUnit"}, "PVInverter": {"PowerElectronicsConnection", "PhotoVoltaicUnit"},
    "Generator": {"SynchronousMachine", "AsynchronousMachine"},
}
# SCL ConductingEquipment / PowerTransformer type -> the CIM classes that mean the same thing.
SCL_TO_CIM = {"CBR": {"Breaker", "LoadBreakSwitch", "Recloser"}, "DIS": {"Disconnector", "GroundDisconnector"}, "CTR": {"CurrentTransformer"},
              "VTR": {"PotentialTransformer"}, "PTR": {"PowerTransformer"}}
# Only these components pass their state to the whole station. Any other component that goes offline (a charge post,
# a cabinet whose controller is still up) affects only what hangs below it.
STATION_LINKS = {"datalink", "networkconfiguration", "controller", "localcontroller", "ocppcommctrlr"}   # losing one cuts the CSMS link
STATION_SENSORS = {"localavailabilitysensor", "emergencystopsensor", "switch", "upstreamprotectiontrigger"}
MEASURING_LN = {"TCTR", "TVTR", "MMXU", "MMTR", "MSQI"}


def shorthand(component):
    """OCPP 2.1 Part 2 §2.21 format: [EvseId[#ConnectorId]/]Component[#Instance]."""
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


def ln_name(n):
    return f"{n.get('lnPrefix', '')}{n['lnClass']}{n['lnInst']}"


def canonical_node_id(n):
    d = n["domain"]
    if d == "ocpp":
        return canonical_id(n["ocpp"])
    if d == "ocppObject":
        return f"{n['scope']}::{n['kind']}:{n['key']}"
    if d == "iec61850":
        if n["kind"] == "IED":
            return n["ied"]
        if n["kind"] == "LogicalDevice":
            return f"{n['ied']}.{n['ldInst']}"
        return f"{n['ied']}.{n['ldInst']}/{ln_name(n)}"
    return None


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


def kind_of(n):
    """The node's kind (ocpp / ocppObject / iec61850) or its class (site)."""
    return n.get("kind") or n.get("class")


def lnc(n):
    return n.get("lnClass") if n["domain"] == "iec61850" and n["kind"] == "LogicalNode" else None


def station_of(n):
    if n["domain"] == "ocpp":
        return n["ocpp"]["stationId"].lower()
    if n["domain"] == "ocppObject" and n["scope"].lower() != "csms":
        return n["scope"].lower()
    return None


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

    # ---------- validation ----------
    def check(self):
        d = self.doc
        for n in d["nodes"]:
            k = n["id"].lower()
            if k in self.nodes:
                self.err(f"duplicate node id (case-insensitive): {n['id']}")
            self.nodes[k] = n

        for n in d["nodes"]:
            p = n["parent"]
            dom = n["domain"]
            want = canonical_node_id(n)
            if want is not None and n["id"] != want:
                self.err(f"{n['id']}: id must be canonical '{want}'")
            pn = self.resolve(p) if p is not None else None
            if p is not None and pn is None:
                self.err(f"{n['id']}: parent '{p}' does not exist")
            if dom == "ocpp":
                exp = canonical_parent(n)
                if exp is not None:
                    if p is None or p.lower() != exp.lower():
                        self.err(f"{n['id']}: parent must be '{exp}' (got {p!r})")
                elif pn is not None and pn["domain"] != "site":
                    self.err(f"{n['id']}: a ChargingStation's parent must be a site node")
            elif dom == "ocppObject":
                if n["scope"].lower() == "csms":
                    if pn is not None and pn["domain"] != "site":
                        self.err(f"{n['id']}: a CSMS-scoped object must be contained in a site node")
                else:
                    if self.resolve(f"{n['scope']}::ChargingStation") is None:
                        self.err(f"{n['id']}: scope '{n['scope']}' has no ChargingStation node")
                    if pn is not None and station_of(pn) != n["scope"].lower():
                        self.err(f"{n['id']}: must be contained in a node of station {n['scope']} (got {p!r})")
                    if pn is not None and pn["domain"] == "ocpp" and pn["kind"] == "Variable":
                        self.err(f"{n['id']}: cannot be contained in a Variable")
            elif dom == "iec61850":
                if n["kind"] == "IED":
                    if pn is not None and pn["domain"] != "site":
                        self.err(f"{n['id']}: an IED must be contained in a site node (its enclosure)")
                elif n["kind"] == "LogicalDevice":
                    if pn is None or pn.get("kind") != "IED" or pn["id"] != n["ied"]:
                        self.err(f"{n['id']}: parent must be IED '{n['ied']}'")
                else:
                    if p is None or p != f"{n['ied']}.{n['ldInst']}":
                        self.err(f"{n['id']}: parent must be LogicalDevice '{n['ied']}.{n['ldInst']}'")
                    if n["lnClass"] in LN_OCPP and n.get("namespace") is None:
                        self.warn(f"{n['id']}: {n['lnClass']} is defined in IEC TR 61850-90-8; set 'namespace'")
            elif dom == "site":
                if pn is not None and pn["domain"] != "site":
                    self.err(f"{n['id']}: site node cannot be contained in {pn['domain']} node '{p}'")
                ic = n.get("iec61850")
                if ic and n["class"] in SCL_TYPE and ic["sclType"] not in SCL_TYPE[n["class"]]:
                    self.warn(f"{n['id']}: sclType {ic['sclType']} unusual for class {n['class']} (expected {sorted(SCL_TYPE[n['class']])})")
                cim = n.get("cim")
                if cim:
                    if n["class"] not in CIM_CLASS:
                        self.warn(f"{n['id']}: class {n['class']} has no CIM topology equivalent, so 'cim' is unexpected")
                    elif cim["class"] not in CIM_CLASS[n["class"]]:
                        self.warn(f"{n['id']}: cim.class {cim['class']} unusual for class {n['class']} (expected {sorted(CIM_CLASS[n['class']])})")
                    if ic and ic["sclType"] in SCL_TO_CIM and cim["class"] not in SCL_TO_CIM[ic["sclType"]]:
                        self.warn(f"{n['id']}: cim.class {cim['class']} disagrees with sclType {ic['sclType']} (expected {sorted(SCL_TO_CIM[ic['sclType']])})")

        # CIM mRIDs are unique identifiers
        mrids = {}
        for n in d["nodes"]:
            m = (n.get("cim") or {}).get("mRID")
            if m is not None:
                if m in mrids:
                    self.err(f"{n['id']}: cim.mRID '{m}' already used by {mrids[m]}")
                mrids[m] = n["id"]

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
                    grouped[(var, pn["id"])].append(n["id"])
        for (var, src), tgts in grouped.items():
            # `via` names the OCPP variable the edge was lifted from (the type alone can't say it)
            self.derived.append({"id": f"~{LIFT[var]}:{src}", "type": LIFT[var], "sources": [src],
                                 "targets": tgts, "derived": True, "via": var})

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
            self.check_endpoints(e)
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
        self.check_profiles()
        self.check_signs_acyclic()
        self.check_catalog()
        self.check_assets()
        self.check_hierarchy_acyclic()

    # ---------- endpoint rules ----------
    def check_endpoints(self, e):
        t, eid = e["type"], e["id"]
        S = [self.resolve(m) for m in e.get("sources", [])]
        T = [self.resolve(m) for m in e.get("targets", [])]
        M = [self.resolve(m) for m in e.get("members", [])]

        def need(side, nodes, kinds, domain=None):
            for n in nodes:
                if kind_of(n) not in kinds or (domain and n["domain"] != domain):
                    self.err(f"hyperedge {eid} ({t}): {side} '{n['id']}' is a {n['domain']} {kind_of(n)}; expected {sorted(kinds)}")

        if t == "authorizes":
            need("source", S, {"IdToken", "GroupIdToken"}); need("target", T, {"ChargingStation", "EVSE", "Connector"})
        elif t == "groups":
            need("source", S, {"GroupIdToken"}); need("target", T, {"IdToken"})
        elif t == "prices":
            need("source", S, {"Tariff"}); need("target", T, {"ChargingStation", "EVSE", "Connector", "IdToken", "GroupIdToken"})
        elif t == "signs":
            need("source", S, {"Certificate"}); need("target", T, {"Certificate"})
        elif t == "secures":
            need("source", S, {"Certificate"}); need("target", T, {"NetworkConnectionProfile", "ChargingStation", "EVSE", "Connector", "Component"})
        elif t == "configures":
            need("source", S, {"NetworkConnectionProfile"}); need("target", T, {"Component"}, "ocpp")
        elif t == "monitors":
            need("source", S, {"VariableMonitor"}); need("target", T, {"Variable", "Component", "EVSE", "Connector", "ChargingStation"}, "ocpp")
        elif t == "reserves":
            need("source", S, {"IdToken", "GroupIdToken"}); need("target", T, {"EVSE", "ChargingStation"}, "ocpp")
            if len(T) != 1:   # ReserveNowRequest.evseId is optional: omitted = any EVSE of the station
                self.err(f"hyperedge {eid} (reserves): a reservation names one EVSE, or the ChargingStation when evseId is omitted (got {len(T)} targets)")
            for k in ("IdToken", "GroupIdToken"):
                if sum(kind_of(n) == k for n in S) > 1:
                    self.err(f"hyperedge {eid} (reserves): at most one {k} per reservation")
            if T and S:
                self.same_station(eid, S + T)
        elif t == "session":
            self.check_session(e, M)
        elif t == "represents":
            for n in S:
                if n["domain"] != "iec61850":
                    self.err(f"hyperedge {eid} (represents): source '{n['id']}' must be an iec61850 node")
            for n in T:
                if n["domain"] == "iec61850":
                    self.err(f"hyperedge {eid} (represents): target '{n['id']}' must not be an iec61850 node")
            self.check_represents(e, S, T)
        elif t == "controls":
            for n in S:
                c = lnc(n)
                if c == "CSWI":
                    need("target", T, {"LogicalNode"}, "iec61850")
                    for x in T:
                        if lnc(x) not in SWITCHING_LN:
                            self.err(f"hyperedge {eid} (controls): CSWI '{n['id']}' controls '{x['id']}', which is not an XCBR/XSWI")
                elif kind_of(n) == "DERControl":
                    need("target", T, {"ChargingStation", "EVSE"}, "ocpp")
                elif n["domain"] == "site" and n["class"] == "CSMS":
                    need("target", T, {"ChargingProfile", "DERControl", "ChargingStation", "EVSE"})
        elif t == "supports":     # mechanical: a Base carries equipment; a Base is never itself carried by another edge's target
            need("source", S, {"Base"}, "site")
            for x in T:
                if kind_of(x) == "Base":
                    self.err(f"hyperedge {eid} (supports): target '{x['id']}' is a Base; a Base only appears as a source")
        elif t == "redundancy":   # k-of-n: the targets need at least attributes.minWorking of the sources
            k = e.get("attributes", {}).get("minWorking")
            ids = [n["id"].lower() for n in S]
            if len(S) < 2:
                self.err(f"hyperedge {eid} (redundancy): a group needs at least 2 sources (got {len(S)})")
            if len(set(ids)) != len(ids):
                self.err(f"hyperedge {eid} (redundancy): a source is listed twice")
            if isinstance(k, int) and not 1 <= k <= len(S):
                self.err(f"hyperedge {eid} (redundancy): minWorking {k} must be between 1 and the {len(S)} sources")
            both = set(ids) & {n["id"].lower() for n in T}
            if both:
                self.err(f"hyperedge {eid} (redundancy): {sorted(both)} is both a source and a target")
        elif t == "trips":
            for n in S:
                if lnc(n) == "PTRC":
                    for x in T:
                        if lnc(x) not in SWITCHING_LN:
                            self.err(f"hyperedge {eid} (trips): PTRC '{n['id']}' trips '{x['id']}', which is not an XCBR/XSWI")
        elif t == "meters":
            for n in S:
                if n["domain"] == "iec61850" and lnc(n) not in MEASURING_LN:
                    self.err(f"hyperedge {eid} (meters): LN '{n['id']}' ({lnc(n)}) is not a measuring LN {sorted(MEASURING_LN)}")
        elif t == "limits":
            for n in S:
                if kind_of(n) == "ChargingProfile":
                    self.check_profile_target(e, n, T)

    def same_station(self, eid, nodes):
        sts = {station_of(n) for n in nodes if station_of(n)}
        if len(sts) > 1:
            self.err(f"hyperedge {eid}: members span stations {sorted(sts)}; an OCPP relationship is station-scoped")

    def check_session(self, e, M):
        eid = e["id"]
        kinds = defaultdict(list)
        for n in M:
            kinds[kind_of(n)].append(n)
        ok = {"EVSE", "Connector", "IdToken", "GroupIdToken", "ChargingProfile", "Tariff", "Component", "Variable"}
        for n in M:
            if kind_of(n) not in ok:
                self.err(f"hyperedge {eid} (session): member '{n['id']}' ({kind_of(n)}) cannot take part in a transaction")
        if len(kinds["EVSE"]) != 1:
            self.err(f"hyperedge {eid} (session): a transaction runs on exactly one EVSE (got {len(kinds['EVSE'])})")
        for k in ("Connector", "IdToken", "GroupIdToken"):
            if len(kinds[k]) > 1:
                self.err(f"hyperedge {eid} (session): at most one {k} per transaction (got {len(kinds[k])})")
        if kinds["EVSE"] and kinds["Connector"]:
            ev = kinds["EVSE"][0]["ocpp"]["component"]["evse"]["id"]
            cv = kinds["Connector"][0]["ocpp"]["component"]["evse"]["id"]
            if ev != cv:
                self.err(f"hyperedge {eid} (session): Connector '{kinds['Connector'][0]['id']}' is not on EVSE '{kinds['EVSE'][0]['id']}'")
        evs = [n for n in kinds["Component"] if n["ocpp"]["component"]["name"].lower() == "connectedev"]
        if len(evs) > 1:
            self.err(f"hyperedge {eid} (session): at most one ConnectedEV per transaction (got {len(evs)})")
        for n in evs:
            if kinds["EVSE"] and n["ocpp"]["component"].get("evse", {}).get("id") != kinds["EVSE"][0]["ocpp"]["component"]["evse"]["id"]:
                self.err(f"hyperedge {eid} (session): ConnectedEV '{n['id']}' is not on EVSE '{kinds['EVSE'][0]['id']}'")
        self.same_station(eid, M)
        attrs = e.get("attributes", {})
        if "transactionId" not in attrs:
            self.err(f"hyperedge {eid} (session): attributes.transactionId is required")
        for n in kinds["ChargingProfile"]:
            data = n.get("data", {})
            pur = data.get("chargingProfilePurpose")
            if pur == "TxProfile" and data.get("transactionId") != attrs.get("transactionId"):
                self.err(f"hyperedge {eid} (session): TxProfile '{n['id']}' transactionId {data.get('transactionId')!r} != session {attrs.get('transactionId')!r}")
            if pur in ("ChargingStationMaxProfile", "ChargingStationExternalConstraints"):
                self.err(f"hyperedge {eid} (session): {pur} is station-wide, not part of a transaction")

    def check_profile_target(self, e, prof, T):
        """OCPP Part 2 §K01: purpose decides where a ChargingProfile may sit."""
        eid, pur = e["id"], prof.get("data", {}).get("chargingProfilePurpose")
        for x in T:
            if x["domain"] != "ocpp" or x["kind"] not in ("ChargingStation", "EVSE"):
                self.err(f"hyperedge {eid} (limits): ChargingProfile '{prof['id']}' can only limit a ChargingStation or EVSE, not '{x['id']}'")
                continue
            if station_of(x) != prof["scope"].lower():
                self.err(f"hyperedge {eid} (limits): profile '{prof['id']}' (station {prof['scope']}) targets '{x['id']}' of another station")
            if pur in ("ChargingStationMaxProfile", "ChargingStationExternalConstraints") and x["kind"] != "ChargingStation":
                self.err(f"hyperedge {eid} (limits): {pur} applies to the whole station (evseId 0), not EVSE '{x['id']}'")
            if pur == "TxProfile" and x["kind"] != "EVSE":
                self.err(f"hyperedge {eid} (limits): TxProfile applies to an EVSE (evseId > 0), not '{x['id']}'")
            want = 0 if x["kind"] == "ChargingStation" else x["ocpp"]["component"]["evse"]["id"]
            got = e.get("attributes", {}).get("evseId")
            if got is not None and got != want:
                self.err(f"hyperedge {eid} (limits): attributes.evseId {got} does not match target '{x['id']}' (evseId {want})")

    def check_profiles(self):
        seen = defaultdict(list)
        for e in self.doc["hyperedges"]:
            if e["type"] != "limits" or "sources" not in e:
                continue
            for s in e["sources"]:
                n = self.resolve(s)
                if n is None or kind_of(n) != "ChargingProfile":
                    continue
                dt = n.get("data", {})
                for t in e["targets"]:
                    seen[(t.lower(), dt.get("chargingProfilePurpose"), dt.get("stackLevel"))].append(n["id"])
        for (t, pur, lvl), ids in seen.items():
            if len(set(ids)) > 1:
                self.warn(f"{t}: profiles {sorted(set(ids))} share purpose {pur} and stackLevel {lvl}; "
                          f"the station replaces or rejects per Part 2 §K01, so the intended order is ambiguous")

    def check_represents(self, e, S, T):
        eid = e["id"]
        for n in S:
            c = lnc(n)
            if c in LN_EQUIPMENT:
                if not any(x["domain"] == "site" and x["class"] in LN_EQUIPMENT[c] for x in T):
                    self.warn(f"hyperedge {eid} (represents): {c} '{n['id']}' should be bound to {sorted(LN_EQUIPMENT[c])}; targets are {[kind_of(x) for x in T]}")
            elif c in LN_OCPP:
                kind, comp = LN_OCPP[c]
                if not any(x["domain"] == "ocpp" and kind_of(x) == kind and (comp is None or x["ocpp"]["component"]["name"].lower() == comp) for x in T):
                    self.warn(f"hyperedge {eid} (represents): {c} '{n['id']}' (IEC TR 61850-90-8) should be bound to an OCPP {comp or kind}")
                if c in ("DESE", "DEAO", "DEDO"):
                    sts = {station_of(x) for x in T if station_of(x)}
                    if sts and any(n["ied"].lower() != f"ied_{s}" for s in sts):
                        self.warn(f"hyperedge {eid}: {n['id']} is in IED '{n['ied']}' but binds to station(s) {sorted(sts)}")

    def check_assets(self):
        """asset.modelRef must name an assetModels[] entry; part number / manufacturer should agree with it."""
        models = {}
        for m in self.doc.get("assetModels", []):
            if m["id"].lower() in models:
                self.err(f"duplicate assetModels id (case-insensitive): {m['id']}")
            models[m["id"].lower()] = m
        used = set()
        for n in self.doc["nodes"]:
            a = n.get("asset") or {}
            ref = a.get("modelRef")
            if ref is None:
                continue
            m = models.get(ref.lower())
            if m is None:
                self.err(f"{n['id']}: asset.modelRef '{ref}' is not in assetModels")
                continue
            used.add(ref.lower())
            if a.get("partNumber") and a["partNumber"] != m["partNumber"]:
                self.warn(f"{n['id']}: asset.partNumber '{a['partNumber']}' differs from model '{m['id']}' ({m['partNumber']})")
            if a.get("manufacturer") and m.get("manufacturer") and a["manufacturer"] != m["manufacturer"]:
                self.warn(f"{n['id']}: asset.manufacturer '{a['manufacturer']}' differs from model '{m['id']}' ({m['manufacturer']})")
        for k, m in models.items():
            if k not in used:
                self.warn(f"assetModels '{m['id']}' is not referenced by any node")

    def check_catalog(self):
        """Component / variable names against the OCPP 2.1 standardized list. Vendor-specific names are legal OCPP, so warn only."""
        if not CATALOG_PATH.exists():
            self.warn(f"{CATALOG_PATH.name} not found; component names not checked against the OCPP 2.1 list")
            return
        cat = json.load(open(CATALOG_PATH))
        comps = {k.lower(): v for k, v in cat["components"].items()}
        generic = set(cat["genericVariables"]) | set(cat["hierarchyVariables"])
        vendor = defaultdict(list)                         # one warning per unknown component name, not per node
        for n in self.doc["nodes"]:
            if n["domain"] != "ocpp":
                continue
            c = n["ocpp"]["component"]["name"]
            if c.lower() not in comps:
                vendor[c].append(n["id"])
                continue
            v = n["ocpp"].get("variable")
            if v and v["name"] not in generic and v["name"] not in comps[c.lower()]["variables"] and v["name"] not in cat["allVariables"]:
                self.warn(f"{n['id']}: variable '{v['name']}' is not in the OCPP 2.1 variable list")
        for c, ids in vendor.items():
            more = f" and {len(ids) - 1} more" if len(ids) > 1 else ""
            self.warn(f"{ids[0]}{more}: component '{c}' is not in the OCPP 2.1 standardized list (vendor-specific is allowed)")

    def check_hierarchy_acyclic(self):
        """Each XxxParent hierarchy must be a DAG: a component cannot be its own electrical / communication / physical / logical ancestor."""
        for var in LIFT:
            nxt = defaultdict(set)                       # child -> parents
            for n in self.doc["nodes"]:
                for v in n.get("reportedParents", {}).get(var, []):
                    pn = self.resolve(f"{n['ocpp']['stationId']}::{v}")
                    if pn is not None:
                        nxt[n["id"].lower()].add(pn["id"].lower())
            state = {}
            def dfs(u, path):
                state[u] = 1
                for w in nxt[u]:
                    if state.get(w) == 1:
                        self.err(f"{var} cycle: {' -> '.join(path + [u, w])}")
                    elif w not in state:
                        dfs(w, path + [u])
                state[u] = 2
            for u in list(nxt):
                if u not in state:
                    dfs(u, [])

    def check_signs_acyclic(self):
        nxt = defaultdict(set)
        for e in self.doc["hyperedges"]:
            if e["type"] == "signs" and "sources" in e:
                for s in e["sources"]:
                    nxt[s.lower()].update(t.lower() for t in e["targets"])
        state = {}
        def dfs(u, path):
            state[u] = 1
            for v in nxt[u]:
                if state.get(v) == 1:
                    self.err(f"certificate signing cycle: {' -> '.join(path + [u, v])}")
                elif v not in state:
                    dfs(v, path + [u])
            state[u] = 2
        for u in list(nxt):
            if u not in state:
                dfs(u, [])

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
        """Effect of `start` (a node id, or a list of ids failing together) failing/operating.
        A `redundancy` hyperedge is a k-of-n group: its targets suffer attributes.effect once fewer than minWorking sources remain.
        down: de-energized (feeds, trips, containment, an opened XCBR/XSWI); inhibited: blocked by a gates edge;
        offline: lost data path (communicates, chained) - charging may continue but the CSMS or controller sees an outage.
        Precedence down > inhibited > offline.
        Containment shares fate, except that iec61850 nodes and ocppObjects under a *down* parent
        only lose function (offline): an IED losing its supply does not operate its breaker.
        Returns (state, assumptions, affected) where affected lists the session / reserves hyperedges touching a down node."""
        starts = [start] if isinstance(start, str) else list(start)
        sns = []
        for s0 in starts:
            sn0 = self.resolve(s0)
            if sn0 is None:
                raise SystemExit(f"unknown node: {s0}")
            sns.append(sn0)
        # Redundancy groups (k-of-n): a member that enters any non-normal state is lost for the group; once fewer
        # than k members remain, the group's targets suffer attributes.effect (default down). Separate inbound
        # edges to one target stay AND: any one of them failing is enough.
        grp, gin = {}, defaultdict(list)
        for e in self.doc["hyperedges"]:
            if e["type"] == "redundancy":
                a = e.get("attributes", {})
                grp[e["id"]] = {"e": e, "n": len(e["sources"]), "k": int(a["minWorking"]), "effect": a.get("effect", "down"), "lost": 0, "failed": False}
                for s1 in e["sources"]:
                    gin[self.resolve(s1)["id"].lower()].append(e["id"])
        ch = self.children()
        out = defaultdict(list)
        for e in self.all_edges():
            if e["type"] in MODE_OF and "sources" in e:
                for s in e["sources"]:
                    out[s.lower()].append(e)
        rep = defaultdict(list)           # LN id -> represents edges
        for e in self.doc["hyperedges"]:
            if e["type"] == "represents":
                for s in e["sources"]:
                    rep[s.lower()].append(e)
        hier = {n["ocpp"]["stationId"].lower() for n in self.doc["nodes"]
                if n["domain"] == "ocpp" and "ElectricalParent" in n.get("reportedParents", {})}
        state, assumptions = {sn["id"]: "down" for sn in sns}, []
        q = deque(state)
        counted = set()
        while q:
            cur = q.popleft()
            cm = state[cur]
            cn = self.resolve(cur)
            nxt = []
            if cur not in counted:
                counted.add(cur)
                for gid in gin[cur.lower()]:
                    g = grp[gid]
                    g["lost"] += 1
                    if not g["failed"] and g["n"] - g["lost"] < g["k"]:
                        g["failed"] = True
                        nxt += [(t, g["effect"]) for t in g["e"]["targets"]]
            for c in ch[cur.lower()]:                                  # containment shares fate
                cc = self.resolve(c)
                soft = cm == "down" and cc["domain"] in ("iec61850", "ocppObject")
                nxt.append((c, "offline" if soft else cm))
            for e in out[cur.lower()]:
                if cm == "down" or (cm == "offline" and e["type"] == "communicates"):
                    nxt += [(t, MODE_OF[e["type"]]) for t in e["targets"]]
            if cm == "down" and lnc(cn) in SWITCHING_LN:               # the LN has opened its equipment
                for e in rep[cur.lower()]:
                    nxt += [(t, "down") for t in e["targets"]]
            if cn["domain"] == "ocpp" and cn["kind"] == "Component":
                st = f"{cn['ocpp']['stationId']}::ChargingStation"
                name = cn["ocpp"]["component"]["name"].lower()
                if cm == "down" and name == "electricalfeed" and cn["ocpp"]["stationId"].lower() not in hier:
                    assumptions.append(f"{cur}: station reports no ElectricalParent hierarchy -> whole {st} assumed down")
                    nxt.append((st, "down"))
                elif name in STATION_LINKS and cm in ("down", "inhibited", "offline"):
                    nxt.append((st, "offline" if cm == "down" else cm))   # the station's CSMS link / controller is lost
                elif name in STATION_SENSORS and cm in ("inhibited", "offline"):
                    nxt.append((st, cm))                       # a station-wide sensor or switch applies to its station
            for t, m in nxt:
                t = self.resolve(t)["id"]
                if RANK[m] > RANK.get(state.get(t), 0):
                    state[t] = m; q.append(t)
        # roll-up: a station whose EVSEs are all down is down
        for n in self.doc["nodes"]:
            if n.get("kind") == "ChargingStation" and n["domain"] == "ocpp":
                evses = [c for c in ch[n["id"].lower()] if self.resolve(c).get("kind") == "EVSE"]
                if evses and all(state.get(c) == "down" for c in evses):
                    state[n["id"]] = "down"
        affected = sorted(e["id"] for e in self.doc["hyperedges"] if e["type"] in AFFECTED_TYPES and
                          any(state.get(self.resolve(m)["id"]) == "down"
                              for m in e.get("members", []) + e.get("targets", [])))
        for sn in sns:
            state.pop(sn["id"], None)
        groups = {gid: {"lost": g["lost"], "of": g["n"], "needs": g["k"], "failed": g["failed"]} for gid, g in sorted(grp.items()) if g["lost"]}
        return state, assumptions, affected, groups

    def incidence(self, path):
        edges = self.all_edges()
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["node", "domain", "class_or_kind"] + [f"{e['id']} ({e['type']})" for e in edges])
            for n in self.doc["nodes"]:
                row = [n["id"], n["domain"], kind_of(n)]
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
    ap.add_argument("--impact"); ap.add_argument("--incidence"); ap.add_argument("--impact-all")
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
    by = lambda d: sum(n["domain"] == d for n in nd)
    print(f"OK schema | {len(nd)} nodes ({by('ocpp')} ocpp, {by('ocppObject')} ocppObject, {by('iec61850')} iec61850, {by('site')} site) | "
          f"{len(doc['hyperedges'])} hyperedges + {len(t.derived)} derived from OCPP 2.1 XxxParent | "
          f"{len(t.errors)} errors, {len(t.warnings)} warnings")
    if t.errors:
        sys.exit(1)
    if a.incidence:
        t.incidence(a.incidence); print(f"incidence table -> {a.incidence}")
    if a.impact_all:
        res = {}
        for n in nd:
            st, _, af, gr = t.impact(n["id"])
            res[n["id"]] = {"state": dict(sorted(st.items())), "affected": af, "groups": gr}
        json.dump(res, open(a.impact_all, "w"), indent=1, sort_keys=True)
        print(f"impact of every node -> {a.impact_all}")
    if a.impact:
        state, assume, affected, groups = t.impact([x.strip() for x in a.impact.split(",") if x.strip()])
        pick = lambda m, f: sorted(x for x, v in state.items() if v == m and f(t.resolve(x)))
        topo = lambda n: n.get("kind") in ("ChargingStation", "EVSE") and n["domain"] == "ocpp"
        print(f"\nIMPACT of {a.impact}")
        for m in ("down", "inhibited", "offline"):
            print(f"  {m:9} stations/EVSEs:", pick(m, topo) or "-")
        print("  site assets de-energized:  ", pick("down", lambda n: n["domain"] == "site") or "-")
        ln = lambda n: n["domain"] == "iec61850" and n["kind"] == "LogicalNode"
        for m in ("down", "offline"):
            lns = pick(m, ln)
            if lns: print(f"  61850 LNs {m}: {len(lns)}", lns if len(lns) <= 6 else lns[:6] + ["…"])
        for gid, g in groups.items():
            print(f"  redundancy {gid}: {g['lost']} of {g['of']} sources lost, needs {g['needs']} -> " + ("GROUP FAILED" if g["failed"] else "degraded, still supplying"))
        if affected: print("  sessions / reservations affected:", affected)
        for m in assume: print("  assumption:", m)

if __name__ == "__main__":
    main()
