#Asset Management Metamodel
Context for Claude Code sessions working in this repo.

## What this is

A notation, schema, validator and interactive viewer for **charging-site topology**. It joins the OCPP 2.0.1/2.1 device model (station → EVSE → connector, plus components and variables) with OCPP operational objects (tokens, charging profiles, tariffs, certificates…), the IEC 61850 information model (IED → logical device → logical node), and non-OCPP site assets: switchgear, transformers, battery, EMS, fire alarm panel, network gear.

The model is a **containment tree plus typed hyperedges**:

- **Containment:** each node's single `parent` field. Never a hyperedge.
- **Every other relationship:** an entry in `hyperedges[]` with a `type`, `sources` and `targets` (or `members` for the undirected `colocated` and `session`), plus optional `attributes` and `evidence`.

Four node **domains** (`domain` field):

| Domain | What | Id |
|---|---|---|
| `ocpp` | OCPP device model: `ChargingStation`, `EVSE`, `Connector`, `Component`, `Variable` (with `characteristics` / `attribute` = VariableCharacteristicsType / VariableAttributeType) | `<stationId>::<§2.20 shorthand>[.Var][@Attr]` |
| `ocppObject` | OCPP operational objects: `IdToken`, `GroupIdToken`, `ChargingProfile`, `Tariff`, `Certificate`, `NetworkConnectionProfile`, `DERControl`, `VariableMonitor` | `<stationId\|CSMS>::<Kind>:<key>` |
| `iec61850` | `IED`, `LogicalDevice`, `LogicalNode` | `IED_X`, `IED_X.LD1`, `IED_X.LD1/<prefix><lnClass><lnInst>` |
| `site` | Non-OCPP assets; optional `iec61850.sclType` (SCL ConductingEquipment type) and `cim.class` (IEC 61970-301 CIM class) | `=PWR-MSB1-QA3` |

A transaction is a `session` hyperedge whose members are one EVSE plus optional Connector, the `ConnectedEV` component, IdToken, ChargingProfile and Tariff (`attributes.transactionId` required). 

The live page is published by GitHub Pages from `main` / root at https://dhananjayanand.github.io/site-topology-explorer/. A push to `main` redeploys it in about a minute; there's no build step.


## Layout

| Path | Role |
|---|---|
| `index.html` | The whole viewer in one file: Cytoscape.js 3.30.2 and fcose 2.2.0 from CDNs, with the sample **embedded** in `<script type="application/json" id="sample">` |
| `data/site_topology.schema.json` | JSON Schema, draft 2020-12, `$id` `urn:ocpp2-project:site-topology:0.2.0` |
| `data/site_topology_sample.json` | **Example site** (invented data), the illustrative sample the page opens on: one DC station CS01 on OCPP 2.1 (2 EVSE), fed by utility transformer → main switchboard MSB1 (main QA1, shunt-trip feeder QA2 to CS01) with an IEC 61850 protection relay IED_MSB1 (XCBR/CSWI/PTOC/PTRC per breaker, CTs), a utility revenue meter, an emergency power-off, a fire alarm panel, an EMS, LTE gateway + LAN switch, a cloud CSMS, and CS01's OCPP objects (profiles, tokens, tariffs, certificates, a transaction and a reservation). 87 nodes, 44 hyperedges + 17 derived. Opens in the Electrical single-line lens, layered. Built from the earlier two-station "Lot A" sample by `build_example.py` (scratch script, not in the repo) |
| `data/site_topology_16evse.json` | Second sample, modelled from the site owner's description (not a drawing): transformer on a pad → switchboard on another pad (2,500 A main; 2 × 1,200 A feeders, 1 × 100 A) → two power cabinets (5 AC-DC + 12 DC-DC modules each; every third DC-DC module is spare, so modules 1, 2, 4, 5, 7, 8, 10, 11 feed that cabinet's 8 EVSEs in order and 3, 6, 9, 12 feed none) = **one** OCPP station with 16 EVSE × 1 connector, 8 charge posts (2 EVSE each), a site controller on the 100 A feeder holding the CSMS link. 170 nodes (10 `Base` site nodes and 52 IEC 61850 nodes), 48 hyperedges + 35 derived. Selectable in the page's **Sample** menu |
| `data/ocpp21_components.json` | Names only of the 84 standardized components and their variables, generated from the OCPP 2.1 Appendices CSV (`components.csv`, `dm_components_vars.csv`, `variables.csv`). The validator warns on names outside it (vendor-specific names are legal OCPP). Regenerate when the spec changes |
| `tools/validate_site_topology.py` | The cross-reference rules JSON Schema can't express, plus `--impact`, `--impact-all`, `--incidence` |
| `tools/embed_sample.py` | Copies both samples into their `<script type="application/json">` tags in `index.html` (`SAMPLES` map at the top) |

## Commands

```bash
pip install jsonschema                     # only dependency for the tools
S=data/site_topology.schema.json; D=data/site_topology_sample.json
python3 tools/validate_site_topology.py $S $D                    # expect: 0 errors, 0 warnings
python3 tools/validate_site_topology.py $S $D --impact =SAF-EPO1 # down / inhibited / offline sets
python3 tools/validate_site_topology.py $S $D --impact-all out.json  # impact of every node, for the JS parity check
python3 tools/validate_site_topology.py $S $D --incidence out.csv
python3 tools/embed_sample.py            # after editing the sample, then commit both files
python3 tools/embed_sample.py --check    # exits 1 if index.html is stale
python3 -m http.server 8000              # view the page locally at http://localhost:8000/
```

**Editing a sample in `data/` does **not** change the page until you run `tools/embed_sample.py`.**

`schemaVersion` is a `const` (`0.2.0`).

## Notation

**OCPP node id:** `<stationId>::[EvseId[#ConnectorId]/]Component[#Instance][.Variable[#varInstance]][@AttributeType]`

- The part after `::` is the OCPP 2.1 Part 2 §2.21 value format for `ElectricalParent` / `CommunicationParent` / `PhysicalParent` / `LogicalParent`. Don't invent another format.
- The station prefix exists because station identity lives only in the WebSocket URL path; no payload carries it.
- Examples: `CS01::ChargingStation`, `CS01::1/EVSE`, `CS01::1#1/Connector`, `CS01::AcDcConverter#1`, `CS01::1/EVSE.Power@MaxSet`.
- `/ # @ . :` and whitespace are reserved in names and instances. The OCPP wire schema allows them; escaping is not implemented.
- OCPP names are case-insensitive, so id uniqueness and lookups are case-insensitive.

**OCPP object id:** `<scope>::<Kind>:<key>`, scope = a stationId (stored on / negotiated with that station) or `CSMS` (owned by the CSMS, shared across stations). The `:` after the kind can't clash with device-model ids because `:` is reserved there. Station-scoped objects are contained in a node of the same station; CSMS-scoped ones in a site node. `data` mirrors OCPP field names (`ChargingProfileType`, `IdTokenType`, `NetworkConnectionProfileType`, `VariableMonitoringType`, …).

**IEC 61850 id:** IED `IED_MSB1`; LD `IED_MSB1.LD1`; LN `IED_MSB1.LD1/QA3XCBR1` where the LN name is `lnPrefix + lnClass + lnInst` (IEC 61850-7-2). Not the standard's concatenated `LDName/LNName` object reference; `.` and `/` here are just separators. Every LD would also hold LLN0/LPHD; the sample omits them.

**Site node id:** any unique tag without whitespace, e.g. `=PWR-MSB1-QA3`. The samples use drawing-style tags, but the form is not checked and there is no separate `refDes` field. The viewer labels site nodes with `label`, falling back to the id.

**`ocpp` object:** the wire `ComponentType` / `VariableType` copied exactly (name and instance maxLength 50). The schema is deliberately stricter than the wire on one point: `evse.id` and `connectorId` must be ≥ 1, as the Information Model says, while the wire schema only says "integer".

## OCPP 2.1 device-model hierarchy (XxxParent edges)

Part 1 ch. 4 and Part 2 §2.21 define four optional read-only variables on *any* component (value format `[EvseId[#ConnectorId]/]Component[#Instance]`, several instances for several parents): **ElectricalParent** (energy-flow source), **CommunicationParent** (data-flow source), **PhysicalParent** (container), **LogicalParent** (overview), plus **Label** (non-unique display name, node field `reportedLabel`). A node's `reportedParents` holds those values; the validator lifts them into **derived** hyperedges `~feeds:<parent>`, `~communicates:<parent>`, `~contains:<parent>`, `~logical:<parent>`, one per (type, parent), with the parent as source. Each derived edge also carries `via` (the OCPP variable name, e.g. `ElectricalParent`), which the viewer uses as the diamond label and shows in the inspector; the edge `type` alone can't say whether a `feeds` came from a drawing or a station report. Each hierarchy must be acyclic (error). In the sample, CS01 reports a full hierarchy over standardized components:

- electrical: `ElectricalFeed` → `OverCurrentProtection#1` → `AcDcConverter#1/#2` → `EVSE` / `PowerContactor` → `Connector` → `ConnectedEV`; and `ElectricalFeed` → `ELVSupply#1` → `Controller#1`, `DataLink#1`, `Display`, `AirCoolingSystem#n`, `ConnectorPlugRetentionLock`
- communication: `DataLink#1` → `Controller#1` → EVSEs, `TokenReader`, `Display`, sensors; `ISO15118Ctrlr` → `ConnectedEV`; `DataLink#1` → `OCPPCommCtrlr`, `NetworkConfiguration#1`
- physical: `AcDcConverter#n` ⊃ `AirCoolingSystem#n` (both labelled "Fan", as in Part 1 Figure 5), connector ⊃ retention lock
- logical: controllers and per-EVSE components → `ChargingStation` / `EVSE`

Impact consequence: `DataLink#1` or `ELVSupply#1` failing takes `Controller#1` and everything it feeds **offline** (station offline), while `ElectricalFeed` or a converter failing takes the downstream chain **down**. Components the standard does not list (vendor-specific) still validate with a warning.

## CIM annotation (site nodes)

`cim: {class, mRID?}` on a **site** node names the IEC 61970-301 CIM class it would export as (`Breaker`, `PowerTransformer`, `CurrentTransformer`, `PowerElectronicsConnection`, …), parallel to `iec61850.sclType`. **Topology only:** `Terminal` and `ConnectivityNode` are not stored; each `feeds` hyperedge is one ConnectivityNode (as it is for SCL) and each end of it on an equipment is one Terminal. The validator warns when `cim.class` doesn't suit the site class (`CIM_CLASS`), when it disagrees with `sclType` (`SCL_TO_CIM`), or when the class has no CIM topology equivalent (Meter, EMS, gateways), and errors on a duplicate `mRID`.

- Annotated in the samples: Transformer, CircuitBreaker, CurrentTransformer, BatteryStorage. Switchboard / Panelboard are left unannotated on purpose: CIM has no switchboard, only EquipmentContainers (`Substation` / `VoltageLevel` / `Bay`), and which one fits is a modelling choice. No `mRID`s are assigned; a derivation rule (e.g. UUIDv5 of the node id) is an open decision.
- **IEEE 2030.5 is deliberately not used here.** It models DER, metering and pricing as endpoints, not network topology. The CIM classes `PowerElectronicsConnection` / `BatteryUnit` / `PhotoVoltaicUnit` are the newer power-electronics classes; confirm they exist in the CIM version you export to.

### Pilot site 16-EVSE sample

- **Boundary:** three `ElectricalFeed` instances: #1 and #2 are the cabinet feeders (QA2, QA3), #3 is the house-load feed (QA4) for the site controller and the CSMS link. Part 1 says a station with several feeds must represent which feed supplies each EVSE and the house load.
- **Standardized:** `ChargingStation`, `EVSE`, `Connector` (with a `ConnectorType` variable: `cNACS` / `cCCS1` from the spec's ConnectorEnumType), `AcDcConverter`, `ElectricalFeed`, `DataLink`, `Controller`.
- **Vendor-specific (the validator warns once per name):** `PowerCabinet`, `DCDCConverter`, `ChargePost`. OCPP 2.1 has no cabinet, DC-DC converter or charge post. They must be OCPP components, because `XxxParent` values can only name components of the same station.
- **Site controller** = the `Controller#1` component (`LocalController` is the other candidate; confirm). Chain: CSMS → `DataLink#1` → `Controller#1` → cabinets → their EVSEs and posts (`CommunicationParent`).
- **Electrical:** feed → `PowerCabinet#c` → its AC-DC and DC-DC modules; each EVSE's `ElectricalParent` is its own DC-DC module. **The 5 parallel AC-DC modules and the shared DC bus are not a series chain**, so they are not wired to the DC-DC modules: a failed AC-DC module affects only itself. This is optimistic until redundancy groups (AND/OR) exist.
- **Physical:** converters → their cabinet; EVSE 2n-1 and 2n → `ChargePost#n`. `PhysicalParent` (`contains`) does not spread failures, so a dead post does not take its two EVSEs down in the impact view.
- **IEC 61850 (illustrative, not from the site description):** `IED_MSB1` (in the switchboard) holds XCBR, CSWI, PTOC and PTRC per breaker QA1 to QA4, with a `represents` edge per breaker (SCL LNode), `trips` PTRC → XCBR, `controls` CSWI → XCBR and `communicates` PTOC → PTRC. `IED_CS01` is a virtual IED mapping every EVSE and connector to IEC TR 61850-90-8 `DESE` / `DEDO` LNs (16 `represents` edges). No CTs, LAN or IED network are modelled because none were described. A PTRC going down trips its XCBR and de-energises its breaker like any other path.
- **Bases:** each power cabinet and each charge post sits on a `Base` (site class, mechanical; `asset.partNumber` / `serialNumber` / `manufacturer` / `model`), tied to it by a `supports` hyperedge (Base is the source). OCPP components can't have a site node as `parent` (tree tiers are fixed) or `PhysicalParent` (same-station only), so the Base relation has to be a hyperedge. `supports` doesn't spread failures. The ids `=BASE-CAB1/2`, `=BASE-POST1..8` and the lack of part/serial numbers are placeholders.
- Placeholders: connector types alternate (odd EVSE `cNACS`, even `cCCS1`); the station's location on the site is unstated.

## Hyperedge types

| Layer | Type | Meaning / allowed ends |
|---|---|---|
| Electrical | `feeds` | directed energy flow. **One edge = one IEC 61850 ConnectivityNode** (put its SCL path in `attributes.connectivityNode`); `attributes.bidirectional` marks V2X / BESS paths |
| | `protects`, `trips`, `gates`, `meters` | protective device covers / can open / allows-inhibits / measures. `trips` from a PTRC LN must hit an XCBR/XSWI LN; `meters` from an LN must be TCTR/TVTR/MMXU/MMTR/MSQI |
| Control & data | `limits` | EMS or **ChargingProfile** → ChargingStation/EVSE. Purpose rule (Part 2 §K01): `ChargingStationMaxProfile` / `ChargingStationExternalConstraints` → the station (`evseId` 0); `TxProfile` → an EVSE; `TxDefaultProfile` → either |
| | `controls` | CSWI → XCBR/XSWI; CSMS (site) → ChargingProfile/DERControl; DERControl → station/EVSE |
| | `configures`, `monitors` | NetworkConnectionProfile → NetworkConfiguration component; VariableMonitor → Variable/Component |
| | `communicates` | data path; sources are the hub whose loss takes targets offline |
| OCPP | `authorizes` | IdToken/GroupIdToken → EVSE/Connector/ChargingStation where accepted |
| | `groups` | GroupIdToken → member IdTokens |
| | `session` | **members**: exactly one EVSE, ≤1 Connector (on that EVSE), ≤1 IdToken, ≤1 `ConnectedEV` (same EVSE), any ChargingProfiles/Tariff; all one station; a TxProfile's `data.transactionId` must equal `attributes.transactionId` |
| | `reserves` | ≤1 IdToken + ≤1 GroupIdToken → exactly one EVSE |
| | `prices` | Tariff → station/EVSE/Connector/IdToken/GroupIdToken |
| | `signs`, `secures` | issuer Certificate → subject Certificate (acyclic); Certificate → NetworkConnectionProfile / station / component it authenticates |
| IEC 61850 | `represents` | LogicalNodes → the equipment / OCPP node they model: the SCL `LNode` relation. One edge per equipment lists *all* its LNs. IEC TR 61850-90-8 mapping: DESE → EVSE, DEAO/DEDO → Connector, DEEV → the `ConnectedEV` component |
| Structure | `contains`, `logical`, `supports`, `colocated` | physical container, logical parent, mechanical support (a site `Base` → the equipment it carries; the Base is only ever a source), undirected grouping |

LN classes the sample uses: XCBR, CSWI, PTOC, PTRC, MMXU, MMTR, TCTR, ZBAT, ZINV (IEC 61850-7-4 / 7-420 families); DRCC = DER supervisory control (7-420); DESE, DEAO, DEDO, DEEV from IEC TR 61850-90-8:2016 Annex C (transitional namespace). Data objects per LN are **not** modelled beyond optional `dataObjects[]`.

**Verified against the OCPP 2.1 Edition 1 files** (2025-01-23): the ChargingProfile purposes (including `PriorityCharging`, `LocalGeneration`) and kinds (including `Dynamic`), IdTokenEnumType, certificate use enums, NetworkConnectionProfile required fields, MonitorEnumType (incl. `TargetDelta`), DERControlEnumType, and the component list. Corrections the spec forced: the DER controllers are **`DCDERCtrlr` / `ACDERCtrlr`** (EVSE tier), not `DERCtrlr`; `V2XChargingCtrlr` is EVSE tier; a connected vehicle is the **`ConnectedEV`** component, so there is no Vehicle node; the hierarchy variables are Part 2 **§2.21**, not §2.20; `evseId` is optional in ReserveNow.

## Invariants the validator enforces (don't weaken them)

1. A node's `id` equals the canonical id derived from its own keys (`ocpp`; `scope`+`kind`+`key`; `ied`/`ldInst`/`lnClass`…).
2. Tier parents are fixed: Variable → its component; Component → the tier its `evse` field names; Connector → EVSE; EVSE → ChargingStation. A ChargingStation's parent may be a site node (or null). A site node can never sit inside a non-site node. IED → site node; LD → its IED; LN → its LD. Station-scoped objects sit in their own station.
3. The containment tree is acyclic. Every reference resolves.
4. `reportedParents` (OCPP 2.1 XxxParent values, one array entry per variable instance) are lifted into **derived** hyperedges, one per (type, parent): ElectricalParent→`feeds`, CommunicationParent→`communicates`, PhysicalParent→`contains`, LogicalParent→`logical`. Derived ids start with `~`.
5. **Endpoint kinds** per type (table above) are **errors**.
6. **Boundary landing (warning):** a hyperedge with both site and OCPP members must land on the right OCPP components:

   | Type | Allowed OCPP ends |
   |---|---|
   | `feeds`, `protects` | ElectricalFeed |
   | `trips` | UpstreamProtectionTrigger |
   | `gates` | LocalAvailabilitySensor, Switch, EmergencyStopSensor |
   | `limits` | ChargingStation, EVSE, LocalController |
   | `communicates` | ChargingStation, LocalController, DataLink, NetworkConfiguration |

7. **Evidence (warning):** a site↔OCPP hyperedge with no `evidence` is flagged, because OCPP can't observe these links. This is where CEC DSA excluded-downtime attestation hangs.
8. **IEC 61850 (warnings):** an XCBR must be bound to a CircuitBreaker, TCTR to a CurrentTransformer, ZBAT to BatteryStorage, etc.; DESE/DEAO/DEDO/DEEV to the matching OCPP kind; `iec61850.sclType` must suit the site class; two profiles with the same (target, purpose, stackLevel) are ambiguous.

## Impact semantics (Python and JS must agree)

The impact query is implemented twice, as `Topology.impact()` in the validator and `impact()` in `index.html`. Change both together, then run the parity check below.

- `feeds`, `trips` and containment spread **down**; `gates` gives **inhibited**; `communicates` gives **offline**, and **offline keeps spreading along further `communicates` edges** (LAN switch → IED → measuring LN). Precedence is down > inhibited > offline. Everything else (`contains`, `limits`, `meters`, `controls`, `represents`, `colocated`, all OCPP relationship types) doesn't spread.
- **Soft containment:** under a *down* parent, `iec61850` nodes and `ocppObject`s go **offline**, not down; OCPP device-model components, including `ConnectedEV`, still share fate. An IED losing supply does not operate its breaker; a ChargingProfile survives a station outage.
- **Switching LNs:** an XCBR/XSWI logical node in state *down* (queried directly, or reached via `trips`) has *operated*, so the equipment named by its `represents` edge goes down. This is how `PTRC → XCBR LN → =PWR-MSB1-QA2 → CS01` works.
- **Station-wide state:** only link components (`DataLink`, `NetworkConfiguration`, `Controller`, `LocalController`, `OCPPCommCtrlr`; any of down/inhibited/offline makes the **station offline**) and station-wide sensors / switches (`LocalAvailabilitySensor`, `EmergencyStopSensor`, `Switch`, `UpstreamProtectionTrigger`; inhibited/offline passes to the station) pass their state to the whole station. Any other component going offline (a charge post, a cabinet whose controller is up) affects only what hangs below it. Python `STATION_LINKS` / `STATION_SENSORS` and the same sets in `index.html`.
- A station whose `ElectricalFeed` is down **and that reports no ElectricalParent hierarchy** is assumed entirely down, and the output says so. This is the OCPP 2.0.1 case; no bundled sample exercises it now (the earlier two-station sample had a 2.0.1 station).
- An inhibited or offline component carries that state to its station.
- A station whose EVSEs are all down rolls up to down.
- **Affected:** every `session` or `reserves` hyperedge with a down member/target is listed (a transaction is interrupted, a reservation can't be honoured).

Expected on the Example site: `=SAF-EPO1` takes `=PWR-MSB1-QA2`, CS01 and both EVSEs down, and affects TXN1 and RS1. `CS01::AcDcConverter#1` takes only `CS01::1/EVSE` down (affects TXN1). `IED_MSB1.LD1/QA2PTRC1` takes its `QA2XCBR1`, `=PWR-MSB1-QA2`, CS01 and both EVSEs down. `=COM-KF1` (the LTE gateway) takes CS01 and both EVSEs offline.

**Parity check** (run after any impact change; the page exposes `window.__impact(id)` for it):

```bash
python3 tools/validate_site_topology.py $S $D --impact-all /tmp/impact.json
# serve the repo, copy /tmp/impact.json beside index.html, then in the page console:
#   const py = await (await fetch('/impact.json')).json();
#   Object.entries(py).filter(([id, w]) => JSON.stringify(Object.entries(__impact(id).state).sort()) !== JSON.stringify(Object.entries(w.state).sort())).length   // expect 0
```

## Page conventions (`index.html`)

- It stays one self-contained file: no build, no bundler, libraries pinned from cdnjs or jsdelivr. If fcose fails to load, the page falls back to the built-in `cose` layout.
- Values from loaded JSON are **text, never markup**: use the `esc()` helper or `textContent`.
- It is light-only (pastel on white) and stacks under 900px.
- Palette: **pastel on white**, light only (no dark theme): white ground, soft charcoal ink `#3b3f4a`, pastel fills (coral `--brick`, amber, mint `--teal`, lilac `--violet`, sky `--blue` = IEC 61850, rose = OCPP objects), pale lavender-grey for OCPP device-model nodes. Text on filled nodes is ink, never white. Font: Schibsted Grotesk.
- **Lenses** (select at top) pick an edge-type set; only endpoints of visible edges and their containers are drawn, so each lens is a readable subgraph. `Electrical single-line` uses the **layered** layout (longest-path depth over `feeds`, each top-level container in its own column lane so boxes never overlap). `focus()` widens to "Everything" when a searched node isn't in the current lens.
- **Export SVG:** the header button calls `cy.svg({full: true, scale: 1, bg: '#ffffff'})` from the `cytoscape-svg` 0.4.0 plugin (jsdelivr; registered next to fcose) and downloads `<site id>-<lens>.svg`. It exports the whole graph as currently drawn: current lens, layout, edge filters and any impact highlighting. If the plugin fails to load the button disables itself. **The plugin is GPL-3.0**; the repo has no licence file yet, so decide that before publishing under another licence.
- **Select / deselect buttons:** the chip area has an "All edge types" row (Select all / Deselect all) and an `all` / `none` pair at the start of every layer row, including the hierarchy row. They edit the same `shown` / `shownVia` sets as the chips (click handler on `#chips`, `data-sel`).
- **Node editor:** the inspector's **Edit name and attributes** button (`editNode()`) turns the selected node into a form: `label`, `tags`, `notes`; OCPP nodes also `reportedLabel`; site nodes `asset.*` (manufacturer, model, partNumber, serialNumber, owner) and `ratings.*` (numbers above 0, phases 1/2/3); OCPP Variables `attribute.value` typed by `characteristics.dataType`; OCPP objects their `data` as JSON. It edits the loaded document in place (the same objects the viewer reads), blocks Save on invalid input, and never touches `id`, `parent`, `reportedParents` or hyperedges, so edits can't break references. Empty fields remove the key. **Download JSON** saves the edited document (the button shows a dot while there are unsaved edits); switching sample, loading a file or closing the tab asks first. Edits are in memory only and are not written back to `data/`.
- **OCPP 2.1 hierarchy chips:** a fifth chip row (`VIA` in the script) has one chip per hierarchy variable, each with its own colour and line style (ElectricalParent orange solid, CommunicationParent teal dashed, PhysicalParent violet dotted, LogicalParent grey dotted). Derived edges and their diamonds take that colour (heavier line, larger diamond, variable name as label), so they stand out from asserted edges; a chip hides just that variable's edges. With the edge-type chip for `feeds` / `communicates` / `contains` / `logical` also off, nothing of that type is drawn.
- **Nesting vs. edges:** an `ocppObject` is nested in the nearest ancestor it shares no hyperedge with (`parentOf` / `buildCoEnds`). Otherwise a NetworkConnectionProfile that `configures` its own NetworkConfiguration component would be drawn inside its target and the edge would look sourceless. This only changes the drawing; `parent` in the data is untouched.
- Edge-type registry (`LAYERS`, `STY`, `LENSES`) is at the top of the script; adding a hyperedge type means a schema enum value, a validator rule, and one entry in each.
- Test it with the built-in browser or Playwright: load `index.html`, check there are no console errors and that `#stats` shows the counts, switch `#lens`, then type a node id into `#q` and read `#imp`.

## Spec references

- OCPP 2.1 Ed.1 Part 1 ch. 4, "Device Model hierarchy" (new in 2.1): the four XxxParent variables, plus `Label`.
- OCPP 2.1 Ed.1 Part 2 §2.21: their value format and read-only variable definitions. §K01: ChargingProfile purposes and stack levels.
- OCPP 2.0.1 Ed.4 Part 1: the 3-tier model and ComponentType / VariableType / EVSEType.
- Boundary components (`ElectricalFeed`, `UpstreamProtectionTrigger`, `LocalAvailabilitySensor`, `OverCurrentProtection`, `RCD`, `PowerContactor`, `AcDcConverter`, `DistributionPanel`, `LocalController`) come from the standardized component list.
- IEC 61850-6 (SCL): Substation / VoltageLevel / Bay / ConductingEquipment / Terminal / ConnectivityNode / LNode. IEC 61850-7-4, -7-420 (DER LNs), IEC TR 61850-90-8:2016 (E-mobility: DESE, DEAO, DEDO, DEEV). IEC 63584-210:2025 is OCPP 2.1.
- OCA whitepaper "OCPP and IEC 61850: a winning team" (2023) on combining the two.

## Open items / next steps

- Export CIM (CGMES-style RDF/XML from the `cim` annotation and `feeds` ConnectivityNodes) alongside SCL.
- Export IEC 61850 SCL (`Substation` section from `site` nodes + `feeds` as ConnectivityNodes + `represents` as `LNode`). The mapping was designed to make this mechanical.
- Warn when a `contains` hyperedge only repeats a node's `parent`.
- Add `--export dot` (Graphviz clusters plus diamond hyperedge nodes), `--export cyjs` (Cytoscape Desktop; compound nodes won't import there, use Groups) and `--export hif` (HyperNetX/XGI; containment becomes `contains` hyperedges).
- Model Data Objects/Attributes of key LNs (`Pos`, `Beh`, `Health`) and bind OCPP Variables to them with a `represents` edge (variable-level mapping, not just component-level).
- Add the remaining 2.1 objects (battery swap with `BatteryCartridge`, payment / `WebPaymentsCtrlr`, periodic event streams, dynamic schedules). The Part 3 JSON schemas in the spec bundle are the source for exact field names.
- Derive the catalog automatically in CI (the CSVs are not in this repo; `data/ocpp21_components.json` was generated once, by a throwaway script).
- Design an escaping scheme for reserved characters in OCPP names.
- Add a CI workflow that runs the validator on `data/`, `tools/embed_sample.py --check`, and the impact parity check.
