# Reliability and availability calculations

How the model turns a Weibull failure model on each physical component into availability figures for each EVSE, and how to read them. The same algorithm is implemented twice, as `Topology.availability()` in [tools/validate_site_topology.py](tools/validate_site_topology.py) and `availability()` in [index.html](index.html). They are kept identical and agree to within 1e-8.

> **Every number in the bundled samples is a placeholder** (`basis: assumed`). The figures show how the calculation behaves, not how any real equipment performs. Replace them with fitted field or vendor data (see [Replacing the placeholders](#replacing-the-placeholders)).

## 1. The pipeline

```
Weibull model per physical node ──► q(node): chance the node is failed at a random moment
                                           │
topology (feeds, trips, gates,             ▼
communicates, redundancy, containment) ──► impact(): which EVSEs are out when a given set of nodes has failed
                                           │
                                           ▼
                 exact sum over failure combinations, failures independent
                                           │
                                           ▼
    EVSE long-run availability, hours out a year, power-only, next 12 months, contributors
```

Three separate things are involved, and they are kept apart on purpose:

1. **A failure model per node** (section 2): how often a unit fails and how long it takes to repair.
2. **The structure** (section 4): which failures take which EVSE out. This is the impact query the page already uses for "what happens if this fails".
3. **The roll-up** (section 5): combining the two, exactly, into one figure per EVSE.

## 2. The failure model on each node

A model is the object `reliability`:

| Field | Meaning |
|---|---|
| `beta` (β) | Weibull shape. β < 1 early-life failures, β = 1 constant rate (exponential), β > 1 wear-out |
| `eta_h` (η) | Weibull scale in hours: the age by which 63.2% of units have failed |
| `gamma_h` (γ) | Optional distribution offset (location): a failure-free period in hours. Default 0 |
| `mttr_h` | Mean time to repair, hours (everything from the failure to being back in service) |
| `basis` | Where the numbers come from: `assumed`, `predicted`, `handbook`, `vendor`, `field` |
| `source`, `asOf` | Free-text provenance and date |
| `designLife_y` | Optional. Shown in the node's panel; not used in any calculation |

**Which model a node uses**, first match wins:

1. `asset.reliability` on the node (this one unit, e.g. fitted from its own history)
2. the `assetModels` entry named by `asset.modelRef` (all units of one part number)
3. `reliabilityDefaults.<domain>.<class or component>` (`site.Transformer`, `ocpp.AcDcConverter`, `iec61850.IED`), **physical nodes only**

**Physical nodes** are the hardware that can fail: site nodes except `Site`, `Location` and `ParkingBay`; OCPP `ChargingStation`, `EVSE`, `Connector` and components other than `…Ctrlr`, `NetworkConfiguration` and `ConnectedEV`; and IEDs. Variables, OCPP objects and IEC 61850 logical devices and nodes have no model. They are software or data, and they fail as consequences of the hardware they depend on.

A physical node with no model **never fails** in the calculation. The panel says "no model: assumed never to fail", and the roll-up warns when such a node could take an EVSE out on its own (`unmodelled_single_points`). A node with `mttr_h` of 0 or less is likewise never failed.

## 3. Per-node quantities

With `t` in hours, `Γ` the gamma function and 8760 hours to a year:

| Quantity | Formula |
|---|---|
| Reliability | `R(t) = exp(−((t − γ) / η)^β)` for t > γ |
| Cumulative hazard | `H(t) = ((t − γ) / η)^β` (0 below γ) |
| Mean life (MTTF) | `γ + η · Γ(1 + 1/β)` |
| B10 life | `γ + η · (−ln 0.9)^(1/β)`: the age by which 10% of units have failed |
| **Long-run unavailability** | `q = MTTR / (MTTF + MTTR)` |
| **Next-12-months unavailability** | `rate = (H(a + 8760) − H(a)) / 8760`, then `q = rate · MTTR / (1 + rate · MTTR)`, where `a` is the unit's age in hours |
| P(failure in next 12 months) | `1 − exp(H(a) − H(a + 8760))`: the chance a unit that has survived to age `a` fails within the year (shown in the node panel when an install date exists) |

The age `a` is the number of days between `asset.installDate` and the as-of date (today in the page, `--as-of` on the command line), times 24. **A unit with no install date has no age**, so its next-12-months value is the long-run value, which uses the mean failure rate `1/MTTF`.

Worked example, the placeholder default for `AcDcConverter` (β 1.3, η 108,300 h, MTTR 72 h):

| | |
|---|---|
| MTTF | 100,023 h (11.4 years) |
| B10 life | 19,180 h (2.2 years) |
| Long-run q | 0.07193% → availability 99.9281%, about 6.3 hours out a year |
| At age 5 years | mean failure rate 9.41e-6 per hour (against 1.00e-5 over a whole life), so q = 0.06772% → availability 99.9323% |
| P(failure in the next 12 months) | 7.91% |

The two unavailability formulas rest on slightly different repair assumptions. The long-run one treats a repaired unit as good as new. The next-12-months one treats a repair as restoring function but not age (a unit that is 5 years old stays 5 years old), and uses the average failure rate over the window as if it were constant. For β = 1 the two agree.

## 4. The structure: how component failures reach an EVSE

The roll-up does not have its own idea of what depends on what. It calls `impact()` (the query behind "select a node") with a set of failed nodes and reads the state of the EVSE. Anything the impact query spreads, the availability calculation counts. The rules, in brief (full detail in [CLAUDE.md](CLAUDE.md)):

| Mechanism | Effect |
|---|---|
| `feeds`, `trips`, containment | Failure spreads **down** to everything fed or contained |
| `gates` | Targets become **inhibited** |
| `communicates` | Targets go **offline**, and offline keeps spreading along further `communicates` edges |
| Station-wide links and sensors | A failed `DataLink`, `Controller`, `NetworkConfiguration` etc. takes its **station offline**; a failed or operated station sensor makes it **inhibited** |
| Several separate inbound edges | **AND**: any one failing is enough |
| `redundancy` group | **k-of-n (OR)**: targets need at least `minWorking` of the `sources`; fewer, and they get the group's `effect` (`down` by default) |
| Roll-ups | An EVSE whose connectors are all down is down; a station whose EVSEs are all down is down |

In a redundancy group a source that goes down or inhibited is lost to the group. A source that is only offline is lost only when the group's effect is `offline`, because a silent power module still delivers power.

Precedence is down > inhibited > offline. The query is **monotone**: one more failure never makes anything look healthier. The roll-up relies on that.

An EVSE is counted **out** when its state is `down`, `inhibited` or `offline`, or when the EVSE node itself has failed.

## 5. From component models to EVSE metrics

Let `qᵢ` be component i's unavailability from section 3, and treat failures as **independent**. For one EVSE, the unavailability is the sum, over every combination of failed and working components that leaves the EVSE out, of the probability of that combination:

```
U = Σ over out-combinations  Π(failed) qᵢ · Π(working) (1 − qᵢ)
```

Done naively that is 2ⁿ combinations. Instead the calculation (called factoring over minimal cut sets) splits the combinations into disjoint groups, each fixing some components as failed and some as working and leaving the rest free, because the outcome is already decided. It finds the deciding components with QuickXplain, which returns a minimal set whose failure takes the EVSE out. It is **exact**, with no sampling, and checked against brute-force enumeration (worst difference 4e-15). It stops with an error rather than guess if a structure needs more than 200,000 terms. The 170-node DC Bus model takes about 0.3 s in the browser.

Shared equipment is handled automatically, because the same component appears in the terms of every EVSE it serves. Multiplying per-EVSE availabilities would get that wrong. Redundancy groups likewise need no special formula: the structure function already reflects "k of n".

### The metrics

| Metric | Definition |
|---|---|
| **Long run** | `1 − U` using the long-run q of every component |
| **Out, h/yr** | `U × 8760` |
| **Power only** | As long run, but a state of `offline` does not count as out. Loss of communication is ignored; loss of power and inhibition still count |
| **Next 12 months** | `1 − U` using each unit's next-12-months q (age-based where an install date exists, long run otherwise) |
| **Contributors** | For each component, `(U − U with that component perfect) × 8760`: the hours a year recovered if that unit never failed |
| **Unmodelled single points** | Physical nodes with no model whose failure alone takes this EVSE out. They are assumed never to fail, so the real figure is likely lower |
| **Basis** | The set of `basis` values behind the numbers (all `assumed` in the samples) |

Contributors **overlap** and do not add up to the total: two components that only matter together each get credit for removing the same downtime.

### A small worked example

An EVSE needs component A, component B, and **2 of 3** components C1 to C3 (a redundancy group with `minWorking: 2`). Illustrative unavailabilities: A 0.001, B 0.002, each C 0.01.

| Step | Value |
|---|---|
| P(at least 2 of 3 C working) = 3·0.99²·0.01 + 0.99³ | 0.999702 |
| EVSE availability = 0.999 × 0.998 × 0.999702 | 99.6705% |
| Out per year | 28.87 h |
| If A never failed | recovers 8.74 h |
| If B never failed | recovers 17.50 h |
| If C1 never failed | recovers 1.73 h |
| Same parts all in series (no redundancy) | 3.26% unavailable (286 h/yr) against 0.33% |

The redundancy turns three 1% parts into a group that is 0.03% unavailable, which is why B, a single 0.2% part, outweighs everything in the group.

### A real output

`python3 tools/validate_site_topology.py data/site_topology_16evse.json --availability --as-of 2026-12-15`, first EVSE (placeholder data):

```
EVSE           long run  out h/yr  power only  next 12 mo  biggest contributors (h/yr)
CS01::1/EVSE   99.6565%     30.09    99.7109%    99.6565%  CS01::1#1/Connector 16.77, CS01::DCDCConverter#1 4.19, CS01::Controller#1 2.62
```

Reading it: the EVSE is out about 30 hours a year. Its own connector is the biggest cause, then its DC-DC module, then the site controller, which is shared by all 16 EVSEs. "Next 12 months" equals "long run" because none of the 101 modelled units has an install date. "Power only" is higher because losing something like the site controller, the data link or the CSMS link makes the station offline, which the headline figure counts but power-only does not.

## 6. Where each figure appears in the page

- **EVSE availability roll-up** (collapsible band): one row per EVSE with long run, out h/yr, power only, next 12 months and its three biggest contributors.
- **EVSE panel** (select an EVSE): the same figures plus the basis, every contributor above 0.01 h a year (smaller ones are counted, not listed), and any unmodelled single points.
- **Node panel** (select any node): Weibull parameters, where the model came from, mean life, B10 life, MTTR, long-run availability, and, with an install date, age and P(failure in the next 12 months). A physical node with no model says so.
- **Reliability & redundancy lens**: each node's shade and the hours under its name are the **sum over all EVSEs** of its contributor downtime, in EVSE-hours a year (overlapping, so not additive across nodes). A solid dark outline means that failing it alone takes an EVSE out; a double green outline means it belongs to a redundancy group; a dashed outline means it has no failure model.
- **Edit name and attributes**: a per-unit model for any physical node. Saving recalculates everything above.

## 7. Assumptions and limits

- **Independent failures.** No common-cause failures (one storm, one firmware bug, one batch of bad parts).
- **Repair is a fixed mean time per failure**, with no queue for crews or spares, no scheduled maintenance, and no logistics delay beyond what you put in MTTR.
- **An EVSE is in or out.** There is no partial power or derating: losing 2 of 5 AC-DC modules is a degraded group, not a loss of 40% of power, until fewer than `minWorking` remain.
- **A redundancy group is all-or-nothing.** It cannot say that a spare serves only one particular target, so in the DC Bus sample the spare DC-DC modules protect nothing.
- **Nodes with no model never fail** and are reported as unmodelled single points when they matter.
- **Offline counts as out** in the headline figure, because the CSMS cannot use the EVSE. Power only is there for when you want it ignored.
- **Inherent availability, not measured uptime.** It is a model result under its assumptions, not regulatory or contractual uptime.
- The long-run and next-12-months formulas use slightly different repair assumptions (section 3).

## Replacing the placeholders

1. **A whole class**: edit `reliabilityDefaults` in the model JSON (VS Code offers the field names and the `basis` values).
2. **One part number**: put a `reliability` object on its `assetModels` entry. Every node whose `asset.modelRef` points to it uses it.
3. **One unit**: use **Edit name and attributes** in the page, or write `asset.reliability` on the node (or in `overrides` for a ranged node).
4. Set `basis` to `field`, `vendor`, `handbook` or `predicted` and fill in `source` and `asOf`, so the roll-up's "Basis" column stops saying `assumed`.
5. Add `asset.installDate` to units whose age is known, so next-12-months uses their age.

The shared models (steps 1 and 2) are edited in the JSON. The page edits only per-unit models.

## Checking changes to the calculation

After changing the expansion, the impact query or the availability code, compare the page with the command line on all three models: `window.__availability('YYYY-MM-DD')` against `--availability OUT.json --as-of YYYY-MM-DD`, with numbers within 1e-8. Re-run the monotonicity check if a propagation rule changed. Details are in [CLAUDE.md](CLAUDE.md).
