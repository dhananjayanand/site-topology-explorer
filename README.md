# Site topology explorer

An interactive viewer for a charging-site topology modelled as a containment tree plus typed hyperedges. It shows OCPP 2.0.1/2.1 device-model components (station → EVSE → connector) together with non-OCPP site assets: switchgear, transformers, EMS, fire alarm panel, network gateway.

**Live page:** `https://<your-user>.github.io/site-topology-explorer/` (once GitHub Pages is on, see below)

The page opens on a sample site, *Lot A*. Its data is invented for illustration.

## What it does

- **Containment** draws as nested boxes: OCPP stations hold their EVSEs and components. You can switch to whole-site nesting or none.
- **Hyperedges** draw as diamonds joined to their members, with arrows pointing at targets. The types are `feeds`, `trips`, `gates`, `limits`, `communicates`, `meters`, `contains`, `logical` and `colocated`, and each can be turned on or off.
- **Derived hyperedges** are built from a station's own OCPP 2.1 `ElectricalParent` / `CommunicationParent` / `PhysicalParent` / `LogicalParent` values. They draw as faded diamonds.
- **Impact query:** tap any node to see what goes *down* (de-energized), *inhibited* (gated) or *offline* (lost data path) if it fails or operates.
- **Your own data:** use **Load JSON**, or paste a file that follows `data/site_topology.schema.json`.

## Repository layout

| Path | What it is |
|---|---|
| `index.html` | The page. Self-contained, with the sample embedded. Loads Cytoscape.js and fcose from public CDNs. |
| `data/site_topology.schema.json` | JSON Schema (draft 2020-12) for the topology format |
| `data/site_topology_sample.json` | The sample site shown by the page |
| `tools/validate_site_topology.py` | Cross-reference validator, impact query and incidence-table export |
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
```

## Notation

- **OCPP nodes:** `<stationId>::[EvseId[#ConnectorId]/]Component[#Instance]`, which is the OCPP 2.1 Part 2 §2.20 hierarchy shorthand with a station prefix. Examples: `CS01::ChargingStation`, `CS01::1/EVSE`, `CS01::1#1/Connector`, `CS01::AcDcConverter#1`. Variables append `.Variable[#instance][@AttributeType]`, e.g. `CS01::1/EVSE.Power@MaxSet`.
- **Site nodes:** IEC 81346-style reference designations, e.g. `=PWR-MSB1-QA3`. The letter codes in the sample are illustrative.
- **Containment:** each node's single `parent`.
- **Every other relationship:** an entry in `hyperedges[]` with `type`, `sources`/`targets` (or `members` for `colocated`), plus optional `attributes` and `evidence`.

## Third-party libraries

The page loads these at runtime from public CDNs; nothing is vendored:
[Cytoscape.js](https://js.cytoscape.org/) 3.30.2 (MIT), and [cytoscape-fcose](https://github.com/iVis-at-Bilkent/cytoscape.js-fcose) 2.2.0 with `cose-base` and `layout-base` (MIT).
