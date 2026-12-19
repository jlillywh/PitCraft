"""Tests for investor equity budget, infrastructure CAPEX, live cash balance, cashflow history, and UI."""
import json
import shutil
import subprocess
from pathlib import Path

import django
import pytest

import mine.world as mw
from mine import save as save_mod, tools
from mine.commands import run_command
from mine.config import load_config, merged
from mine.world import World

ROOT = Path(__file__).resolve().parent.parent
APP_JS = ROOT / "web" / "static" / "web" / "js" / "app.js"
APP_CSS = ROOT / "web" / "static" / "web" / "css" / "app.css"


@pytest.fixture
def bare_client(monkeypatch):
    django.setup()
    from django.test import Client

    world = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    monkeypatch.setattr(mw, "_world", world)
    return Client(enforce_csrf_checks=False), world


def test_investor_budget_drilling_capex_and_cash_balance_identity():
    cfg = merged(load_config(), {"scenario": {"start": "bare"}})
    w = World(cfg)
    ec = cfg["economics"]

    # Starts funded at investor_budget_usd ($25M) with zero spend and 1 initial cashflow point
    e0 = w.sim.economics()
    assert e0["investor_budget_usd"] == pytest.approx(ec["investor_budget_usd"])
    assert e0["cash_balance_usd"] == pytest.approx(ec["investor_budget_usd"])
    assert e0["capex_usd"] == pytest.approx(0.0)
    assert e0["project_cashflow_usd"] == pytest.approx(0.0)
    assert len(w.sim.cashflow_history) == 1

    # Drill 2 holes of 50 m -> $12,000 drilling spend
    assert tools.drill(w, x=180.0, y=180.0, depth_m=50.0)["ok"]
    assert tools.drill(w, x=220.0, y=180.0, depth_m=50.0)["ok"]
    e1 = w.sim.economics()
    assert e1["drilled_metres"] == pytest.approx(100.0)
    assert e1["drilling_cost_usd"] == pytest.approx(100.0 * ec["drilling_cost_usd_m"])
    assert e1["cash_balance_usd"] == pytest.approx(e1["investor_budget_usd"] - e1["drilling_cost_usd"])

    # Build a 4,000 t/d CIL plant ($6M), 100x80 TSF ($360k), 80x80 PAF dump ($160k), and 200 m road ($50k)
    assert tools.propose_plant(w, x=200.0, y=310.0, width=60.0, length=40.0, throughput_tpd=4000.0, route="cil")["ok"]
    r_pl = tools.confirm_build(w)
    assert r_pl["ok"] and r_pl["capex_usd"] == pytest.approx(4000.0 * ec["plant_capex_usd_per_tpd"])

    assert tools.propose_tsf(w, x=20.0, y=280.0, width=100.0, length=80.0)["ok"]
    r_tsf = tools.confirm_build(w)
    assert r_tsf["ok"] and r_tsf["capex_usd"] == pytest.approx(100.0 * 80.0 * ec["tsf_capex_usd_m2"])

    assert tools.propose_paf_dump(w, x=380.0, y=280.0, width=80.0, length=80.0)["ok"]
    r_paf = tools.confirm_build(w)
    assert r_paf["ok"] and r_paf["capex_usd"] == pytest.approx(80.0 * 80.0 * ec["paf_dump_capex_usd_m2"])

    assert tools.propose_haul_road(w, [[100.0, 100.0], [300.0, 100.0]])["ok"]
    r_rd = tools.confirm_build(w)
    assert r_rd["ok"] and r_rd["capex_usd"] == pytest.approx(200.0 * ec["road_capex_usd_m"])

    e2 = w.sim.economics()
    expected_capex = r_pl["capex_usd"] + r_tsf["capex_usd"] + r_paf["capex_usd"] + r_rd["capex_usd"]
    assert e2["capex_usd"] == pytest.approx(expected_capex, abs=0.05)
    assert e2["project_cashflow_usd"] == pytest.approx(
        e2["revenue_usd"] - e2["total_cost_usd"] - e2["capex_usd"], abs=0.05
    )
    assert e2["cash_balance_usd"] == pytest.approx(
        e2["investor_budget_usd"] + e2["project_cashflow_usd"], abs=0.05
    )
    assert len(w.sim.cashflow_history) >= 5


def test_budget_and_invest_commands_tools_and_save_roundtrip(tmp_path):
    w = World(merged(load_config(), {"scenario": {"start": "bare"}}))

    # Set budget via typed command and raise capital via invest command
    r1 = run_command(w, "budget 10000000")
    assert "$10,000,000" in r1
    assert w.sim.investor_budget_usd == pytest.approx(10000000.0)

    r2 = run_command(w, "invest 5000000")
    assert "$15,000,000" in r2
    assert w.sim.investor_budget_usd == pytest.approx(15000000.0)

    # Validation errors rejected
    assert tools.set_budget(w, -100.0, add=False)["ok"] is False
    assert tools.set_budget(w, 0.0, add=True)["ok"] is False

    # Drill and verify save/load preserves investor_budget_usd and cashflow_history
    assert tools.drill(w, x=150.0, y=150.0, depth_m=50.0)["ok"]
    hist_len = len(w.sim.cashflow_history)
    before_cash = w.sim.economics()["cash_balance_usd"]

    save_mod.save_project(w, "budget_test", saves_dir=tmp_path)
    w2 = World(merged(load_config(), {"scenario": {"start": "bare"}}))
    save_mod.load_project(w2, "budget_test", saves_dir=tmp_path)

    assert w2.sim.investor_budget_usd == pytest.approx(15000000.0)
    assert len(w2.sim.cashflow_history) == hist_len
    assert w2.sim.economics()["cash_balance_usd"] == pytest.approx(before_cash, abs=0.01)


def test_browser_budget_and_cashflow_ui(bare_client):
    c, _ = bare_client
    html = c.get("/").content.decode("utf-8")
    for elem_id in (
        "finance-box",
        "s-cash-balance",
        "s-budget-bar",
        "inp-budget-m",
        "btn-budget-set",
        "btn-invest-5m",
        "cashflow-chart",
        "s-budget",
        "s-drill-cost",
        "s-capex",
        "s-project-cf",
        "s-mine-haul-cost",
        "s-blast-mill-cost",
    ):
        assert f'id="{elem_id}"' in html

    # Verify /api/state exposes budget, CAPEX, cash balance, and cashflow_history
    st = c.get("/api/state").json()["stats"]
    assert st["investor_budget_usd"] == pytest.approx(25000000.0)
    assert st["cash_balance_usd"] == pytest.approx(25000000.0)
    assert isinstance(st["cashflow_history"], list) and len(st["cashflow_history"]) >= 1

    # Invoke set_budget via /api/tool
    resp = c.post(
        "/api/tool",
        json.dumps({"name": "set_budget", "args": {"amount_usd": 30000000, "add": False}}),
        content_type="application/json",
    )
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    assert c.get("/api/state").json()["stats"]["investor_budget_usd"] == pytest.approx(30000000.0)

    css = APP_CSS.read_text(encoding="utf-8")
    assert "#finance-box" in css
    assert "#cashflow-chart" in css

    js = APP_JS.read_text(encoding="utf-8")
    assert "renderCashflowChart" in js
    assert "set_budget" in js

    node = shutil.which("node")
    if node is not None:
        proc = subprocess.run(
            [node, "--input-type=module", "--check"],
            stdin=APP_JS.open("rb"),
            capture_output=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
