"""Stage V57: Blueprint 2D->3D Stage 5 visuals geometry contract & Three.js GPU hygiene gate."""
from __future__ import annotations

from pathlib import Path

from mine import tools
from mine.world import World

ROOT = Path(__file__).resolve().parents[2]
APP_JS = ROOT / "web" / "static" / "web" / "js" / "app.js"
EQUIPMENT_MESHES_JS = ROOT / "web" / "static" / "web" / "js" / "equipment_meshes.js"


def test_v57_threejs_gpu_hygiene_and_shared_material_protection():
    js = APP_JS.read_text(encoding="utf-8")
    all_js = js + "\n" + EQUIPMENT_MESHES_JS.read_text(encoding="utf-8")
    # Shared module materials must be tagged and skipped by removeGroup()
    assert "BEACON_MAT.userData.shared = true;" in all_js
    assert "HEADLIGHT_MAT.userData.shared = true;" in all_js
    assert "DUST_PUFF_MAT.userData.shared = true;" in all_js
    assert "!o.material.userData?.shared" in js
    assert "!m.userData?.shared" in js

    # Construction wireframe must dispose its temporary BoxGeometry immediately (zero GPU leak)
    assert "new THREE.EdgesGeometry(new THREE.BoxGeometry(" not in js
    assert "scBoxGeo.dispose();" in js

    # Progressive linear construction visual (solid amber built prefix + moving rig marker)
    assert "const solidGeo = new THREE.BufferGeometry().setFromPoints(builtPts);" in js
    assert "rigBody.rotation.y = headAng;" in js


def test_v57_all_stage5_expansions_emit_valid_3d_overlay_geometry():
    w = World()
    # Build baseline facilities directly so we can draft every Stage 5 expansion kind
    for fn, kw in [
        (tools.propose_pit, dict(x=155.0, y=150.0, width=80.0, length=70.0, depth=20.0)),
        (tools.propose_dump, dict(x=320.0, y=220.0, width=80.0, length=70.0, lift_height=10.0)),
        (tools.propose_plant, dict(x=200.0, y=280.0, width=70.0, length=45.0, route="cil", throughput_tpd=4000.0)),
        (tools.propose_tsf, dict(x=45.0, y=260.0, width=105.0, length=90.0, dam_height_m=15.0)),
        (tools.propose_haul_road, dict(points=[[240.0, 185.0], [315.0, 255.0]])),
        (tools.propose_water_pond, dict(x=215.0, y=40.0, width=55.0, length=48.0, kind="contact_pond", depth_m=4.0)),
        (tools.propose_water_pipe, dict(points=[[200.0, 150.0], [238.0, 88.0]])),
    ]:
        assert fn(w, **kw)["ok"] is True
        assert tools.confirm_build(w)["ok"] is True

    # Draft rect-based Stage 5 expansions -> every task MUST carry a 4-float geometry.rect
    rect_drafts = [
        tools.draft_blueprint_expansion(w, kind="pit_pushback", target_id=1, direction="south", expand_m=15.0, approve_now=False),
        tools.draft_blueprint_expansion(w, kind="dump_extension", target_id=1, direction="east", expand_m=15.0, approve_now=False),
        tools.draft_blueprint_expansion(w, kind="tsf_raise", target_id=1, raise_m=3.0, approve_now=False),
        tools.draft_blueprint_expansion(w, kind="plant_expansion", target_id=1, add_tpd=2000.0, approve_now=False),
    ]
    for r in rect_drafts:
        assert r["ok"] is True, r
        geom = r["task"]["geometry"]
        assert isinstance(geom.get("rect"), list) and len(geom["rect"]) == 4

    # Draft polyline-based Stage 5 reroutes -> every task MUST carry >= 2 geometry.points
    r_road = tools.reroute_haul_road(w, road_id=1, points=[[240.0, 185.0], [280.0, 195.0], [315.0, 255.0]], staged_blueprint=True)
    r_pipe = tools.reroute_water_pipe(w, pipe_id=1, points=[[200.0, 150.0], [218.0, 118.0], [238.0, 88.0]], staged_blueprint=True)
    for r in (r_road, r_pipe):
        assert r["ok"] is True, r
        geom = r["task"]["geometry"]
        assert isinstance(geom.get("points"), list) and len(geom["points"]) >= 2
