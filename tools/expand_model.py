"""Turn a compact, hand-written model into the full SiteTopology document.

A model file may leave out anything that follows from an id, and may write many similar entries as one.
index.html has the same function (expand()); change both together.

  Ranges      an id with {1..8}, {01..12} or {A,B,C} makes one entry per value (several braces: every combination).
              In that entry's other strings {i}, {j}, {k} are the 1st, 2nd, 3rd value. In sources / targets /
              members / reportedParents, ranges expand into list items.
  Derived     domain, kind, ocpp, parent (OCPP ids); kind, scope, key, parent (OCPP objects);
              kind, ied, ldInst, lnClass, lnPrefix, lnInst, parent (IEC 61850 ids); domain 'site' when 'class' is given.
  Overrides   "overrides": {id: {...}} is merged into the expanded node (objects merge, null deletes).
              Use it for per-unit data on a node that comes from a range.
"""
import copy
import itertools
import re

RANGE = re.compile(r"\{(-?\d+\.\.-?\d+|[^{}]*,[^{}]*)\}")
OBJECT_KINDS = ("IdToken", "GroupIdToken", "ChargingProfile", "Tariff", "Certificate", "NetworkConnectionProfile",
                "DERControl", "VariableMonitor")
OCPP_ID = re.compile(r"^(?P<station>[^:]+)::(?:(?P<evse>\d+)(?:#(?P<conn>\d+))?/)?(?P<name>[^/#@.]+)(?:#(?P<inst>[^/#@.]+))?"
                     r"(?:\.(?P<var>[^/#@.]+)(?:#(?P<vinst>[^/#@.]+))?(?:@(?P<attr>\w+))?)?$")
IEC_ID = re.compile(r"^(?P<ied>[A-Za-z]\w*)(?:\.(?P<ld>\w+)(?:/(?P<prefix>\w*?)(?P<cls>[A-Z]{4})(?P<inst>\d*))?)?$")


def _values(body):
    m = re.fullmatch(r"(-?\d+)\.\.(-?\d+)", body)
    if not m:
        return [x.strip() for x in body.split(",")]
    a, b = m.group(1), m.group(2)
    width = len(a) if a.startswith("0") and len(a) > 1 else 0
    return [str(v).zfill(width) for v in range(int(a), int(b) + 1)]


def ranges(text):
    """Every (string, values) a text with braces stands for."""
    found = list(RANGE.finditer(text))
    if not found:
        return [(text, ())]
    out = []
    for combo in itertools.product(*[_values(m.group(1)) for m in found]):
        s, last = "", 0
        for m, v in zip(found, combo):
            s += text[last:m.start()] + v
            last = m.end()
        out.append((s + text[last:], combo))
    return out


def _fill(x, values):
    """Replace {i} {j} {k} in every string below x."""
    if isinstance(x, str):
        for name, v in zip("ijk", values):
            x = x.replace("{" + name + "}", v)
        return x
    if isinstance(x, list):
        return [_fill(v, values) for v in x]
    if isinstance(x, dict):
        return {k: _fill(v, values) for k, v in x.items()}
    return x


def _spread(items):
    return [s for item in items for s, _ in (ranges(item) if isinstance(item, str) else [(item, ())])]


def _entries(entry):
    """[(concrete entry, came from a range)]"""
    made = ranges(str(entry.get("id", "")))
    if len(made) == 1 and not made[0][1]:
        return [(copy.deepcopy(entry), False)]
    out = []
    for nid, values in made:
        e = _fill(copy.deepcopy(entry), values)
        e["id"] = nid
        out.append((e, True))
    return out


def _derive(n):
    nid = n["id"]
    domain = n.get("domain")
    if domain is None:
        if "class" in n:
            domain = "site"
        elif "::" in nid:
            domain = "ocppObject" if nid.split("::", 1)[1].split(":")[0] in OBJECT_KINDS else "ocpp"
        elif IEC_ID.match(nid):
            domain = "iec61850"
        else:
            return n
        n["domain"] = domain
    if domain == "ocpp":
        m = OCPP_ID.match(nid)
        if not m:
            return n
        if "ocpp" not in n:
            comp = {"name": m["name"]}
            if m["inst"] is not None:
                comp["instance"] = m["inst"]
            if m["evse"] is not None:
                comp["evse"] = {"id": int(m["evse"])}
                if m["conn"] is not None:
                    comp["evse"]["connectorId"] = int(m["conn"])
            ref = {"stationId": m["station"], "component": comp}
            if m["var"] is not None:
                ref["variable"] = {"name": m["var"]}
                if m["vinst"] is not None:
                    ref["variable"]["instance"] = m["vinst"]
                if m["attr"] is not None:
                    ref["attributeType"] = m["attr"]
            n["ocpp"] = ref
        if "kind" not in n:
            if m["var"] is not None:
                n["kind"] = "Variable"
            elif m["name"] == "ChargingStation" and m["evse"] is None:
                n["kind"] = "ChargingStation"
            elif m["name"] == "EVSE" and m["evse"] is not None:
                n["kind"] = "EVSE"
            elif m["name"] == "Connector" and m["conn"] is not None:
                n["kind"] = "Connector"
            else:
                n["kind"] = "Component"
        if "parent" not in n:
            st, evse, conn, kind = m["station"], m["evse"], m["conn"], n["kind"]
            if kind == "Variable":
                n["parent"] = nid.split(".", 1)[0]
            elif kind == "ChargingStation":
                n["parent"] = None
            elif kind == "Connector":
                n["parent"] = f"{st}::{evse}/EVSE"
            elif kind == "Component" and conn is not None:
                n["parent"] = f"{st}::{evse}#{conn}/Connector"
            elif kind == "Component" and evse is not None:
                n["parent"] = f"{st}::{evse}/EVSE"
            else:
                n["parent"] = f"{st}::ChargingStation"
    elif domain == "ocppObject":
        scope, _, rest = nid.partition("::")
        kind, _, key = rest.partition(":")
        n.setdefault("scope", scope)
        n.setdefault("kind", kind)
        n.setdefault("key", key)
        if "parent" not in n:
            n["parent"] = None if scope.lower() == "csms" else f"{scope}::ChargingStation"
    elif domain == "iec61850":
        m = IEC_ID.match(nid)
        if not m:
            return n
        kind = n.setdefault("kind", "LogicalNode" if m["cls"] else "LogicalDevice" if m["ld"] else "IED")
        n.setdefault("ied", m["ied"])
        if m["ld"]:
            n.setdefault("ldInst", m["ld"])
        if m["cls"]:
            n.setdefault("lnClass", m["cls"])
            if m["prefix"]:
                n.setdefault("lnPrefix", m["prefix"])
            n.setdefault("lnInst", m["inst"])
        if "parent" not in n:
            n["parent"] = None if kind == "IED" else m["ied"] if kind == "LogicalDevice" else f"{m['ied']}.{m['ld']}"
    else:
        n.setdefault("parent", None)
    return n


def merge(base, patch):
    """Objects merge key by key, everything else is replaced, null removes the key ('parent' may be set to null)."""
    for k, v in patch.items():
        if v is None and k != "parent":
            base.pop(k, None)
        elif isinstance(v, dict) and isinstance(base.get(k), dict):
            merge(base[k], v)
        else:
            base[k] = copy.deepcopy(v)
    return base


def expand(doc):
    """Return (full document, problems). The input is not changed."""
    problems = []
    out = {k: copy.deepcopy(v) for k, v in doc.items() if k not in ("nodes", "hyperedges", "overrides", "$schema")}
    nodes = []
    for entry in doc.get("nodes", []):
        for n, _ in _entries(entry):
            if isinstance(n.get("reportedParents"), dict):
                n["reportedParents"] = {k: _spread(v) if isinstance(v, list) else v for k, v in n["reportedParents"].items()}
            nodes.append(_derive(n) if isinstance(n.get("id"), str) else n)
    by_id = {str(n.get("id", "")).lower(): n for n in nodes}
    for nid, patch in doc.get("overrides", {}).items():
        if nid.lower() in by_id:
            merge(by_id[nid.lower()], patch)
        else:
            problems.append(f"overrides: no node '{nid}'")
    edges = []
    for entry in doc.get("hyperedges", []):
        for e, _ in _entries(entry):
            for side in ("sources", "targets", "members"):
                if isinstance(e.get(side), list):
                    e[side] = _spread(e[side])
            edges.append(e)
    out["nodes"], out["hyperedges"] = nodes, edges
    return out, problems
