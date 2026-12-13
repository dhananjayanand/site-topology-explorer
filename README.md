# Site topology explorer

An interactive viewer and JSON format for a charging-site topology, modelled as a containment tree plus typed hyperedges. It joins four views of the same site:

- the **OCPP 2.0.1/2.1 device model** (station → EVSE → connector → components → variables),
- **OCPP operational objects** (IdToken, GroupIdToken, ChargingProfile, Tariff, Certificate, NetworkConnectionProfile, DERControl, VariableMonitor), with transactions as hyperedges,
- the **IEC 61850** information model (IED → logical device → logical node), bound to equipment the way SCL `LNode` does,
- **site assets**: switchgear, transformers, battery, EMS, fire alarm panel, network gear.

**Redundancy groups** express OR / k-of-n dependencies, and every physical node has a **Weibull failure model**, so the page rolls up **availability per EVSE** and shows what contributes most to its downtime. The sample failure parameters are placeholders, not datasheet or field values.

**Live page:** `https://<your-user>.github.io/site-topology-explorer/` (once GitHub Pages is on, see below)

The page opens on the *Example site*; the **Model** menu also offers the *DC Bus system* (one station, 16 EVSE) and a *Starter template*. All are invented for illustration.

## What it does

- **Lenses** isolate one layer: Electrical single-line (layered top-down flow), Reliability & redundancy, IEC 61850 bindings, OCPP device model, OCPP sessions & smart charging, Security & network, or Everything.
- The **Reliability & redundancy** lens shades each unit by the EVSE-hours a year that would be recovered if it never failed, outlines the units with no spare (failing alone takes an EVSE out), marks redundancy-group members, and lists the groups and the biggest causes of downtime.
- **Containment** draws as nested boxes: OCPP stations hold their EVSEs, components and objects; IEDs hold their logical devices and nodes. You can switch to whole-site nesting or none.
- **Hyperedges** draw as diamonds joined to their members, with arrows pointing at targets. 20 types in six layers (electrical, control & data, OCPP relationships, IEC 61850, reliability, structure); each can be turned on or off.
- **Derived hyperedges** (OCPP 2.1 Part 2 §2.21) are built from a station's own OCPP 2.1 `ElectricalParent` / `CommunicationParent` / `PhysicalParent` / `LogicalParent` values. They draw as faded diamonds.
- **Impact query:** tap any node to see what goes *down* (de-energized or opened), *inhibited* (gated) or *offline* (lost data path) if it fails or operates, which IEC 61850 logical nodes lose function, and which transactions are affected. Shift-click to fail several at once. For example, on the Example site, tapping the protection-trip LN `QA2PTRC1` opens `QA2XCBR1`, then breaker `=PWR-MSB1-QA2`, then de-energizes CS01 and interrupts its session.
- **Your own site:** see below. **Load JSON** opens a file from disk; **Edit name and attributes** changes a node and **Download JSON** saves the file in the same compact form.

## Make your own topology

1. Copy `data/template.json` to `data/my_site.json`.
2. Run it locally and open `http://localhost:8000/?model=my_site.json`:

```bash
python3 -m http.server 8000
```

3. Check it after each change (mistyped ids get a suggestion):

```bash
python3 tools/validate_site_topology.py data/my_site.json
```

4. To put it in the page's menu, add one line to `data/models.json`.

A model file only needs what can't be worked out:

| You write | It stands for |
|---|---|
| `{"id": "CS01::1/EVSE"}` | the OCPP EVSE 1 of station CS01, inside its ChargingStation |
| `{"id": "CS01::AcDcConverter#{1..5}", "reportedLabel": "AC-DC {i}"}` | five modules; `{i}` is the number (also `{01..12}`, `{2,4,6}`, or two ranges in one id) |
| `"sources": ["CS01::AcDcConverter#{1..5}"]` | five list items in a hyperedge or `XxxParent` list |
| `{"id": "IED_MSB1.LD1/QA{1..4}{XCBR,PTRC}1"}` | eight IEC 61850 logical nodes |
| `{"id": "=QA1", "class": "CircuitBreaker", "parent": "+NEW1"}` | a site asset (`class` is what makes it one) |
| `"overrides": {"CS01::AcDcConverter#3": {"asset": {"serialNumber": "A123"}}}` | data for one unit that came from a range |

`site` assets and each `ChargingStation` take an explicit `parent`; everything else follows from the id. `--expand out.json` shows the full document a model stands for.

### Failure models

Every physical node has a Weibull time-to-failure: shape `beta`, scale `eta_h` (hours), optional `gamma_h`, plus `mttr_h`. Put real values where they belong; the most specific one wins:

1. `asset.reliability` on one unit (or in `overrides`),
2. `reliability` on its `assetModels` entry (part number),
3. `reliabilityDefaults.site.<class>`, `.ocpp.<component>` or `.iec61850.IED`.

Add `asset.installDate` to a unit to have the next-12-month figure use its age. `beta` 1 means a constant failure rate (`eta_h` is then the MTBF).

## Edit in VS Code

Open the repository folder (**File → Open Folder**) and edit a model in `data/`. No extension is needed: the `"$schema"` line at the top of each model connects it to the schema.

- **Add a node:** start a new line inside `nodes` (after a comma) and type `node`. Pick from the list, such as *node-site* or *node-evse*, press **Enter**, then **Tab** through the blanks.
- **Add an edge:** do the same inside `hyperedges` and type `edge`.
- **See allowed values:** delete a value such as the one after `"class":` or `"type":`, leave the cursor between the quotes and press **Ctrl+Space**. The same keys inside `{ }` list the fields that fit there, including OCPP enumerations in an object's `data`. Nothing pops up by itself on an empty line.
- **Read what a field means:** hover over it.
- **Spot mistakes:** unknown fields and values are underlined as you type.
- **Check ids and relationships:** the schema can't know which ids exist. Run the validator from the command palette with **Tasks: Run Test Task**, with the model file in front. The first time, run **Tasks: Run Task → Set up the validator (run once)**.

## Repository layout

| Path | What it is |
|---|---|
| `index.html` | The page. One file, no build. Loads models from `data/` and libraries from public CDNs. |
| `data/*.json` | The models: the two samples and `template.json`; `models.json` is the page's menu |
| `data/site_topology.schema.json` | JSON Schema (draft 2020-12) for the format, version 0.3.0 |
| `data/ocpp21_components.json` | The OCPP 2.1 standardized component and variable names (from the spec's Appendices CSV), used by the validator |
| `tools/validate_site_topology.py` | Cross-reference validator, impact and availability queries, incidence-table export |
| `tools/expand_model.py` | Fills in what a compact model leaves out |
| `.vscode/` | VS Code ready-made nodes and edges (`topology.code-snippets`) and tasks that set up and run the validator |
| `.nojekyll` | Tells GitHub Pages to serve files as they are |

The page has to be served over HTTP (GitHub Pages or `http.server`); opening `index.html` from disk shows no models until you use **Load JSON**.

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

## Queries

```bash
python3 -m venv .venv && source .venv/bin/activate && pip install jsonschema
python3 tools/validate_site_topology.py data/site_topology_sample.json --impact =PWR-MSB1-QA2
python3 tools/validate_site_topology.py data/site_topology_sample.json --availability
python3 tools/validate_site_topology.py data/site_topology_sample.json --incidence incidence.csv
```

## Notation

- **OCPP device-model nodes:** `<stationId>::[EvseId[#ConnectorId]/]Component[#Instance]`, which is the OCPP 2.1 Part 2 §2.21 hierarchy shorthand with a station prefix. Examples: `CS01::ChargingStation`, `CS01::1/EVSE`, `CS01::1#1/Connector`, `CS01::AcDcConverter#1`. Variables append `.Variable[#instance][@AttributeType]`, e.g. `CS01::1/EVSE.Power@MaxSet`.
- **OCPP objects:** `<stationId|CSMS>::<Kind>:<key>`, e.g. `CS01::ChargingProfile:100`, `CSMS::IdToken:RFID-04A1B2C3`. The `data` field uses OCPP's own field names.
- **IEC 61850 nodes:** `IED_MSB1`, `IED_MSB1.LD1`, `IED_MSB1.LD1/QA3XCBR1` (LN name = prefix + class + instance).
- **Site nodes:** Non-OCPP assets with a free-form unique tag, e.g. `=PWR-MSB1-QA3`, with an optional `iec61850.sclType` such as `CBR` or `PTR`, and an optional `cim.class` (IEC 61970-301 CIM topology class such as `Breaker`, `PowerTransformer`). The letter codes in the sample are illustrative.
- **Containment:** each node's single `parent`.
- **Every other relationship:** an entry in `hyperedges[]` with `type`, `sources`/`targets` (or `members` for `colocated` and `session`), plus optional `attributes` and `evidence`.
- **Transactions are hyperedges, not nodes.** A `session` edge ties one EVSE to its connector, IdToken, charging profile, tariff and vehicle.
- **A `feeds` edge is one IEC 61850 ConnectivityNode.** The `represents` edge is the SCL `LNode` binding between logical nodes and the equipment (or OCPP EVSE/connector, per IEC TR 61850-90-8) they model.

See `CLAUDE.md` for the full list of hyperedge types, the rules the validator enforces, and the impact semantics.

## Third-party libraries

The page loads these at runtime from public CDNs; nothing is vendored:
[Cytoscape.js](https://js.cytoscape.org/) 3.30.2 (MIT), and [cytoscape-fcose](https://github.com/iVis-at-Bilkent/cytoscape.js-fcose) 2.2.0 with `cose-base` and `layout-base` (MIT).
