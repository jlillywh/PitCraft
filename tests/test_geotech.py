"""Tests for geotechnical pit wall slope stability (Culmann / Mohr-Coulomb) and stepped bench terraces."""
import shutil
import subprocess
from pathlib import Path

import django
import pytest

import mine.world as mw
from mine import tools
from mine.config import load_config, merged
from mine.geotech import evaluate_pit_stability, overall_slope_angle_deg
from mine.world import World

ROOT = Path(__file__).resolve().parent.parent
APP_JS = ROOT / "web" / "static" / "web" / "js" / "app.js"


@pytest.fixture
def bare_client(monkeypatch):
    django.setup()
    from django.test import Client

    world = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    monkeypatch.setattr(mw, "_world", world)
    return Client(enforce_csrf_checks=False), world


def test_stepped_wall_is_safe_and_vertical_cliff_is_unstable():
    # Default stepped walls: 5 m bench, 70 deg batter, 4 m catch berm -> 40.7 deg overall slope
    osa = overall_slope_angle_deg(5.0, 70.0, 4.0)
    assert osa == pytest.approx(40.7, abs=0.2)

    safe = evaluate_pit_stability(
        depth_m=20.0,
        bench_height_m=5.0,
        batter_angle_deg=70.0,
        berm_width_m=4.0,
        dewatering_on=True,
    )
    assert safe["stability_status"] == "safe"
    assert safe["wall_fos"] >= 1.30

    # Vertical 20 m cliff (90 deg batter, 0 m berm) is unstable (< 1.10)
    cliff = evaluate_pit_stability(
        depth_m=20.0,
        bench_height_m=5.0,
        batter_angle_deg=90.0,
        berm_width_m=0.0,
        dewatering_on=True,
    )
    assert cliff["overall_slope_deg"] == pytest.approx(90.0)
    assert cliff["stability_status"] == "unstable"
    assert cliff["wall_fos"] < 1.10

    # Turning off dewatering raises pore pressure ru and lowers wall FoS
    wet = evaluate_pit_stability(
        depth_m=30.0,
        bench_height_m=5.0,
        batter_angle_deg=70.0,
        berm_width_m=4.0,
        dewatering_on=False,
        pit_water_m3=12000.0,
    )
    dry = evaluate_pit_stability(
        depth_m=30.0,
        bench_height_m=5.0,
        batter_angle_deg=70.0,
        berm_width_m=4.0,
        dewatering_on=True,
        pit_water_m3=0.0,
    )
    assert wet["pore_pressure_ru"] > dry["pore_pressure_ru"]
    assert wet["wall_fos"] < dry["wall_fos"]


def test_propose_pit_reports_geotech_and_blast_strip_enforces_prestrip():
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))

    # Steep unsafe pit warns clearly
    r_bad = tools.propose_pit(w, x=80, y=120, width=80, length=80, depth=25, batter_angle_deg=90, berm_width_m=0)
    assert r_bad["ok"] is True
    assert r_bad["proposal"]["geotech"]["stability_status"] == "unstable"
    assert "warning" in r_bad["message"].lower()

    # Default stepped pit is SAFE and exports bench geometry + wall FoS in stats & layout
    r_ok = tools.propose_pit(w, x=80, y=120, width=100, length=80, depth=20)
    assert r_ok["ok"] is True
    assert r_ok["proposal"]["geotech"]["stability_status"] == "safe"
    assert tools.confirm_build(w)["ok"] is True

    st = w.sim.stats()
    assert st["wall_fos"] >= 1.30
    assert st["stability_status"] == "safe"
    assert st["overall_slope_deg"] == pytest.approx(40.7, abs=0.2)

    pit_dict = w.sim.layout()["pits"][0]
    assert pit_dict["setback_m"] > 5.0
    assert pit_dict["n_benches"] == 4

    # blast_strip also blocks blasting when require_prestrip=True before topsoil is stripped
    r_strip = tools.blast_strip(w, pit_id=1, x=90, y=130, width=40, length=40, require_prestrip=True)
    assert r_strip["ok"] is False
    assert "topsoil" in r_strip["message"].lower()


def test_browser_geotech_hud_and_js_syntax(bare_client):
    c, _ = bare_client
    html = c.get("/").content.decode("utf-8")
    for elem_id in ("pit-slope-preview", "s-pit-slope", "s-pit-fos"):
        assert f'id="{elem_id}"' in html

    js = APP_JS.read_text(encoding="utf-8")
    for token in ("updatePitSlopePreview", "s-pit-fos", "setback_m", "require_prestrip: true"):
        assert token in js

    node = shutil.which("node")
    if node is not None:
        proc = subprocess.run(
            [node, "--input-type=module", "--check"],
            stdin=APP_JS.open("rb"),
            capture_output=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
