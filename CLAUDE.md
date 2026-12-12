# CLAUDE.md — site-topology-explorer

Context for Claude Code sessions working in this repo.

## What this is

A notation, schema, validator and interactive viewer for **charging-site topology**. It joins the OCPP 2.0.1/2.1 device model (station → EVSE → connector, plus components and variables) with non-OCPP site assets: switchgear, transformers, EMS, fire alarm panel, network gateway.

The model is a **containment tree plus typed hyperedges**:

- **Containment:** each node's single `parent` field. Never a hyperedge.
- **Every other relationship:** an entry in `hyperedges[]` with a `type`, `sources` and `targets` (or `members` for undirected `colocated`), plus optional `attributes` and `evidence`.

The live page is published by GitHub Pages from `main` / root at https://dhananjayanand.github.io/site-topology-explorer/. A push to `main` redeploys it in about a minute; there's no build step.

The owner (DJ) works on EV charging infrastructure at protocol depth: OCPP internals, CEC DSA uptime and downtime reporting. Answers and code comments should be grounded in the spec, using exact OCPP field names and section references.

## Layout

| Path | Role |
|---|---|
| `index.html` | The whole viewer in one file: Cytoscape.js 3.30.2 and fcose 2.2.0 from CDNs, with the sample **embedded** in `<script type="application/json" id="sample">` |
| `data/site_topology.schema.json` | JSON Schema, draft 2020-12, `$id` `urn:ocpp2-project:site-topology:0.1.0` |
| `data/site_topology_sample.json` | Sample site "Lot A" (invented data): 2 stations (CS01 DC on OCPP 2.1, CS02 L2 on OCPP 2.0.1), MSB1, TA2/PP1, EPO, FACP, EMS, LTE gateway |
| `tools/validate_site_topology.py` | The cross-reference rules JSON Schema can't express, plus `--impact` and `--incidence` |
| `tools/embed_sample.py` | Copies `data/site_topology_sample.json` into `index.html` |

## Commands

```bash
pip install jsonschema                     # only dependency for the tools
S=data/site_topology.schema.json; D=data/site_topology_sample.json
python3 tools/validate_site_topology.py $S $D                    # expect: 0 errors, 0 warnings
python3 tools/validate_site_topology.py $S $D --impact =SAF-EPO1 # down / inhibited / offline sets
python3 tools/validate_site_topology.py $S $D --incidence out.csv
python3 tools/embed_sample.py            # after editing the sample, then commit both files
python3 tools/embed_sample.py --check    # exits 1 if index.html is stale
python3 -m http.server 8000              # view the page locally at http://localhost:8000/
```

**Gotcha:** editing `data/site_topology_sample.json` does **not** change the page until you run `tools/embed_sample.py`.

## Notation (keep it stable)

**OCPP node id:** `<stationId>::[EvseId[#ConnectorId]/]Component[#Instance][.Variable[#varInstance]][@AttributeType]`

- The part after `::` is the OCPP 2.1 Part 2 §2.20 value format for `ElectricalParent` / `CommunicationParent` / `PhysicalParent` / `LogicalParent`. Don't invent another format.
- The station prefix exists because station identity lives only in the WebSocket URL path; no payload carries it.
- Examples: `CS01::ChargingStation`, `CS01::1/EVSE`, `CS01::1#1/Connector`, `CS01::AcDcConverter#1`, `CS01::1/EVSE.Power@MaxSet`.
- `/ # @ . :` and whitespace are reserved in names and instances. The OCPP wire schema allows them; escaping is not implemented.
- OCPP names are case-insensitive, so id uniqueness and lookups are case-insensitive.

**Site node id:** an IEC 81346-style reference designation (`=` function, `-` product, `+` location), e.g. `=PWR-MSB1-QA3`. The letter codes in the sample are illustrative.

**`ocpp` object:** the wire `ComponentType` / `VariableType` copied exactly (name and instance maxLength 50). The schema is deliberately stricter than the wire on one point: `evse.id` and `connectorId` must be ≥ 1, as the Information Model says, while the wire schema only says "integer".

## Invariants the validator enforces (don't weaken them)

1. An OCPP node's `id` equals the canonical id derived from its `ocpp` key.
2. Tier parents are fixed: Variable → its component; Component → the tier its `evse` field names; Connector → EVSE; EVSE → ChargingStation. A ChargingStation's parent may be a site node (or null). A site node can never sit inside an OCPP node.
3. The containment tree is acyclic. Every reference resolves.
4. `reportedParents` (OCPP 2.1 XxxParent values, one array entry per variable instance) are lifted into **derived** hyperedges, one per (type, parent): ElectricalParent→`feeds`, CommunicationParent→`communicates`, PhysicalParent→`contains`, LogicalParent→`logical`. Derived ids start with `~`.
5. **Boundary landing (warning):** a hyperedge with both site and OCPP members must land on the right OCPP components:

   | Type | Allowed OCPP ends |
   |---|---|
   | `feeds`, `protects` | ElectricalFeed |
   | `trips` | UpstreamProtectionTrigger |
   | `gates` | LocalAvailabilitySensor, Switch, EmergencyStopSensor |
   | `limits` | ChargingStation, EVSE, LocalController |
   | `communicates` | ChargingStation, LocalController, DataLink, NetworkConfiguration |

6. **Evidence (warning):** a site↔OCPP hyperedge with no `evidence` is flagged, because OCPP can't observe these links. This is where CEC DSA excluded-downtime attestation hangs.

## Impact semantics (Python and JS must agree)

The impact query is implemented twice, as `Topology.impact()` in the validator and `impact()` in `index.html`. Change both together, and check the results match for `=SAF-EPO1`, `=PWR-MSB1-QA4`, `CS01::AcDcConverter#1`, `=SAF-FACP1` and `=COM-KF1`.

- `feeds`, `trips` and containment spread **down**; `gates` gives **inhibited**; `communicates` gives **offline**. Precedence is down > inhibited > offline. `contains`, `limits`, `meters` and `colocated` don't spread.
- A station whose `ElectricalFeed` is down **and that reports no ElectricalParent hierarchy** is assumed entirely down, and the output says so. This is the OCPP 2.0.1 case (CS02).
- An inhibited or offline component carries that state to its station.
- A station whose EVSEs are all down rolls up to down.

Expected on the sample: `=SAF-EPO1` takes both stations and all 4 EVSEs down, plus QA3, QA4, TA2, PP1-QA1 and PP1-QA2. `CS01::AcDcConverter#1` takes only `CS01::1/EVSE` down.

## Page conventions (`index.html`)

- It stays one self-contained file: no build, no bundler, libraries pinned from cdnjs or jsdelivr. If fcose fails to load, the page falls back to the built-in `cose` layout.
- Values from loaded JSON are **text, never markup**: use the `esc()` helper or `textContent`.
- It reads well in light and dark themes, follows `prefers-color-scheme`, and stacks under 900px.
- Palette: stone `#e7e4df`, ink, brick `#c8371e`, white panels; night `#171513`. Font: Schibsted Grotesk.
- Test it headless with Playwright: load `index.html`, check there are no `pageerror` events and that `#stats` shows the counts, then type a node id into `#q` and read `#imp`.

## Spec references

- OCPP 2.1 Ed.2 Part 1 ch. 4, "Device Model hierarchy" (new in 2.1): the four XxxParent variables, plus `Label`.
- OCPP 2.1 Ed.2 Part 2 §2.20: their value format and read-only variable definitions.
- OCPP 2.0.1 Ed.4 Part 1: the 3-tier model and ComponentType / VariableType / EVSEType.
- Boundary components (`ElectricalFeed`, `UpstreamProtectionTrigger`, `LocalAvailabilitySensor`, `OverCurrentProtection`, `RCD`, `PowerContactor`, `AcDcConverter`, `DistributionPanel`, `LocalController`) come from the standardized component list.

## Open items / next steps

- Warn when a `contains` hyperedge only repeats a node's `parent`.
- Add `--export dot` (Graphviz clusters plus diamond hyperedge nodes), `--export cyjs` (Cytoscape Desktop; compound nodes won't import there, use Groups) and `--export hif` (HyperNetX/XGI; containment becomes `contains` hyperedges).
- Design an escaping scheme for reserved characters in OCPP names.
- Add a CI workflow that runs the validator on `data/` and `tools/embed_sample.py --check`.
