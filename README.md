# Site topology explorer

An interactive viewer and JSON format for a charging-site topology, modelled as a containment tree plus typed hyperedges. It joins four views of the same site:

- the **OCPP 2.0.1/2.1 device model** (station → EVSE → connector → components → variables),
- **OCPP operational objects** (IdToken, GroupIdToken, ChargingProfile, Tariff, Certificate, NetworkConnectionProfile, DERControl, VariableMonitor), with transactions and reservations as hyperedges,
- the **IEC 61850** information model (IED → logical device → logical node), bound to equipment the way SCL `LNode` does,
- **site assets**: switchgear, transformers, battery, EMS, fire alarm panel, network gear.

Assets carry part numbers, serial numbers and reliability data (a shared `assetModels` catalog), and **redundancy groups** express OR / k-of-n dependencies, so the impact query can tell a degraded bank from a failed one.

**Live page:** `https://<your-user>.github.io/site-topology-explorer/` (once GitHub Pages is on, see below)

The page opens on the *Example site*; the **Sample** menu also offers the *DC Bus system*, one station with 16 EVSE. Both are invented for illustration.

## What it does

- **Lenses** isolate one layer: Electrical single-line (layered top-down flow), IEC 61850 bindings, OCPP device model, OCPP sessions & smart charging, Security & network, or Everything.
- **Containment** draws as nested boxes: OCPP stations hold their EVSEs, components and objects; IEDs hold their logical devices and nodes. You can switch to whole-site nesting or none.
- **Hyperedges** draw as diamonds joined to their members, with arrows pointing at targets. 22 types in five layers (electrical, control & data, OCPP relationships, IEC 61850, structure); each can be turned on or off.
- **Derived hyperedges** (OCPP 2.1 Part 2 §2.21) are built from a station's own OCPP 2.1 `ElectricalParent` / `CommunicationParent` / `PhysicalParent` / `LogicalParent` values. They draw as faded diamonds.
- **Impact query:** tap any node to see what goes *down* (de-energized or opened), *inhibited* (gated) or *offline* (lost data path) if it fails or operates, which IEC 61850 logical nodes lose function, and which transactions and reservations are affected. For example, tapping the protection-trip LN `QA3PTRC1` opens `QA3XCBR1`, then breaker `=PWR-MSB1-QA3`, then de-energizes CS01 and interrupts its session.
- **Your own data:** use **Load JSON**, or paste a file that follows `data/site_topology.schema.json`.

## Repository layout

| Path | What it is |
|---|---|
| `index.html` | The page. Self-contained, with the sample embedded. Loads Cytoscape.js and fcose from public CDNs. |
| `data/site_topology.schema.json` | JSON Schema (draft 2020-12) for the topology format, version 0.2.0 |
| `data/site_topology_sample.json` | The sample site shown by the page |
| `data/site_topology_16evse.json` | Second sample: transformer, switchboard, two power cabinets and a site controller feeding one 16-EVSE station |
| `data/ocpp21_components.json` | The OCPP 2.1 standardized component and variable names (from the spec's Appendices CSV), used by the validator |
| `tools/validate_site_topology.py` | Cross-reference validator, impact query and incidence-table export |
| `tools/embed_sample.py` | Copies the samples into `index.html` |
| `.nojekyll` | Tells GitHub Pages to serve files as they are |

## Publish with GitHub Pages

1. Create a new repository, e.g. `site-topology-explorer`. Set it to **Public** for free Pages; private repos need a paid plan.
2. Upload the contents of this folder (not the folder itself): **Add file → Upload files**, drag everything in, **Commit**.
3. Go to **Settings → Pages → Build and deployment → Source: Deploy from a branch**, then pick **main** and **/ (root)**, and **Save**.
4. After a minute or so the page is live at `https://<your-user>.github.io/<repo>/`.

Or from a terminal:

```bash
cd site-topology-explorer
git init -b main && git add . && git commit -m "Site topology explorer"
gh repo create site-topology-explorer --public --source . --push
gh api -X POST repos/{owner}/site-topology-explorer/pages -f "source[branch]=main" -f "source[path]=/"
```

## Validate a topology file

```bash
pip install jsonschema
python3 tools/validate_site_topology.py data/site_topology.schema.json data/site_topology_sample.json
python3 tools/validate_site_topology.py data/site_topology.schema.json data/site_topology_sample.json --impact =PWR-MSB1-QA4
python3 tools/validate_site_topology.py data/site_topology.schema.json data/site_topology_sample.json --incidence incidence.csv
python3 tools/embed_sample.py   # after editing the sample
```

## Notation

- **OCPP device-model nodes:** `<stationId>::[EvseId[#ConnectorId]/]Component[#Instance]`, which is the OCPP 2.1 Part 2 §2.21 hierarchy shorthand with a station prefix. Examples: `CS01::ChargingStation`, `CS01::1/EVSE`, `CS01::1#1/Connector`, `CS01::AcDcConverter#1`. Variables append `.Variable[#instance][@AttributeType]`, e.g. `CS01::1/EVSE.Power@MaxSet`.
- **OCPP objects:** `<stationId|CSMS>::<Kind>:<key>`, e.g. `CS01::ChargingProfile:100`, `CSMS::IdToken:RFID-04A1B2C3`. The `data` field uses OCPP's own field names.
- **IEC 61850 nodes:** `IED_MSB1`, `IED_MSB1.LD1`, `IED_MSB1.LD1/QA3XCBR1` (LN name = prefix + class + instance).
- **Site nodes:** Non-OCPP assets with a free-form unique tag, e.g. `=PWR-MSB1-QA3`, with an optional `iec61850.sclType` such as `CBR` or `PTR`, and an optional `cim.class` (IEC 61970-301 CIM topology class such as `Breaker`, `PowerTransformer`). The letter codes in the sample are illustrative.
- **Containment:** each node's single `parent`.
- **Every other relationship:** an entry in `hyperedges[]` with `type`, `sources`/`targets` (or `members` for `colocated` and `session`), plus optional `attributes` and `evidence`.
- **Transactions and reservations are hyperedges, not nodes.** A `session` edge ties one EVSE to its connector, IdToken, charging profile, tariff and vehicle.
- **A `feeds` edge is one IEC 61850 ConnectivityNode.** The `represents` edge is the SCL `LNode` binding between logical nodes and the equipment (or OCPP EVSE/connector, per IEC TR 61850-90-8) they model.

See `CLAUDE.md` for the full list of hyperedge types, the rules the validator enforces, and the impact semantics.

## Third-party libraries

The page loads these at runtime from public CDNs; nothing is vendored:
[Cytoscape.js](https://js.cytoscape.org/) 3.30.2 (MIT), and [cytoscape-fcose](https://github.com/iVis-at-Bilkent/cytoscape.js-fcose) 2.2.0 with `cose-base` and `layout-base` (MIT).
