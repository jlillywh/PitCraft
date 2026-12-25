# Assumptions

Values live in `pitcraft.toml`; change them there. This file gives each value and a one-line reason.
Keep the two in step.

## Terrain
| Key | Value | Reason |
|---|---|---|
| terrain.width_m × length_m | 500 × 400 m | Big enough for a starter pit, road and dump; 200k cells stays fast in the browser. |
| terrain.cell_size_m | 1 m | Matches the brief; fine enough to see benches and dump lifts. |
| terrain.ground_elevation_m | 100 m | Arbitrary datum (RL) when `terrain.dem_path = ""` (flat mode). |
| terrain.dem_path | `""` | Empty = flat ground; `"sample"` loads bundled `data/sample_valley.asc` (~40 m relief); or path to `.asc`, `.npy`, `.npz`, or `.tif`/`.tiff` (via optional `rasterio`). |

## Material
| Key | Value | Reason |
|---|---|---|
| material.bank_density_t_m3 | 2.7 t/m³ | Typical for fresh hard rock (granite/greenstone hosts). |
| material.swell_factor | 1.30 | Common loose/bank ratio for blasted hard rock (1.3–1.5). Applied at the bucket and the dump. |
| material.topsoil_depth_m | 0.5 m | Organic topsoil horizon stripped free-dig before overburden removal and rock blasting, salvaged for reclamation. |
| material.topsoil_density_t_m3 | 1.6 t/m³ | Typical in-situ organic loam/topsoil bulk density (lighter than hard rock). |
| material.topsoil_swell_factor | 1.25 | Loose / bank swell factor for stockpiled topsoil on a reclamation pad. |

## Topsoil stripping crew (progressive earthworks)
| Key | Value | Reason |
|---|---|---|
| topsoil_crew.dozer_count | 2 | Crawler bulldozers stripping and windrowing the 0.5 m organic horizon toward the loader along the active strip front. |
| topsoil_crew.truck_count | 2 | Topsoil haul trucks cycling between the pit strip front and the road-connected Topsoil Pile. |
| topsoil_crew.truck_payload_t | 40 t | Articulated haul truck class suited to soft organic soil haulage. |
| topsoil_crew.loader_bucket_t | 10 t | Front-end wheel loader bucket payload (~4 passes per 40 t topsoil truck). |
| topsoil_crew.loader_pass_time_s | 18 s | Fast scoop-and-load wheel-loader cycle in loose windrowed soil. |
| topsoil_crew.dump_time_s | 35 s | Manoeuvre and tip time at the Topsoil Pile. |
| topsoil_crew.speed_loaded_kmh / empty | 18 / 28 km/h | Soft-ground haul speeds for topsoil trucks. |

## Excavator (one ~200 t class hydraulic excavator)
| Key | Value | Reason |
|---|---|---|
| excavator.bucket_m3 | 12 m³ | Typical bucket for loading 90 t trucks in 4 passes. |
| excavator.fill_factor | 0.90 | Usual for well-blasted rock. |
| excavator.pass_time_s | 30 s | Dig–swing–dump–return cycle for this size class. |
| *derived* bucket payload | 22.4 t | 12 × 0.9 ÷ 1.30 × 2.7. |

## Trucks (~90 t rigid haul trucks)
| Key | Value | Reason |
|---|---|---|
| trucks.count | 3 | Enough to show queueing at the excavator on the starter route. |
| trucks.payload_t | 90 t | Common rigid-frame truck class. |
| *rule* loading stop | within ½ bucket of payload | Loads whole buckets: 4 passes = 89.7 t. Keeps within the usual ±10 % payload policy. |
| trucks.spot_time_s | 45 s | Turn and reverse under the excavator. |
| trucks.dump_time_s | 60 s | Manoeuvre, raise and lower the bed. |
| trucks.speed_loaded_kmh | 20 km/h | Average loaded speed on a flat haul road with bends. |
| trucks.speed_empty_kmh | 35 km/h | Average empty return speed. |
| trucks.queue_spacing_m | 18 m | Visual gap between waiting trucks (display only). |

## Pit (Phase 1 demo defaults)
| Key | Value | Reason |
|---|---|---|
| pit.x_m, y_m, width_m, length_m | (80, 160), 80 × 60 m | A starter pit west of the loading point. |
| pit.depth_m | 15 m | Three benches; about 72,000 bank m³ (194,000 t). |
| pit.bench_height_m | 5 m | Common bench height for selective gold mining. |
| pit.batter_angle_deg | 90° | Vertical walls so the Phase 1 demo keeps its exact 72,000 m³ volume. |
| pit.berm_width_m | 0 m | No catch berms in the Phase 1 demo. |
| pit.ramp | `false` | Phase 1 demo loads at the rim with no in-pit ramp leg. |
| *rule* build limits | 10–400 m sides, 5–100 m deep | Guardrails on proposed pits in Phase 2. |
| *rule* dig order | bench by bench, outward from the loading point | Simple face advance away from the trucks. |

## Pit design (Phase 3 defaults for proposed pits)
| Key | Value | Reason |
|---|---|---|
| pit_design.bench_height_m | 5 m | Default vertical bench step for pits built with `propose_pit`. |
| pit_design.batter_angle_deg | 70° | Typical hard-rock bench face angle from horizontal. |
| pit_design.berm_width_m | 4 m | Catch berm width between benches for rockfall containment. |
| pit_design.ramp | `true` | Proposed pits use an in-pit haul ramp between the rim and the excavator. |
| pit_design.min_safe_fos | 1.30 | Industry-standard open-pit inter-ramp wall design Factor of Safety target (`Culmann / Mohr-Coulomb`). |
| pit_design.critical_fos | 1.10 | Factor of Safety below which pit walls are flagged `UNSTABLE` (collapse risk). |
| *derived* bench setback | 5.82 m | `bench_height / tan(batter) + berm` = 5 / tan(70°) + 4; horizontal inset per bench. |

## Ramp (in-pit haul)
| Key | Value | Reason |
|---|---|---|
| ramp.grade | 0.10 (10%) | Standard maximum open-pit haul ramp gradient for rigid haul trucks. |
| ramp.width_m | 12.0 m | Wide perimeter wall-hugging in-pit haul road providing safe clearance and a pit-side safety windrow berm for 90 t haul trucks. |
| ramp.speed_loaded_kmh | 10 km/h | Uphill loaded speed climbing a 10% in-pit ramp. |
| ramp.speed_empty_kmh | 20 km/h | Downhill empty speed (retarder-limited) descending a 10% in-pit ramp. |
| *rule* ramp leg length | `max(horizontal distance, depth / grade)` | Connects rim loading point to the excavator without exceeding the maximum ramp grade. |

## Blasting
| Key | Value | Reason |
|---|---|---|
| blasting.powder_factor_kg_t | 0.25 kg/t | Typical ANFO/emulsion powder factor for hard-rock open-pit gold mining (0.2–0.3 kg/t). |
| blasting.default_blast_bank_m3 | 20,000 bank m³ | About one typical production shot (~54,000 t) per blast command or auto-blast. |
| blasting.auto_blast | `true` | Keeps casual runs and the Phase 1 demo moving without manual blasting; toggle off to manage blasts manually. |

## Geology
| Key | Value | Reason |
|---|---|---|
| geology.deposit | `"gold"` | Default mineral preset (`"gold"`, `"gold_copper"`, `"copper"`, or `"iron"`). |
| geology.seed | 42 | Deterministic random seed so the default hidden ore body is reproducible across runs and tests. |
| geology.block_size_xy_m | 5 m | Selective mining unit (SMU) horizontal block size; 100 × 80 blocks keeps the 3D grid fast in NumPy. |
| geology.block_size_z_m | 5 m | Vertical block height matching the 5 m bench height. |
| geology.max_depth_m | 100 m | Maximum modelled depth below original ground (matches the 100 m pit depth limit). |
| geology.cutoff_grade_gt | 0.8 | Primary cutoff grade (Au g/t, AuEq g/t, Cu %, or Fe % depending on deposit preset). |
| geology.background_grade_gt | 0.05 g/t Au | Trace background gold in barren host rock outside mineralized zones. |
| geology.overburden_depth_m | 4 m | Average weathered overburden/alluvium thickness (NAF). |
| geology.oxide_depth_m | 18 m | Average base of oxidized rock zone (NAF, amenable to heap leaching / CIL). |
| geology.transition_depth_m | 26 m | Average base of transition zone; deeper fresh sulfide rock is PAF in Au/Cu deposits. |
| *constant* troy ounce | 31.1034768 g/oz | Exact international troy ounce conversion for reporting contained gold in oz. |

## Drilling
| Key | Value | Reason |
|---|---|---|
| drilling.default_depth_m | 50 m | Deep enough to test shallow-to-moderate open-pit ore zones on a starter exploration hole. |
| drilling.interval_m | 5 m | Downhole assay composite interval matching the 5 m vertical block/bench height. |
| drilling.max_depth_m | 100 m | Matches `geology.max_depth_m`. |
| drilling.default_grid_spacing_m | 40 m | Typical starter exploration grid spacing over a target area. |
| drilling.max_grid_holes | 25 | Caps a single `drill_grid` call so the map stays readable and fast. |
| drilling.min_holes_for_3d | 4 | Minimum exploration drillholes required to interpolate a 3D subsurface orebody model (enough points to span a 3D volume; teaches why exploration drilling precedes resource modelling). |

## Processing plant
| Key | Value | Reason |
|---|---|---|
| plant.default_width_m × default_length_m | 60 × 40 m | Compact mill/CIL complex footprint that fits easily alongside stockpiles. |
| plant.throughput_tpd | 4,000 t/day | Typical mid-tier open-pit CIL gold plant (~1.46 Mt/year). |
| plant.recovery | 0.92 (92%) | Standard CIL/CIP metallurgical gold recovery for free-milling hard-rock ore. |
| plant.step_s | 300 s | Continuous SimPy integration cadence (plus exact flush at the end of every `run_for`). |
| plant.require_connections | `true` | Requires an Ore Conveyor (or haul road link) from an Ore Stockpile to the Plant, and a Slurry Pipeline from the Plant to a TSF for slurry-generating routes (`cil`, `flotation`, `beneficiation`). |

## Economics (USD)
| Key | Value | Reason |
|---|---|---|
| economics.investor_budget_usd | $25,000,000 | Starting junior open-pit mine investor equity seed funding (tunable live via `budget` / `invest`). |
| economics.plant_capex_usd_per_tpd | $1,500 /tpd | Baseline CIL mill capital cost per t/day capacity (`$6.0M` at 4,000 t/d), scaled by route (`0.45×` Heap Leach, `0.90×` Flotation, `0.40×` Iron Beneficiation). |
| economics.tsf_capex_usd_m2 | $45 /m² | Tailings Storage Facility embankment & basin prep CAPEX (`$360k` for 100 × 80 m basin). |
| economics.paf_dump_capex_usd_m2 | $25 /m² | Engineered PAF waste dump compacted clay/HDPE basal liner & encapsulation CAPEX (`$160k` for 80 × 80 m pad). |
| economics.conveyor_capex_usd_m | $450 /m | Overland troughed belt conveyor & apron feeder from Ore Stockpile to Plant crusher/mill. |
| economics.pipeline_capex_usd_m | $320 /m | Twin HDPE tailings slurry discharge & reclaim water return pipeline corridor between Plant and TSF. |
| economics.water_pond_capex_usd_m2 | $35 /m² | HDPE-lined water management pond (Contact Water Pond, Sediment Pond, or Evaporation Pond). |
| economics.channel_capex_usd_m | $150 /m | Riprap/lined diversion ditch or gravity contact-water drainage channel. |
| economics.water_pipe_capex_usd_m | $220 /m | Pressurized HDPE water transfer pipeline connecting pits, ponds, TSF, and plant. |
| economics.pump_station_capex_usd | $180,000 | Skid-mounted centrifugal pump station & manifold for dewatering / uphill transfer. |
| economics.excavator_capex_usd | $2,500,000 | Purchase CAPEX for each additional ~200 t class hydraulic excavator (adds parallel loading capacity). |
| economics.truck_capex_usd | $1,200,000 | Purchase CAPEX for each additional ~90 t rigid haul truck. |
| economics.bucket_upgrade_capex_usd | $600,000 | High-capacity rock bucket & hydraulics upgrade (+25% bucket payload, −10% cycle pass time). |
| economics.road_capex_usd_m | $250 /m | Engineered mine haul road construction CAPEX (`$50k` per 200 m). |
| economics.gold_price_usd_oz | $2,600 /oz | Broad recent realized gold price assumption. |
| economics.copper_price_usd_t | $9,000 /t | Realized copper price for copper and gold-copper porphyry presets. |
| economics.iron_price_usd_t | $110 /t | Realized iron ore product price for the iron preset. |
| economics.lime_cost_usd_kg | $0.25 /kg | Hydrated lime `Ca(OH)2` reagent cost for ARD acidity neutralization. |
| economics.mining_cost_usd_t | $3.20 /t | Open-pit excavation & pit operations unit cost per total tonne mined. |
| economics.haul_cost_usd_tkm | $0.35 /t-km | Rigid haul truck fuel, tyres, and maintenance per tonne-km (including ramp legs). |
| economics.explosives_cost_usd_kg | $1.50 /kg | Bulk ANFO/emulsion and accessories cost per kg of explosive. |
| economics.processing_cost_usd_t | $18.00 /t | Crushing, grinding, cyanide leach, power, and reagents per tonne ore milled. |
| economics.ga_cost_usd_day | $15,000 /day | Site general & administrative overhead (~$5.5 M/yr) once active. |
| economics.drilling_cost_usd_m | $120 /m | Typical exploration RC/diamond drilling + assaying cost per metre drilled. |

## Tailings
| Key | Value | Reason |
|---|---|---|
| tailings.default_width_m × default_length_m | 120 × 100 m | Starter tailings basin footprint (~156,000 m³ storage below 2 m freeboard at 15 m dam height). |
| tailings.dam_height_m | 15 m | Perimeter embankment crest height above original ground. |
| tailings.min_freeboard_m | 2.0 m | Operating freeboard below dam crest before controlled river discharge activates. |
| tailings.slurry_solids_pct | 45 % w/w | Conventional thickened gold tailings slurry (1.222 m³ water per tonne solids). |
| tailings.dry_density_t_m3 | 1.40 t/m³ | Settled tailings beach dry bulk density (porosity `1 - 1.40/2.70 = 0.481`, entrained pore water `0.344 m³/t`). |
| tailings.reclaim_pump_m3_day | 6,000 m³/day | Max decant reclaim pumping capacity back to the processing plant. |

## Water balance
| Key | Value | Reason |
|---|---|---|
| water.rainfall_mm_day | 2.5 mm/day | Constant average daily precipitation (~912 mm/yr) onto pits and TSF. |
| water.evaporation_mm_day | 4.5 mm/day | Constant average daily open-water evaporation (~1,642 mm/yr). |
| water.tsf_beach_evap_factor | 0.25 | Moist tailings beach evaporation factor relative to pan rate (`1.0×` over open supernatant pool, `0.25×` over exposed moist beach). |
| water.tsf_full_pool_depth_m | 1.6 m | Reference mean supernatant pond depth at which the wet decant pool spans 100% of the TSF basin footprint (`A_wet = A * sqrt(V / V_full)`). |
| water.tsf_seepage_m3_day | 30 m³/day | Basal liner seepage loss when the TSF pond holds water. |
| water.pit_inflow_m3_day_per_m | 25 m³/day/m | Groundwater seepage into excavated pits per metre of depth below original ground. |
| water.dewatering_capacity_m3_day | 2,000 m³/day | Pit sump dewatering pump capacity (pumps to TSF if built, else treated river discharge). |
| water.dewatering_on | `true` | Dewater pits automatically by default; toggle off to watch pit water accumulate. |
| water.zero_discharge | `true` | Enforce zero off-site river discharge by default; excess runoff and pond overflow route into engineered ponds or back into the mine pit as default containment sump. |
| water.runoff_coeff_pad | 0.45 | Surface runoff coefficient for disturbed pads (waste/PAF dumps, ore stockpiles, plant pads). |
| water.runoff_coeff_topsoil | 0.30 | Surface runoff coefficient for vegetated/organic topsoil stockpiles. |
| water.evap_pond_factor | 1.35 | Evaporation multiplier on shallow lined Evaporation Ponds relative to pan rate. |
| water.diversion_reduction | 0.50 (50%) | Clean-water Diversion Channel reduction in upgradient surface runoff reaching mine pads. |
| water.default_pump_m3_day | 3,000 m³/day | Default centrifugal Pump Station and pressurized HDPE Water Pipe transfer capacity. |
| water.default_channel_m3_day | 15,000 m³/day | Default gravity open-channel (Diversion / Drainage Channel) conveyance capacity. |
| water.ard_rate_kg_t_day | 0.004 kg/t/day | Baseline Acid Rock Drainage load (`kg CaCO3 eq` per tonne exposed unsegregated PAF waste per day at 2.5 mm/day rain). |
| water.paf_cover_efficiency | 0.90 (90%) | ARD load reduction achieved by encapsulating PAF waste in an engineered lined/capped PAF dump. |
| water.lime_stoich_ratio | 0.74 kg/kg | Stoichiometric hydrated lime `Ca(OH)2` per kg `CaCO3`-equivalent acidity neutralized (`74.09 / 100.09`). |
| water.dust_suppression_m3_per_km_day | 180 m³/km/day | WT1 haul-road dust-suppression water cart spray consumption (~180 m³/day per km of active haul road; drawn from contact/sediment/evap ponds, then pit sump, then TSF, then fresh make-up; suspended when rainfall >= 10 mm/day). |
| water.ard_treatment_on | `true` | Automatically neutralize generated ARD acidity with lime (toggle off to observe untreated discharge load). |
| water.step_s | 300 s | Continuous water balance integration step (flushed exactly at the end of every `run_for`). |
| water.climate_profile | `"steady"` | Seasonal climate regime (`steady`, `temperate_seasonal`, `monsoon_tropical`, `arid_desert`, or `custom` 12-month curve); defaults to `steady` so baseline scenarios remain time-invariant unless switched. |
| water.storm_100yr_depth_mm | 120 mm | Default 1-in-100-year 24-hour design storm precipitation depth delivered via an analytically integrated symmetric triangular hyetograph. |
| water.storm_100yr_duration_h | 24 h | Default duration of a triggered storm surge event (peaking at `2×` mean storm intensity at midpoint). |

## Dump
| Key | Value | Reason |
|---|---|---|
| dump.x_m, y_m, width_m, length_m | (330, 100), 120 × 100 m | East of the pit; one lift holds the whole starter pit. |
| dump.lift_height_m | 10 m | Typical dump lift. |
| dump.repose_deg | 37° | Natural angle of repose (~1.33H:1V) for loose waste dumps and ore stockpiles, forming sloped outer faces instead of vertical cliffs. |
| *rule* build limits | 10–400 m sides, 1–50 m lifts | Guardrails on proposed dumps in Phase 2. |
| *rule* placement | fills outward from the tip point, then a new lift on the same footprint | Simple end-tipping advance; no setbacks yet. |

## Operational Feedback Loops (Phase 10)
| Key | Value | Reason |
|---|---|---|
| feedback.dump_max_lifts | 3 lifts | Engineered height/lift limit governing each dump/stockpile's geometric design capacity (`design_capacity_m3`). |
| feedback.stockpile_throttle_pct | 0.80 (80%) | ROM stockpile fill fraction that signals pit excavators to throttle ore loading before overflowing the pad. |
| feedback.stockpile_resume_pct | 0.96 (96%) | Hysteresis threshold below which a 100%-halted stockpile/dump resumes excavation (prevents rapid HALT/THROTTLE flicker). |
| feedback.stockpile_throttle_factor | 0.50 (50%) | Excavator loading rate multiplier while ROM ore stockpile is at or above `stockpile_throttle_pct`. |
| feedback.pit_flood_depth_m | 1.0 m | Pit sump water depth above which the active bench floods (`bench_flooded`), halting pit excavation until dewatered. |
| feedback.pit_resume_depth_m | 0.5 m | Sump water depth hysteresis threshold below which flooded-pit excavation safely resumes. |
| feedback.tsf_throttle_freeboard_m | 2.0 m | TSF embankment freeboard below which slurry-generating plants throttle throughput to 50% (`tsf_freeboard_throttle`). |
| feedback.tsf_halt_freeboard_m | 0.5 m | Critical TSF freeboard below which slurry discharge halts (`tsf_full_halt`) to prevent dam overtopping. |
| feedback.mill_low_feed_hours | 4.0 h | ROM stockpile buffer below which the processing plant ramps down to 75% (`low_feed`) to avoid sudden circuit starvation. |
| feedback.iron_spec_fe_pct | 52.0% Fe | Minimum Fe head grade for standard iron beneficiation; sub-spec diluted feed increases tailings reject fraction and applies a realized Fe price penalty. |
| feedback.iron_dilution_price_penalty | 0.20 (20%) | Maximum realized Fe product price discount fraction when iron head grade falls well below `iron_spec_fe_pct`. |
| feedback.domain_mismatch_frac | 0.35 (35%) | Share of mismatched ore domain (sulfide on Gold Heap Leach or oxide on Copper Flotation) that triggers a metallurgy mismatch alert. |
| feedback.dump_bay_spacing_m | 18.0 m | Crest length per concurrent tipping bay (`1..6` bays per pad) governing SimPy dump-crest congestion queueing. |
| feedback.fleet_queue_warn_pct | 0.25 (25%) | Truck queue-time share of cycle above which the Fleet Advisor recommends adding an excavator or upgrading bucket capacity. |
| feedback.fleet_idle_warn_pct | 0.35 (35%) | Excavator idle fraction (with no upstream holds) above which the Fleet Advisor recommends adding haul trucks. |

## Mine Closure, Rehabilitation & Lifecycle Economics (Phase 13C)
| Key | Value | Reason |
|---|---|---|
| closure.rehab_cost_usd_m2 | $8.50 / m² | Progressive waste/PAF dump re-contouring, topsoil re-spreading, and revegetation unit cost. |
| closure.closure_bond_usd_m2 | $4.00 / m² | Environmental financial assurance bond held per m² of unrehabilitated disturbed mine footprint (released as pads are rehabilitated). |
| closure.rehab_topsoil_thickness_m | 0.30 m | Organic topsoil cover thickness reclaimed from Topsoil Pile and spread onto rehabilitated dump lifts. |
| closure.rehab_runoff_coeff | 0.20 | Vegetated post-rehabilitation surface runoff coefficient (down from 0.45 bare waste rock) plus 80% ARD infiltration reduction. |
| closure.discount_rate_annual | 0.08 (8%/yr) | Standard mining project real discount rate for mine-life NPV and IRR valuation. |
| closure.availability_factor | 1.0 (24/7) | Default continuous availability (tunable down to e.g. 0.85 via `set_shift_availability` for realistic shift-change/maintenance schedules). |

## Blueprint Mode & Staged Construction (Phase 14)
| Key | Value | Reason |
|---|---|---|
| blueprint.duration_scale | 1.0 | Multiplier on staged construction durations (Early Works 6–8 h each, roads/pipes ~6 h/100 m, pads 8–14 h, Plant/TSF 28–30 h, mid-run blueprint expansions 8–18 h). |
| blueprint.step_s | 600 s | SimPy staged-construction integration tick (10 min) for smooth progressive CAPEX burn and dependency unlocking. |

## Haul route
| Key | Value | Reason |
|---|---|---|
| haul_route.points_m | 6-point polyline, 433 m | Long enough for a few minutes of haul each way; flat in Phase 1. |

## Roads
| Key | Value | Reason |
|---|---|---|
| roads.snap_m | 15 m | End points within 15 m of an existing node/vertex join it; within 15 m of a segment interior split it into a T-junction. |
| roads.access_m | 20 m | A road must come within 20 m of a pit or dump edge before an excavator can be assigned. |
| roads.loading_offset_m | 5 m | Loading and tip points sit 5 m outside the pit/dump edge nearest to the serving road end. |
| roads.max_grade | 0.10 (10%) | Maximum design haul road gradient enforced by the 3D terrain-aware A* auto-router (curves/contours around steep valley slopes). |
| roads.corridor_width_m | 12 m | Engineered haul road running width graded as a level cross-slope bench on non-flat terrain. |
| roads.pad_skirt_m | 6 m | Cut/fill transition skirt width tying graded level work pads smoothly into sloped hillsides. |
| economics.earthworks_capex_usd_m3 | $4.50 /m³ | Bulk cut/fill earthworks grading cost for leveling work pads and benching haul roads on sloped DEM terrain. |

## Scenario
| Key | Value | Reason |
|---|---|---|
| scenario.start | `"bare"` | Start Phase 2 on bare green ground (`"demo"` restores the pre-placed Phase 1 mine). |

## Simulation
| Key | Value | Reason |
|---|---|---|
| simulation.default_speed | 1× | Real-time default so bulldozers, loaders, excavators, and trucks move naturally; use Speed or Skip… to jump ahead. |
| simulation.max_speed | 3600× | One sim hour per real second. |
| simulation.max_step_s | 3600 s | Bound on one server step so a request stays quick. |

## Agent
| Key | Value | Reason |
|---|---|---|
| agent.provider | `"antigravity"` | Default to local `agy` CLI so the embedded console reuses the owner's signed-in Antigravity subscription with zero API keys (`"gemini"` and `"anthropic"` remain built in for API/cloud use). |
| agent.antigravity_bin | `"agy"` | Local Antigravity CLI binary invoked headlessly (`agy -p --output-format json --sandbox --disable-slash-commands`). |
| agent.antigravity_effort | `"low"` | Low reasoning effort keeps embedded console turns fast (~3 s) while preserving structured tool calling. |
| agent.antigravity_timeout_s | 60 s | Per-turn timeout guardrail for headless `agy` subprocess calls. |
| agent.gemini_model | `"gemini-3.8-flash"` | Used when `agent.provider = "gemini"` (Google AI Studio free tier). |
| agent.model | `"claude-sonnet-5-5"` | Used when `agent.provider = "anthropic"`; strong tool-use accuracy at lower cost than Opus. |
| agent.max_turns | 8 | Caps tool-use loops per user message so a runaway turn stops cleanly. |
| agent.max_tokens | 1024 | Enough for concise replies and tool calls while keeping latency low. |
| *rule* history & clicks | last 10 messages, last 10 clicks | Bounds token usage and map clutter while sending live mine state every turn. |

## Sanity check (default config)
- Excavator-limited rate: 89.7 t ÷ (45 + 4 × 30 s) = **1,957 t/h**.
- Truck cycle with no queue (Phase 1 demo, flat): 165 + 78 + 60 + 45 ≈ 348 s; one truck ≈ 930 t/h, so 3 trucks (2,790 t/h) are more than the excavator can load: expect queueing and about 1,900 t/h.
- In-pit ramp at 10 m depth (10% grade): leg ≥ 100 m adds 18 s empty down (20 km/h) + 36 s loaded up (10 km/h) = **+54 s** per cycle.
- Blasting 5,000 bank m³: 13,500 t of rock, **6,500 loose m³** of rubble (× 1.30 swell), **3,375 kg** of explosives (× 0.25 kg/t).
- Contained gold: 100,000 t of ore at 1.50 g/t = 150,000 g = **4,822.6 troy oz** (`÷ 31.1034768`).
- Plant feed: 4,000 t/day at 1.50 g/t and 92% recovery pours **177.5 oz/day** ($461k/day revenue at $2,600/oz) and generates 4,000 t/day of tailings solids.
- Tailings water: 4,000 t/day at 45% solids requires **4,889 m³/day** slurry water, settles into **2,857 m³/day** beach trapping **1,376 m³/day** interstitial pore water, and releases **3,513 m³/day** supernatant for reclaim.
- ARD & PAF segregation: 100,000 t of exposed unsegregated PAF waste generates **400 kg/day** CaCO3-eq acidity requiring **296 kg/day** hydrated lime ($74/day at $0.25/kg); segregating into an engineered PAF dump (90% cover efficiency) cuts this to **40 kg/day** ($7.40/day).

## Blueprint & Staged Construction (Phase 14)
| Key | Value | Reason |
|---|---|---|
| blueprint.duration_scale | 1.0 | Multiplier on dependency-ordered construction task durations (Early Works 6–8 h, Roads/Pipes ~6 h/100 m, Pads 8–14 h, Plant/TSF 28–30 h, Expansions 8–18 h). |
| blueprint.step_s | 600 s | SimPy integration cadence for progressive construction progress & CAPEX burn (flushed exactly on `run_for`). |

## Grade-Limited Real DEM Haulage (Phase 13D)
| Key | Value | Reason |
|---|---|---|
| trucks.grade_uphill_loaded_k | 10.0 | Rimpull-limited loaded climb: `v = v_loaded / (1 + k * grade)` gives 10 km/h at +10% grade (50% of 20 km/h flat speed). |
| trucks.grade_downhill_loaded_k | 4.0 | Retarder-limited loaded descent on downhill haul grades. |
| trucks.grade_uphill_empty_k | 5.0 | Empty return climb speed derate on sloped DEMs. |
| trucks.grade_downhill_empty_k | 2.0 | Empty return descent speed derate. |
| trucks.max_recommended_grade_pct | 10.0 % | Standard open-pit surface haul road grade threshold before Fleet Advisor flags rimpull/reroute warning. |

## Seeded Procedural Geology (Phase 15a)
| Key | Value | Reason |
|---|---|---|
| geology.difficulty | `"standard"` | Preserves exact Phase 4 baseline for `seed = 42`; `"easy"` generates a compact, shallow high-grade oxide core (2.5 m overburden, 24 m oxide base, 1.35× peak grade) for beginner success; `"hard"` generates deeper, dispersed lenses with thicker overburden (6 m) and shallower sulfide/PAF (12 m). |
| Seed code format | `<DEP>-<DIFF>-<SEED>` | Human-readable shareable seed codes (e.g., `AU-EASY-42`, `CU-STD-1337`, `FE-HARD-9001`, `AUCU-EASY-77`) guaranteeing deterministic 3D block model reproducibility. |

## Blasting Fragmentation (Kuz-Ram) & Energy/Carbon Ledger (Phase 16c & 16d)
| Key | Value | Reason |
|---|---|---|
| Kuz-Ram baseline P80 | 180 mm | Cunningham empirical fragmentation at `0.25 kg/t` ANFO (`A = 7.0`, `n = 1.35`); higher powder factor reduces P80, boosting mill throughput & lowering mill `kWh/t`. |
| energy.diesel_haul_l_per_tkm | 0.045 L/t·km | Rigid 90 t haul truck diesel consumption scaled by `+4%` per 1% max road grade (Scope 1 @ `2.68 kg CO2e/L`). |
| energy.diesel_dig_l_per_t | 0.18 L/t | Hydraulic excavator + bench support diesel burn per tonne mined (Scope 1). |
| energy.grid_kg_co2_per_kwh | 0.42 kg/kWh | Scope 2 grid electricity emission factor applied to route-specific mill power (`CIL 26`, `Flotation 22`, `Iron 12`, `Heap Leach 6 kWh/t`). |
