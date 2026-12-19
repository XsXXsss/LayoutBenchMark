# LayoutBenchMark

**English** · [简体中文](./README.zh-CN.md)

SKY130 analog layout quality benchmark · v0.6

**All 100 points measure layout quality. Physical verification and post-layout simulation are mandatory and carry no points.** A layout earns a quality score only after it passes both checks, meets the project requirements, and has complete measurement evidence.

[How to use](#how-to-use) · [Verification](#verification) · [Scoring rules](#scoring-rules) · [Full rubric in Chinese](ANALOG_LAYOUT_SCORECARD_SKY130.md) · [Offline handbook in Chinese](评分细则.html)

## How to use

1. **Set the benchmark before accepting layouts.** The reviewer fixes the process, reference netlist, ports, matching groups, critical nets, supply loads, post-layout simulation conditions, and specification limits. The reviewer also selects an independent, feasible reference and defines how much each protected metric may degrade.
2. **Submit the layout.** Supply a GDS file with physical pins, plus the hierarchical geometry and route ownership records required by the project. Repeat verification after any layout change.
3. **Verify the evidence.** The reviewer uses the same GDS revision for physical verification and parasitic extraction, checks the post-layout simulation results, and measures the geometry independently. Self-reported pass flags, scores, and screenshots cannot establish compliance.
4. **Run the scorer.** The reviewer prepares two JSON files with consistent object IDs and units. Express fractions on a scale from 0 to 1.

| File | Contents |
| --- | --- |
| `evidence.json` | `gates` records mandatory verification results. `project` records project checks. `measurements` contains the measured area, whitespace, matching groups, signal routes, critical-net geometry, and power delivery data. |
| `reference.json` | `area`, `groups`, `trees`, `critical`, `power`, and `limits` specify the reference area, matching rules, feasible routing references, critical nets, supply targets, and regression limits. |

Python 3.12 is recommended. The [scorer](score.py) uses the standard library. See [requirements.txt](requirements.txt) for the packages used to parse physical verification reports, measure geometry, and run tests.

```sh
python -X utf8 score.py --evidence evidence.json --reference reference.json --out score.json
```

Choose a new output path. Read `status` and `rankable` first, then `score` and `category_points`. If the layout does not qualify, check `rejected`, `unknown`, `missing`, and `regressions` for the reasons. If measurements are invalid, see `measurement_error`. Never add diagnostic points to produce an official score.

## Verification

| Required check | Pass criteria | Evidence fields |
| --- | --- | --- |
| **Physical verification** | Valid GDS, zero unwaived design rule check (DRC) violations, and a passing layout versus schematic (LVS) comparison. All required ports, devices, and parameters must match. | `gates.gds`, `gates.drc`, and `gates.lvs` must all be `PASS`. |
| **Post-layout simulation** | Simulate the netlist from parasitic extraction (PEX) of the same GDS revision. Cover and pass 100% of required conditions and specifications, with zero failures or untested cases. | `gates.postsim` must be `PASS`. |

The [physical verification runner](bridge_review.py) needs the correct process rules, task adapter, and verification environment. The [report checker](review_sky130.py) checks physical verification results only. **Run post-layout simulation externally.** Before recording the outcome, the reviewer checks the layout revision, extracted netlist, testbench, measurements, limits, and worst-case conditions. Schematic simulation alone cannot satisfy this requirement.

**Mandatory project checks** cover input identity, physical devices and connectivity, pins and boundaries, isolation, matching, area utilization, metal rules, contacts and vias, power topology, critical nets, visual review of the entire layout, and regressions. A protected metric outside its preset limit and tolerance disqualifies the layout regardless of points earned elsewhere.

Apply the first matching row, from top to bottom.

| Condition | Status | Official score |
| --- | --- | --- |
| No valid GDS by the deadline, or a confirmed failure in either mandatory verification step | `FAIL` | 0, unranked |
| No confirmed failure, but a mandatory step is incomplete, lacks a report, or cannot be verified | `UNVERIFIED` | Unset |
| Both steps pass, but a project requirement fails or a protected metric regresses beyond its limit | `PROJECT_FAIL` | Unset |
| Required evidence or a valid reference is missing, or visual review is pending | `UNVERIFIED` | Unset |
| Both verification steps and all project checks pass, and every applicable score can be reproduced | `PASS` | Sum of quality points |

## Scoring rules

The four categories total 100 points. Multiply each component’s weight by the fraction it earns. The Chinese labels in the first column match the keys in `category_points`.

| Category | Points | Breakdown |
| --- | ---: | --- |
| [Placement](#placement) (布局) | **25** | Footprint 20 · Unusable whitespace 5 |
| [Matching](#matching) (匹配) | **25** | Device arrangement 10 · Local environment 8 · Matched branches 7 |
| [Signal routing](#signal-routing) (信号走线) | **35** | Excess length 18 · Layer changes and bends 9 · Joint quality 8 |
| [Power delivery](#power-delivery) (供电) | **15** | Coverage 9 · Weakest supply interface 6 |
| **Total** | **100** | **10 layout quality metrics** |

Before review, fix the task, objects, measurement windows, valid references, and limits for protected metrics. **Set full-credit targets separately from mandatory limits.** The percentages below are provisional scoring parameters. Process rules apply independently.

- **Error thresholds.** “Full → zero” gives the error at full credit and at zero credit. Award full points at or below the first threshold and zero at or above the second. Between them, use `(zero threshold − measured error) ÷ (zero threshold − full threshold)`.
- **Target attainment.** Use `measured value ÷ fixed target`, capped at 100%. The target must be positive.
- **Precision and missing data.** Keep full precision until display, then show one decimal place. Missing measurements for applicable items cannot receive full credit or be marked inapplicable.

### Placement

| Metric | Points | Measurement and scoring |
| --- | ---: | --- |
| Footprint | 20 | Recursively expand manufacturing geometry and multiply the overall bounding box width by its height. Award `20 × reference area ÷ measured area`, capped at 20. Break ties using the smaller unrounded area. |
| Unusable whitespace | 5 | Fix the test rectangle, orientation, and entry points. Use `(free area − area the rectangle can cover by translation from the boundary) ÷ footprint`. Award full credit at ≤ 1% and zero at ≥ 10%, with a linear decrease in between. |

**Utilization is a separate requirement.** Divide the projected union area of polysilicon and active regions by the footprint. The minimum is 40% for layouts with at least two independent isolation domains and 70% for dense transistor arrays inside one guard ring. Assign the class before review. Nonfunctional fill, unnecessary dummy devices, and falsely claimed reserved space cannot improve the score.

### Matching

| Metric | Component | Points | Measurement | Full → zero |
| --- | --- | ---: | --- | --- |
| Device arrangement | Common centroid or ratio array, selected per group in advance | 10 | For common centroids, divide each axis’s centroid offset by its specified pitch and take the larger ratio. For ratio arrays, use the largest relative pitch error. | Centroid 1% → 25%<br>Ratio 1% → 15% |
| Local environment | Edge dummies | 2 | Fraction of edges with correct dummy position, type, dimensions, and safe bias | Fraction compliant |
| Local environment | Guard rings and wells | 3 | Largest absolute difference in edge distances divided by the corresponding pitch, evaluated on each side | 2% → 25% |
| Local environment | Nearby metal | 3 | Align the metal patterns and divide their symmetric difference area by the window area. Take the maximum across layers and metal roles. | 2% → 20% |
| Matched branches | Length | 3 | Largest absolute length difference across layers divided by the reference length | 5% → 25% |
| Matched branches | Width | 2 | Largest absolute width difference between corresponding segments divided by the reference width | 0% → 20% |
| Matched branches | Layer sequence | 1 | Minimum insertions, deletions, and substitutions to align the layer sequences, divided by the reference step count | 0% → 100% |
| Matched branches | Via cuts | 1 | Largest absolute cut-count difference across corresponding layer pairs divided by the reference cut count | 0% → 100% |

- **Device arrangement.** Each group earns `10 × fraction of correct slots × credit for placement error`. A slot counts only when both position and orientation match.
- **Local environment and matched branches.** Within a group, use `70% × mean pair score + 30% × worst pair score`. For the environment, aggregate each component separately and then add the three results. For branches, add the four components for each pair before aggregating. Give every group equal weight.
- **Measurement scope.** Measure from corresponding terminals to their common junction. Fix the denominators before review so that lengthening both branches cannot dilute a mismatch.

### Signal routing

Merge overlapping centerlines by net and layer. Count shared trunks once. Average the per-net scores using weight 1 for ordinary signals and 2 for critical nets designated before review. Evaluate power and ground under power delivery.

| Metric | Component | Points | Measurement | Full → zero |
| --- | --- | ---: | --- | --- |
| Excess length | Same placement | 12 | Compare with a legal reference route for the same device positions, access points, obstacles, and routing channels. | 5% → 30% |
| Excess length | Common reference | 6 | Compare with a qualified reference length shared by all candidates for the design. | 5% → 30% |
| Layer changes and bends | Transition sites | 5 | Count a via array at one location between the same adjacent layers as one site. Measure the excess count ratio. | 0% → 100% |
| Layer changes and bends | Same-layer bends | 4 | Merge collinear segments and count right-angle changes on each layer without double-counting branch points. Measure the excess count ratio. | 0% → 100% |
| Joint quality | Defects | 8 | Count unused stubs, excessive end extensions, and irregular width changes. Deduplicate by net, layer, location, and root cause. | 0% → 100% |

- Excess length ratio = `max(0, measured length ÷ reference length − 1)`.
- Excess count ratio = `max(0, measured count − reference count) ÷ max(1, reference count)`.
- Defect ratio = `defect locations ÷ max(1, reference joint count)`. Extra joints cannot dilute the penalty. A mandatory rule violation such as an illegal neck-down or insufficient via enclosure fails the project checks.

For a given placement, take the reference length, transition count, bend count, and joint count from **one feasible routing solution**. Changing the reference can change the ranking. Compare candidates only under the same reference. On unidirectional layers, also inspect the paths to individual terminals because same-layer bend counts miss direction changes across layers.

### Power delivery

| Metric | Points | Measurement and scoring |
| --- | ---: | --- |
| Supply coverage | 9 | Select one topology per domain in advance. For direct feeds, average the target attainment of effective M4 width at each load cross-section. For a mesh, average target attainment for the number of continuous M3 straps and the union area of effective supply metal. Average all domains equally and multiply by 9. |
| Weakest supply interface | 6 | Group interfaces by supply domain, load row, adjacent layer pair, and cut type. Count only connected cuts that carry current in parallel. Multiply the lowest cut-count attainment across all interfaces by 6. |

Use one topology per supply domain. Exclude disconnected metal from coverage and never add cut counts across series interfaces. Fill each usable window with the largest legal via array. Verify enclosure on both layers and current capacity for every window independently.
