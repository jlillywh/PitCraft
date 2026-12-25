"""JSON tool schemas for PitCraft AI agents (extracted from mine/tools.py in Stage V82)."""
from __future__ import annotations

TOOL_SPECS: list[dict] = [
    {
        "name": "propose_pit",
        "description": (
            "Propose a rectangular open pit for user confirmation (does not build immediately). "
            "Provide either south-west corner (x, y) or centre (cx, cy), plus width (east-west), "
            "length (north-south) and depth in metres."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m). Use with y."},
                "y": {"type": "number", "description": "South-west corner northing (m). Use with x."},
                "cx": {"type": "number", "description": "Pit centre easting (m). Use with cy."},
                "cy": {"type": "number", "description": "Pit centre northing (m). Use with cx."},
                "width": {"type": "number", "description": "East-west width in metres (10-400)."},
                "length": {"type": "number", "description": "North-south length in metres (10-400)."},
                "depth": {"type": "number", "description": "Total pit depth in metres (5-100)."},
                "bench_height": {"type": "number", "description": "Optional bench height in metres."},
                "batter_angle_deg": {
                    "type": "number",
                    "description": "Optional bench face angle from horizontal in degrees (0-90; 90 is vertical).",
                },
                "berm_width_m": {
                    "type": "number",
                    "description": "Optional catch berm width between benches in metres (>= 0).",
                },
            },
            "required": ["width", "length", "depth"],
        },
    },
    {
        "name": "propose_dump",
        "description": (
            "Propose a rectangular waste dump for user confirmation (does not build immediately). "
            "Provide either south-west corner (x, y) or centre (cx, cy), plus width and length in metres."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m). Use with y."},
                "y": {"type": "number", "description": "South-west corner northing (m). Use with x."},
                "cx": {"type": "number", "description": "Dump centre easting (m). Use with cy."},
                "cy": {"type": "number", "description": "Dump centre northing (m). Use with cx."},
                "width": {"type": "number", "description": "East-west width in metres (10-400)."},
                "length": {"type": "number", "description": "North-south length in metres (10-400)."},
                "lift_height": {"type": "number", "description": "Optional dump lift height in metres."},
            },
            "required": ["width", "length"],
        },
    },
    {
        "name": "propose_stockpile",
        "description": (
            "Propose a rectangular ore stockpile for user confirmation (does not build immediately). "
            "Provide either south-west corner (x, y) or centre (cx, cy), plus width and length in metres."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m). Use with y."},
                "y": {"type": "number", "description": "South-west corner northing (m). Use with x."},
                "cx": {"type": "number", "description": "Stockpile centre easting (m). Use with cy."},
                "cy": {"type": "number", "description": "Stockpile centre northing (m). Use with cx."},
                "width": {"type": "number", "description": "East-west width in metres (10-400)."},
                "length": {"type": "number", "description": "North-south length in metres (10-400)."},
                "lift_height": {"type": "number", "description": "Optional stockpile lift height in metres."},
            },
            "required": ["width", "length"],
        },
    },
    {
        "name": "propose_haul_road",
        "description": (
            "Propose a haul road polyline for user confirmation (does not build immediately). "
            "Points must be inside the map and segments must not cross any pit footprint."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "points": {
                    "type": "array",
                    "description": "Ordered list of at least two [x, y] waypoints in metres.",
                    "minItems": 2,
                    "items": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 2,
                        "maxItems": 2,
                    },
                },
            },
            "required": ["points"],
        },
    },
    {
        "name": "confirm_build",
        "description": "Build the currently pending pit, dump, or haul road proposal.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "cancel_build",
        "description": "Cancel and discard the currently pending build proposal.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "assign_excavator",
        "description": (
            "Assign the excavator to dig a pit and haul waste to a waste dump, and optionally "
            "route ore (>= cutoff grade) to an ore stockpile. Every destination must exist and be "
            "connected by haul roads within 20 m of its edge."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer", "description": "ID of the pit to excavate."},
                "dump_id": {"type": "integer", "description": "ID of the waste dump to haul waste to."},
                "stockpile_id": {
                    "type": "integer",
                    "description": "Optional ID of an ore stockpile to receive loads at or above cutoff grade.",
                },
                "paf_dump_id": {
                    "type": "integer",
                    "description": "Optional ID of an engineered PAF waste dump for Potentially Acid Forming sulfide waste.",
                },
                "excavator_id": {
                    "type": "integer",
                    "description": "Optional 1-based excavator ID (e.g., 1 for EX1, 2 for EX2) to assign independently to its own pit/dump loop.",
                },
            },
            "required": ["pit_id", "dump_id"],
        },
    },
    {
        "name": "set_cutoff",
        "description": "Set the gold cutoff grade (g/t Au) separating ore from waste.",
        "input_schema": {
            "type": "object",
            "properties": {
                "grade_gt": {"type": "number", "description": "Gold cutoff grade in g/t Au (>= 0)."},
            },
            "required": ["grade_gt"],
        },
    },
    {
        "name": "set_fleet",
        "description": "Set the active haul truck fleet count (0-50).",
        "input_schema": {
            "type": "object",
            "properties": {
                "count": {"type": "integer", "description": "Desired number of haul trucks (0-50)."},
            },
            "required": ["count"],
        },
    },
    {
        "name": "start",
        "description": "Start or resume the simulation.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "pause",
        "description": "Pause the simulation.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "set_speed",
        "description": "Set simulation speed in simulated seconds per real second.",
        "input_schema": {
            "type": "object",
            "properties": {
                "speed": {"type": "number", "description": "Simulation speed multiplier."},
            },
            "required": ["speed"],
        },
    },
    {
        "name": "status",
        "description": "Return current simulation status and production numbers.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "describe_mine",
        "description": "Return a short text summary of built pits, dumps, roads, pending proposals, and running state.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "blast",
        "description": (
            "Immediately blast the next in-situ rock in dig order (whole cells, current bench first) "
            "in a pit. No confirmation step is required."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer", "description": "ID of the pit to blast."},
                "volume_m3": {
                    "type": "number",
                    "description": "Optional target bank volume to blast in m3 (defaults to default_blast_bank_m3).",
                },
            },
            "required": ["pit_id"],
        },
    },
    {
        "name": "blast_strip",
        "description": (
            "Immediately blast current-bench in-situ cells inside a rectangular strip of a pit. "
            "Specify the strip by its south-west corner (x, y), east-west width, and north-south length."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer", "description": "ID of the pit to blast."},
                "x": {"type": "number", "description": "Strip south-west corner easting (m)."},
                "y": {"type": "number", "description": "Strip south-west corner northing (m)."},
                "width": {"type": "number", "description": "Strip east-west width in metres (> 0)."},
                "length": {"type": "number", "description": "Strip north-south length in metres (> 0)."},
            },
            "required": ["pit_id", "x", "y", "width", "length"],
        },
    },
    {
        "name": "set_auto_blast",
        "description": "Enable or disable automatic blasting when the excavator runs out of blasted rock.",
        "input_schema": {
            "type": "object",
            "properties": {
                "on": {
                    "type": "boolean",
                    "description": "True to enable auto-blast, False to require manual blasting.",
                },
            },
            "required": ["on"],
        },
    },
    {
        "name": "drill",
        "description": (
            "Immediately drill one vertical exploration hole at (x, y) to reveal gold grades "
            "(g/t Au) at depth. No confirmation step is required."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "Drill collar easting (m)."},
                "y": {"type": "number", "description": "Drill collar northing (m)."},
                "depth_m": {
                    "type": "number",
                    "description": "Optional hole depth in metres (defaults to 50 m, max 100 m).",
                },
            },
            "required": ["x", "y"],
        },
    },
    {
        "name": "drill_grid",
        "description": (
            "Immediately drill a regular grid of vertical exploration holes inside a rectangle "
            "given by its south-west corner (x, y), east-west width, and north-south length "
            "(capped at 25 holes per call)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m)."},
                "y": {"type": "number", "description": "South-west corner northing (m)."},
                "width": {"type": "number", "description": "East-west grid width in metres."},
                "length": {"type": "number", "description": "North-south grid length in metres."},
                "spacing_m": {"type": "number", "description": "Optional hole spacing in metres (default 40 m)."},
                "depth_m": {"type": "number", "description": "Optional hole depth in metres (default 50 m)."},
            },
            "required": ["x", "y", "width", "length"],
        },
    },
    {
        "name": "exploration_summary",
        "description": "Summarize all exploration drillholes drilled so far and their top gold intercepts.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "propose_plant",
        "description": (
            "Propose a gold processing plant footprint for user confirmation. "
            "Provide either south-west corner (x, y) or centre (cx, cy); width, length, throughput_tpd, and recovery are optional."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m). Use with y."},
                "y": {"type": "number", "description": "South-west corner northing (m). Use with x."},
                "cx": {"type": "number", "description": "Plant centre easting (m). Use with cy."},
                "cy": {"type": "number", "description": "Plant centre northing (m). Use with cx."},
                "width": {"type": "number", "description": "Optional east-west width in metres (default 60)."},
                "length": {"type": "number", "description": "Optional north-south length in metres (default 40)."},
                "throughput_tpd": {"type": "number", "description": "Optional milling rate in tonnes/day."},
                "recovery": {"type": "number", "description": "Optional metallurgical recovery fraction (0-1)."},
                "route": {
                    "type": "string",
                    "description": "Processing route: 'cil', 'heap_leach', 'flotation', or 'beneficiation'.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "set_plant_rate",
        "description": "Set the processing plant milling rate in tonnes per day.",
        "input_schema": {
            "type": "object",
            "properties": {
                "throughput_tpd": {"type": "number", "description": "Target milling throughput in tonnes per day (> 0)."},
            },
            "required": ["throughput_tpd"],
        },
    },
    {
        "name": "economics_summary",
        "description": "Return cumulative gold poured, revenue, operating costs, net cashflow, and cost per ounce.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "propose_tsf",
        "description": (
            "Propose a rectangular Tailings Storage Facility (TSF) for user confirmation. "
            "Provide either south-west corner (x, y) or centre (cx, cy); width, length, and dam_height_m are optional."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m). Use with y."},
                "y": {"type": "number", "description": "South-west corner northing (m). Use with x."},
                "cx": {"type": "number", "description": "TSF centre easting (m). Use with cy."},
                "cy": {"type": "number", "description": "TSF centre northing (m). Use with cx."},
                "width": {"type": "number", "description": "Optional east-west width in metres (default 120)."},
                "length": {"type": "number", "description": "Optional north-south length in metres (default 100)."},
                "dam_height_m": {"type": "number", "description": "Optional perimeter embankment height in metres (default 15)."},
            },
            "required": [],
        },
    },
    {
        "name": "set_dewatering",
        "description": "Enable or disable pit dewatering pumps.",
        "input_schema": {
            "type": "object",
            "properties": {
                "on": {"type": "boolean", "description": "True to pump pit water out, False to let it accumulate."},
            },
            "required": ["on"],
        },
    },
    {
        "name": "water_balance_summary",
        "description": "Return the site-wide water balance (inflows, outflows, reclaim, pond/pit storage, river discharge) and tailings solids balance.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "load_dem",
        "description": (
            "Load a terrain Digital Elevation Model ('flat', 'sample' for the bundled valley/ridge DEM, "
            "or a file path to .asc, .npy, .npz, or .tif/.tiff) and reset the scenario."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "'flat', 'sample', or path to a DEM file."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "set_deposit",
        "description": (
            "Switch the mineral deposit preset ('gold', 'gold_copper', 'copper', or 'iron') "
            "with its default cutoff grade and reset the scenario."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "preset": {
                    "type": "string",
                    "description": "Deposit preset: 'gold', 'gold_copper', 'copper', or 'iron'.",
                },
            },
            "required": ["preset"],
        },
    },
    {
        "name": "propose_paf_dump",
        "description": (
            "Propose an engineered PAF (Potentially Acid Forming) waste dump with clay/liner "
            "encapsulation for user confirmation (reduces ARD generation by 90%)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m). Use with y."},
                "y": {"type": "number", "description": "South-west corner northing (m). Use with x."},
                "cx": {"type": "number", "description": "Dump centre easting (m). Use with cy."},
                "cy": {"type": "number", "description": "Dump centre northing (m). Use with cx."},
                "width": {"type": "number", "description": "East-west width in metres (10-400)."},
                "length": {"type": "number", "description": "North-south length in metres (10-400)."},
                "lift_height": {"type": "number", "description": "Optional lift height in metres."},
            },
            "required": ["width", "length"],
        },
    },
    {
        "name": "set_ard_treatment",
        "description": "Enable or disable hydrated-lime ARD neutralization treatment.",
        "input_schema": {
            "type": "object",
            "properties": {
                "on": {"type": "boolean", "description": "True to neutralize ARD acidity with lime, False to leave untreated."},
            },
            "required": ["on"],
        },
    },
    {
        "name": "set_budget",
        "description": "Set the initial investor equity funding budget (USD), or raise additional investor capital when add=true.",
        "input_schema": {
            "type": "object",
            "properties": {
                "amount_usd": {"type": "number", "description": "Funding amount in USD (e.g. 25000000 for $25M)."},
                "add": {"type": "boolean", "description": "If true, add amount_usd as new investor capital; if false, set total budget."},
            },
            "required": ["amount_usd"],
        },
    },
    {
        "name": "propose_topsoil_stockpile",
        "description": (
            "Propose a dedicated organic Topsoil Stockpile pad for reclamation (required before stripping topsoil "
            "from a pit). Must be connected to the pit by a haul road."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "South-west corner easting (m). Use with y."},
                "y": {"type": "number", "description": "South-west corner northing (m). Use with x."},
                "cx": {"type": "number", "description": "Centre easting (m). Use with cy."},
                "cy": {"type": "number", "description": "Centre northing (m). Use with cx."},
                "width": {"type": "number", "description": "East-west width in metres (10-400)."},
                "length": {"type": "number", "description": "North-south length in metres (10-400)."},
                "lift_height": {"type": "number", "description": "Optional lift height in metres (default 5 m)."},
            },
            "required": ["width", "length"],
        },
    },
    {
        "name": "strip_topsoil",
        "description": (
            "Strip the organic topsoil layer from a pit (free-dig, zero explosives) and haul it to a "
            "road-connected Topsoil Stockpile for reclamation."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer", "description": "Optional pit ID (defaults to active or sole pit)."},
                "topsoil_id": {"type": "integer", "description": "Optional Topsoil Stockpile ID (defaults to nearest connected)."},
                "simulated": {"type": "boolean", "description": "If true, simulate progressive stripping with dozers, wheel loader, and trucks in real time."},
            },
            "required": [],
        },
    },
    {
        "name": "strip_overburden",
        "description": (
            "Release Bench 1 unconsolidated overburden for free-digging with zero explosives. "
            "Requires topsoil stripped first and a haul road connecting the pit to a NAF Waste Dump."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer", "description": "Optional pit ID (defaults to active or sole pit)."},
                "dump_id": {"type": "integer", "description": "Optional Waste Dump ID (defaults to nearest connected)."},
            },
            "required": [],
        },
    },
    {
        "name": "propose_conveyor",
        "description": (
            "Propose an overland Ore Conveyor connecting an Ore Stockpile to a Processing Plant "
            "(required to feed ore into the plant). Omit points to auto-route between stockpile and plant."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}, "description": "Optional [x, y] polyline waypoints."},
                "stockpile_id": {"type": "integer", "description": "Optional Ore Stockpile ID."},
                "plant_id": {"type": "integer", "description": "Optional Processing Plant ID."},
            },
            "required": [],
        },
    },
    {
        "name": "propose_pipeline",
        "description": (
            "Propose a twin HDPE Tailings Slurry & Reclaim Water Pipeline from a Processing Plant to a TSF "
            "(required for slurry-generating plants like CIL, Flotation, or Beneficiation). Omit points to auto-route."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}, "description": "Optional [x, y] polyline waypoints."},
                "plant_id": {"type": "integer", "description": "Optional Processing Plant ID."},
                "tsf_id": {"type": "integer", "description": "Optional TSF ID."},
            },
            "required": [],
        },
    },
    {
        "name": "buy_equipment",
        "description": "Purchase additional capital equipment ('excavator' or 'truck') from the mine's cash balance.",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["excavator", "truck"], "description": "Equipment type to buy."},
                "count": {"type": "integer", "description": "Number of units to purchase (default 1)."},
            },
            "required": ["kind"],
        },
    },
    {
        "name": "buy_upgrade",
        "description": "Invest in a capital improvement ('bucket' hydraulics upgrade or 'plant_expansion').",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["bucket", "plant_expansion"], "description": "Upgrade to purchase."},
                "add_tpd": {"type": "number", "description": "Throughput expansion in t/day for plant_expansion (default 2000)."},
                "plant_id": {"type": "integer", "description": "Optional plant ID to expand."},
            },
            "required": ["kind"],
        },
    },
    {
        "name": "propose_water_pond",
        "description": "Propose a lined water management pond ('contact_pond', 'sediment_pond', or 'evap_pond').",
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"}, "y": {"type": "number"},
                "cx": {"type": "number"}, "cy": {"type": "number"},
                "width": {"type": "number"}, "length": {"type": "number"},
                "kind": {"type": "string", "enum": ["contact_pond", "sediment_pond", "evap_pond"]},
                "depth_m": {"type": "number"},
            },
            "required": ["width", "length"],
        },
    },
    {
        "name": "propose_channel",
        "description": "Propose a water channel ('diversion' clean-water interceptor ditch or 'drainage' contact runoff channel).",
        "input_schema": {
            "type": "object",
            "properties": {
                "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
                "kind": {"type": "string", "enum": ["diversion", "drainage"]},
                "capacity_m3_day": {"type": "number"},
            },
            "required": ["points"],
        },
    },
    {
        "name": "propose_water_pipe",
        "description": "Propose a pressurized HDPE water transfer pipeline connecting two water nodes (Pit, Water Pond, or TSF).",
        "input_schema": {
            "type": "object",
            "properties": {
                "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
                "capacity_m3_day": {"type": "number"},
            },
            "required": ["points"],
        },
    },
    {
        "name": "propose_pump",
        "description": "Propose a centrifugal pump station at (x, y) attached to a Pit, Water Pond, TSF, or Water Pipe.",
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"}, "y": {"type": "number"},
                "capacity_m3_day": {"type": "number"},
            },
            "required": ["x", "y"],
        },
    },
    {
        "name": "set_climate",
        "description": "Set live rainfall (mm/day), evaporation (mm/day), or zero_discharge site policy.",
        "input_schema": {
            "type": "object",
            "properties": {
                "rainfall_mm_day": {"type": "number"},
                "evaporation_mm_day": {"type": "number"},
                "zero_discharge": {"type": "boolean"},
            },
            "required": [],
        },
    },
    {
        "name": "set_display",
        "description": (
            "Control 3D viewport layers, panels, and visual display settings directly: "
            "show_drillholes, show_drillhole_labels, show_labels, subsurface_open, corelog_open, "
            "ground_opacity (0.05..1.0), wireframe, collapse_dashboard, collapse_toolbar, collapse_console."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "show_drillholes": {"type": "boolean"},
                "show_drillhole_labels": {"type": "boolean"},
                "show_labels": {"type": "boolean"},
                "subsurface_open": {"type": "boolean"},
                "corelog_open": {"type": "boolean"},
                "ground_opacity": {"type": "number"},
                "wireframe": {"type": "boolean"},
                "collapse_dashboard": {"type": "boolean"},
                "collapse_toolbar": {"type": "boolean"},
                "collapse_console": {"type": "boolean"},
            },
            "required": [],
        },
    },
    {
        "name": "control_camera",
        "description": (
            "Focus or move the 3D browser camera to a preset ('overview', 'top_down', 'north', 'south', 'east', 'west'), "
            "a facility target ('pit:1', 'plant:1', 'tsf:1', 'ore', 'waste', 'paf', 'topsoil', 'contact', 'sediment', 'evap', 'pond:1', 'pump:1'), "
            "or (x, y) coordinates, with optional zoom ('close', 'medium', 'wide') and inspect=true to pin its status card."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "preset": {"type": "string", "enum": ["overview", "top_down", "north", "south", "east", "west"]},
                "target": {"type": "string"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "zoom": {"type": "string", "enum": ["close", "medium", "wide"]},
                "inspect": {"type": "boolean"},
            },
            "required": [],
        },
    },
    {
        "name": "propose_auto_roads",
        "description": (
            "Automatically design a 3D terrain-aware, grade-limited (<=10%), obstacle-avoiding haul road "
            "network connecting all unconnected Pits to Topsoil Piles, Waste Dumps, Ore Stockpiles, and "
            "PAF Dumps (sharing a common trunk spine). Leaves the network pending for confirm_build."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer", "description": "Optional pit ID (defaults to all pits)."},
                "dump_ids": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "Optional subset of dump/stockpile/topsoil IDs to connect.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "restart_simulation",
        "description": (
            "Rewind simulation time back to Day 1 00:00 (paused) while keeping every built mine "
            "component (pit footprint, dumps, stockpiles, plant, TSF, roads, conveyors, pipelines, "
            "water ponds/channels/pipes/pumps, drillholes, and fleet). Resets the pit to unexcavated "
            "with topsoil intact so the user can tweak components and re-simulate cleanly."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "reset_mine",
        "description": "Clear all built components and reset to a blank slate (bare ground at Day 1 00:00).",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "modify_pit",
        "description": (
            "Modify an existing pit's target depth, batter angle, or catch berm width for remaining "
            "unexcavated benches (simulated excavation — already-dug benches stay untouched and mass/volume stays balanced)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer"},
                "depth_m": {"type": "number", "description": "New target pit depth in metres (must be >= already-dug depth)."},
                "batter_angle_deg": {"type": "number", "description": "New bench face batter angle (30-90 deg)."},
                "berm_width_m": {"type": "number", "description": "New catch berm width (0-20 m)."},
            },
            "required": [],
        },
    },
    {
        "name": "pushback_pit",
        "description": (
            "Stage a lateral Phase 2 pit pushback (east/west/north/south by expand_m) via simulated excavation "
            "(zero instant cut; already-mined benches stay intact and excavators strip the pushback top-down)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pit_id": {"type": "integer"},
                "direction": {"type": "string", "enum": ["east", "west", "north", "south"]},
                "expand_m": {"type": "number", "description": "Lateral pushback width in metres (5-80 m, default 20)."},
            },
            "required": ["direction"],
        },
    },
    {
        "name": "expand_dump_footprint",
        "description": (
            "Extend a Waste Dump, Ore Stockpile, PAF Dump, or Topsoil Pile footprint laterally "
            "(east/west/north/south by expand_m) via simulated work with earthworks/liner CAPEX."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "dump_id": {"type": "integer"},
                "direction": {"type": "string", "enum": ["east", "west", "north", "south"]},
                "expand_m": {"type": "number", "description": "Lateral extension width in metres (5-80 m, default 20)."},
            },
            "required": ["dump_id", "direction"],
        },
    },
    {
        "name": "preview_modification",
        "description": "Read-only pre-confirm engineering delta preview (CAPEX, Wall FoS, ore/volume, new fill %).",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["pit_redesign", "pit_pushback", "dump_footprint", "tsf_raise"]},
                "target_id": {"type": "integer"},
                "depth_m": {"type": "number"},
                "batter_angle_deg": {"type": "number"},
                "berm_width_m": {"type": "number"},
                "direction": {"type": "string", "enum": ["east", "west", "north", "south"]},
                "expand_m": {"type": "number"},
                "raise_m": {"type": "number"},
            },
            "required": ["kind"],
        },
    },
    {
        "name": "set_water_setpoint",
        "description": (
            "Set or clear an active water-level (target_depth_m on a Water Pond) or freeboard "
            "(target_freeboard_m on a TSF) setpoint so connected pumps draw down water in simulated time."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "target_type": {"type": "string", "enum": ["pond", "tsf"]},
                "target_id": {"type": "integer"},
                "target_depth_m": {"type": "number"},
                "target_freeboard_m": {"type": "number"},
                "clear": {"type": "boolean"},
            },
            "required": ["target_type", "target_id"],
        },
    },
    {
        "name": "raise_tsf_dam",
        "description": "Stage an engineered TSF embankment crest raise (+1..+15 m, max 40 m total) with CAPEX to increase freeboard.",
        "input_schema": {
            "type": "object",
            "properties": {
                "tsf_id": {"type": "integer"},
                "raise_m": {"type": "number", "description": "Crest height raise in metres (default 3.0)."},
                "staged": {"type": "boolean", "description": "If true, construct embankment progressively over simulated time."},
            },
            "required": [],
        },
    },
    {
        "name": "expand_dump_capacity",
        "description": "Expand a Waste Dump, Ore Stockpile, or PAF Dump engineered lift limit (+1..+3 lifts, max 6) with CAPEX.",
        "input_schema": {
            "type": "object",
            "properties": {
                "dump_id": {"type": "integer"},
                "extra_lifts": {"type": "integer", "description": "Number of lifts to add (1-3)."},
            },
            "required": ["dump_id"],
        },
    },
    {
        "name": "toggle_pump",
        "description": "Switch a centrifugal Pump Station ON/OFF or adjust its rated pumping capacity (m3/day).",
        "input_schema": {
            "type": "object",
            "properties": {
                "pump_id": {"type": "integer"},
                "active": {"type": "boolean"},
                "capacity_m3_day": {"type": "number"},
            },
            "required": ["pump_id"],
        },
    },
    {
        "name": "load_scenario",
        "description": (
            "Reset the map and load one of the 3 real-world commodity starter scenarios: "
            "'gold_heap_leach', 'copper_flotation', or 'iron_beneficiation'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "scenario_id": {
                    "type": "string",
                    "enum": ["gold_heap_leach", "copper_flotation", "iron_beneficiation"],
                },
            },
            "required": ["scenario_id"],
        },
    },
    {
        "name": "set_climate_profile",
        "description": (
            "Switch the seasonal hydrology climate regime ('steady', 'temperate_seasonal', "
            "'monsoon_tropical', 'arid_desert', or 'custom' with 12 monthly rainfall & evaporation arrays)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "profile": {
                    "type": "string",
                    "enum": ["steady", "temperate_seasonal", "monsoon_tropical", "arid_desert", "custom"],
                },
                "monthly_rain_mm_day": {"type": "array", "items": {"type": "number"}},
                "monthly_evap_mm_day": {"type": "array", "items": {"type": "number"}},
            },
            "required": ["profile"],
        },
    },
    {
        "name": "trigger_storm_event",
        "description": (
            "Trigger a realistic 1-in-100-year design storm surge (triangular hyetograph, default 120 mm over 24 h) "
            "to stress-test TSF freeboard, Contact/Evaporation Ponds, Diversion Channels, and Pit Dewatering."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "depth_mm": {"type": "number", "description": "Total storm rainfall depth in mm (5-600, default 120)."},
                "duration_hours": {"type": "number", "description": "Storm duration in hours (1-168, default 24)."},
                "label": {"type": "string"},
            },
            "required": [],
        },
    },
    {
        "name": "rehabilitate_dump",
        "description": (
            "Progressively rehabilitate a Waste Dump or PAF Dump by re-spreading organic topsoil from Topsoil Pile "
            "and revegetating it, reducing site environmental closure bond liability and surface runoff."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "dump_id": {"type": "integer"},
                "fraction": {"type": "number", "description": "Target rehabilitated fraction (0.05 to 1.0, default 1.0)."},
            },
            "required": ["dump_id"],
        },
    },
    {
        "name": "set_shift_availability",
        "description": "Set equipment shift availability factor (0.50 to 1.00; e.g. 0.85 for two 12h shifts with shift changes).",
        "input_schema": {
            "type": "object",
            "properties": {
                "availability": {"type": "number"},
            },
            "required": ["availability"],
        },
    },
    {
        "name": "closure_economics_summary",
        "description": "Return mine-life NPV (@8%), IRR, payback period, rehabilitation progress, and environmental closure bond liability.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "set_blueprint_mode",
        "description": "Toggle 2D Blueprint Planning Mode so proposed facilities are staged as planned footprints before staged construction.",
        "input_schema": {
            "type": "object",
            "properties": {"enabled": {"type": "boolean"}},
            "required": ["enabled"],
        },
    },
    {
        "name": "blueprint_summary",
        "description": "Return the 2D Blueprint & Staged Construction schedule, active build progress, and CAPEX summary.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "approve_blueprint",
        "description": "Approve all planned Blueprint items, auto-generate Stage 1 Early Works (laydown yard, site office, access road), and launch dependency-ordered construction.",
        "input_schema": {
            "type": "object",
            "properties": {"start_sim": {"type": "boolean"}},
            "required": [],
        },
    },
    {
        "name": "remove_blueprint_task",
        "description": "Undo or remove an unapproved planned Blueprint item or expansion draft before approval (by task_id, facility_ref like 'dump:1', or omitting both to undo the last planned item).",
        "input_schema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "integer"},
                "facility_ref": {"type": "string"},
            },
            "required": [],
        },
    },
    {
        "name": "draft_blueprint_expansion",
        "description": "Draft a mid-run mine expansion (pit pushback, pit redesign, dump extension, dump lift, TSF raise, or plant mill expansion) into the Blueprint queue with cost/schedule preview.",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["pit_pushback", "pit_redesign", "dump_footprint", "dump_extension", "dump_lift", "tsf_raise", "plant_expansion"]},
                "target_id": {"type": "integer"},
                "depth_m": {"type": "number"},
                "batter_angle_deg": {"type": "number"},
                "berm_width_m": {"type": "number"},
                "direction": {"type": "string", "enum": ["north", "south", "east", "west"]},
                "expand_m": {"type": "number"},
                "extra_lifts": {"type": "integer"},
                "raise_m": {"type": "number"},
                "add_tpd": {"type": "number"},
                "approve_now": {"type": "boolean"},
            },
            "required": ["kind"],
        },
    },
    {
        "name": "reroute_haul_road",
        "description": "Reroute an existing haul road along new [x, y] waypoints (for example to flatten steep DEM grades <= 10%).",
        "input_schema": {
            "type": "object",
            "properties": {
                "road_id": {"type": "integer"},
                "points": {
                    "type": "array",
                    "items": {"type": "array", "items": {"type": "number"}},
                },
            },
            "required": ["road_id", "points"],
        },
    },
    {
        "name": "reroute_water_pipe",
        "description": "Reroute an existing water transfer pipe along new [x, y] waypoints.",
        "input_schema": {
            "type": "object",
            "properties": {
                "pipe_id": {"type": "integer"},
                "points": {
                    "type": "array",
                    "items": {"type": "array", "items": {"type": "number"}},
                },
            },
            "required": ["pipe_id", "points"],
        },
    },
    {
        "name": "set_geology_seed",
        "description": (
            "Generate a reproducible procedural 3D orebody from a seed, difficulty ('easy' compact high-grade core, "
            "'standard', or 'hard'), deposit preset, or shareable seed_code (e.g. 'AU-EASY-42')."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "seed": {"type": "integer"},
                "difficulty": {"type": "string", "enum": ["easy", "standard", "hard"]},
                "deposit": {"type": "string", "enum": ["gold", "gold_copper", "copper", "iron"]},
                "seed_code": {"type": "string"},
            },
            "required": [],
        },
    },
    {
        "name": "list_campaign_missions",
        "description": "List all student campaign missions with goals, 3-star criteria, unlock state, and best star scores.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "start_campaign_mission",
        "description": "Start a student campaign mission on top of Blueprint Mode and seeded procedural geology.",
        "input_schema": {
            "type": "object",
            "properties": {
                "mission_id": {
                    "type": "string",
                    "enum": ["first_gold_pour", "wet_season_zero_discharge", "fleet_throughput_challenge", "positive_npv_closure"],
                },
                "force_unlock": {"type": "boolean"},
            },
            "required": ["mission_id"],
        },
    },
    {
        "name": "evaluate_campaign_mission",
        "description": "Evaluate live progress and 3-star Cost/Time/Safety scoring for the active campaign mission.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "set_powder_factor",
        "description": "Tune blasting explosive powder factor (0.15-0.55 kg/t ANFO) to control Kuz-Ram rock fragmentation (P80 mm), mill throughput, and grinding energy (kWh/t).",
        "input_schema": {
            "type": "object",
            "properties": {
                "powder_factor_kg_t": {"type": "number"},
            },
            "required": ["powder_factor_kg_t"],
        },
    },
    {
        "name": "optimize_pit_and_cutoff",
        "description": "Compute 3D optimised pit shells (starter RF 0.65 & ultimate RF 1.0) and a Lane-style NPV cutoff grade curve on the block model.",
        "input_schema": {
            "type": "object",
            "properties": {
                "max_depth_m": {"type": "number"},
                "apply_cutoff": {"type": "boolean"},
            },
            "required": [],
        },
    },
    {
        "name": "set_dispatch_mode",
        "description": "Switch haul truck dispatch between 'fixed' assignment and 'queue_aware' dynamic GPS dispatch with KPI comparison.",
        "input_schema": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["fixed", "queue_aware"]},
            },
            "required": ["mode"],
        },
    },
    {
        "name": "review_blueprint",
        "description": (
            "Run the Friendly AI Blueprint Mentor deterministic engineering checks (ore sterilization, "
            "TSF sizing, haul road grade > 10%, 100-yr storm pond capacity, pit wall FoS, topsoil salvage) "
            "and return plain-English WHY explanations plus one-tap fix actions."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "engineering_tutor",
        "description": (
            "Run a live telemetry-grounded mining engineering diagnosis (bottlenecks, expansion, water, or geotech) "
            "explaining Cause -> Effect -> Fix and focusing the 3D camera on the key facility."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "enum": ["bottlenecks", "expansion", "water", "geotech"]},
            },
            "required": [],
        },
    },
    {
        "name": "snapshot_blueprint_plan",
        "description": "Save the current 2D Blueprint draft as Plan A for side-by-side CAPEX, build-time, and Mentor score comparison.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
            },
            "required": [],
        },
    },
    {
        "name": "compare_blueprint_plans",
        "description": "Compare saved Blueprint Plan A against the current Blueprint draft (Plan B) on CAPEX, build hours, haulage, and Mentor grade.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "compare_scenarios",
        "description": "Run all 3 starter commodity scenarios (Gold Heap Leach, Copper Flotation, Iron Beneficiation) for sim_hours and return a KPI scorecard.",
        "input_schema": {
            "type": "object",
            "properties": {
                "sim_hours": {"type": "number"},
            },
            "required": [],
        },
    },
    {
        "name": "trigger_market_event",
        "description": "Trigger a Phase 18A market or weather news event (metal_rally, metal_dip, fuel_spike, cloudburst, truck_breakdown).",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["metal_rally", "metal_dip", "fuel_spike", "cloudburst", "truck_breakdown"]},
            },
            "required": [],
        },
    },
    {
        "name": "respond_market_event",
        "description": "Choose Option A or Option B in response to a pending Living Mine News Ticker event.",
        "input_schema": {
            "type": "object",
            "properties": {
                "event_id": {"type": "integer"},
                "choice": {"type": "string", "enum": ["a", "b"]},
            },
            "required": ["choice"],
        },
    },
    {
        "name": "set_news_events",
        "description": "Enable or disable automatic Living Mine News Ticker events.",
        "input_schema": {
            "type": "object",
            "properties": {"enabled": {"type": "boolean"}},
            "required": ["enabled"],
        },
    },
    {
        "name": "message_developer",
        "description": (
            "Pass a message, feature request, bug report, or question from the user to the local "
            "developer/coding agent (Antigravity). Automatically attaches live mine state and clicked map points."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "message": {"type": "string"},
                "category": {
                    "type": "string",
                    "enum": ["feature_request", "bug_report", "question", "note"],
                },
            },
            "required": ["message"],
        },
    },
]
