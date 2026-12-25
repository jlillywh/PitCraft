"""HTTP endpoints. All mine logic lives in the mine package; these are thin."""
import json
import math
from pathlib import Path

from django.http import HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from mine import agent, inbox, save as save_mod, tools
from mine.commands import run_command
from mine.world import get_world

_STATIC_DIR = Path(__file__).resolve().parent / "static" / "web"


def _asset_version() -> str:
    mtimes = []
    for rel in ("css/app.css", "js/app.js"):
        p = _STATIC_DIR / rel
        if p.exists():
            mtimes.append(str(int(p.stat().st_mtime)))
    return "-".join(mtimes) or "1"


@ensure_csrf_cookie
def index(request):
    return render(request, "web/index.html", {"asset_v": _asset_version()})


@require_GET
def api_state(request):
    """Full scene: terrain grid, layout, trucks, stats."""
    world = get_world()
    data = world.full_state()
    data["agent"] = agent.agent_status(world)
    return JsonResponse(data)


@require_GET
def api_orebody(request):
    """Subsurface 3D orebody grid (drillhole IDW by default, or true deposit spoiler)."""
    source = request.GET.get("source", "drilled")
    raw_cutoff = request.GET.get("cutoff")
    cutoff = None
    if raw_cutoff not in (None, ""):
        try:
            cutoff = float(raw_cutoff)
            if not math.isfinite(cutoff):
                raise ValueError("non-finite")
        except ValueError:
            return HttpResponseBadRequest("cutoff must be a finite number")
    include_mined = str(request.GET.get("include_mined", "0")).lower() in ("1", "true", "yes")
    try:
        payload = get_world().orebody(source=source, cutoff=cutoff, include_mined=include_mined)
    except ValueError as e:
        return HttpResponseBadRequest(str(e))
    return JsonResponse(payload)


@require_POST
def api_tick(request):
    """Advance by real elapsed seconds (scaled by speed) and return changes."""
    try:
        body = json.loads(request.body or b"{}")
        if not isinstance(body, dict):
            return HttpResponseBadRequest("bad JSON")
        raw_dt = body.get("real_dt", 0.0)
        if isinstance(raw_dt, bool):
            return HttpResponseBadRequest("real_dt must be a number")
        real_dt = float(raw_dt)
        if not math.isfinite(real_dt):
            return HttpResponseBadRequest("real_dt must be a finite number")
    except (ValueError, TypeError):
        return HttpResponseBadRequest("real_dt must be a number")
    return JsonResponse(get_world().tick(real_dt))


@require_POST
def api_command(request):
    try:
        body = json.loads(request.body or b"{}")
        if not isinstance(body, dict):
            return HttpResponseBadRequest("bad JSON")
        text = str(body.get("text", ""))
    except ValueError:
        return HttpResponseBadRequest("bad JSON")
    world = get_world()
    before = world.scenario
    reply = run_command(world, text)
    return JsonResponse({
        "reply": reply,
        "reset": world.scenario != before,
        "sim_time_s": round(float(world.sim.env.now), 2),
    })


@require_POST
def api_say(request):
    """Try run_command first; send unknown text to mine.agent.run_agent."""
    try:
        body = json.loads(request.body or b"{}")
        if not isinstance(body, dict):
            return HttpResponseBadRequest("bad JSON")
        text = str(body.get("text", ""))
    except ValueError:
        return HttpResponseBadRequest("bad JSON")
    world = get_world()
    before = world.scenario
    reply = run_command(world, text)
    if reply.startswith("Unknown command"):
        res = agent.run_agent(world, text)
        return JsonResponse(
            {
                "reply": res.get("reply", ""),
                "source": "agent",
                "reset": world.scenario != before,
                "sim_time_s": round(float(world.sim.env.now), 2),
                "tool_calls": res.get("tool_calls", []),
                "usage": res.get("usage"),
            }
        )
    return JsonResponse(
        {
            "reply": reply,
            "source": "command",
            "reset": world.scenario != before,
            "sim_time_s": round(float(world.sim.env.now), 2),
        }
    )


@require_POST
def api_click(request):
    try:
        body = json.loads(request.body or b"{}")
        if not isinstance(body, dict) or "x" not in body or "y" not in body:
            return HttpResponseBadRequest("x and y are required")
        raw_x, raw_y = body["x"], body["y"]
        if isinstance(raw_x, bool) or isinstance(raw_y, bool):
            return HttpResponseBadRequest("x and y must be numbers")
        x, y = float(raw_x), float(raw_y)
        if not (math.isfinite(x) and math.isfinite(y)):
            return HttpResponseBadRequest("x and y must be finite numbers")
    except (ValueError, TypeError):
        return HttpResponseBadRequest("x and y must be numbers")
    try:
        clicks = get_world().add_click(x, y)
    except ValueError as e:
        return HttpResponseBadRequest(str(e))
    return JsonResponse({"clicks": clicks})


@require_POST
def api_clicks_clear(request):
    clicks = get_world().clear_clicks()
    return JsonResponse({"clicks": clicks})


@require_POST
def api_tool(request):
    """Invoke a named tool from mine.tools with structured JSON arguments."""
    try:
        body = json.loads(request.body or b"{}")
        if not isinstance(body, dict):
            return HttpResponseBadRequest("bad JSON")
        name = body.get("name")
        args = body.get("args", {})
    except ValueError:
        return HttpResponseBadRequest("bad JSON")
    if not isinstance(name, str) or name not in tools.TOOLS:
        return JsonResponse(
            {
                "ok": False,
                "error": (
                    f"Unknown tool {name!r} — the PitCraft server is running older code than the page. "
                    "Restart PitCraft and reload the browser."
                ),
            },
            status=400,
        )
    if not isinstance(args, dict):
        return HttpResponseBadRequest("args must be a JSON object")

    world = get_world()
    before = world.scenario
    fn = tools.TOOLS[name]
    try:
        res = fn(world, **args)
    except TypeError as e:
        return HttpResponseBadRequest(f"Bad arguments for {name}: {e}")
    return JsonResponse(
        {
            "ok": bool(res.get("ok", False)),
            "reply": str(res.get("message", "")),
            "result": res,
            "reset": world.scenario != before,
            "sim_time_s": round(float(world.sim.env.now), 2),
        }
    )


@require_GET
def api_saves(request):
    """List saved mine projects."""
    return JsonResponse({"saves": save_mod.list_projects()})


@require_POST
def api_save(request):
    """Save the current mine project under the given name."""
    try:
        body = json.loads(request.body or b"{}")
        if not isinstance(body, dict):
            return HttpResponseBadRequest("bad JSON")
        name = str(body.get("name", "project")).strip() or "project"
    except ValueError:
        return HttpResponseBadRequest("bad JSON")
    try:
        info = save_mod.save_project(get_world(), name)
    except ValueError as e:
        return HttpResponseBadRequest(str(e))
    kb = info["size_bytes"] / 1024.0
    return JsonResponse(
        {
            "ok": True,
            "name": info["name"],
            "reply": f"Saved project '{info['name']}' ({kb:.1f} KB).",
            "saves": save_mod.list_projects(),
        }
    )


@require_POST
def api_load(request):
    """Load a saved mine project into the running world."""
    try:
        body = json.loads(request.body or b"{}")
        if not isinstance(body, dict) or not body.get("name"):
            return HttpResponseBadRequest("name is required")
        name = str(body["name"])
    except ValueError:
        return HttpResponseBadRequest("bad JSON")
    try:
        info = save_mod.load_project(get_world(), name)
    except (ValueError, FileNotFoundError) as e:
        return HttpResponseBadRequest(str(e))
    h = info["sim_time_s"] / 3600.0
    return JsonResponse(
        {
            "ok": True,
            "name": info["name"],
            "reply": f"Loaded project '{info['name']}' (t = {h:.2f} h, paused).",
            "reset": True,
        }
    )


@require_GET
def api_inbox(request):
    """List local developer inbox messages relayed by the embedded agent."""
    unread_only = str(request.GET.get("unread", "0")).lower() in ("1", "true", "yes")
    return JsonResponse({"messages": inbox.list_messages(unread_only=unread_only)})


@require_POST
def api_inbox_ack(request):
    """Mark local developer inbox messages as read."""
    try:
        body = json.loads(request.body or b"{}")
        up_to_id = int(body["up_to_id"]) if isinstance(body, dict) and body.get("up_to_id") is not None else None
    except (ValueError, TypeError):
        return HttpResponseBadRequest("bad JSON")
    count = inbox.mark_all_read(up_to_id=up_to_id)
    return JsonResponse({"ok": True, "marked_read": count})


_DEM_MAX_BYTES = 20 * 1024 * 1024
_DEM_ALLOWED_EXTS = {".asc", ".npy", ".npz", ".tif", ".tiff"}


def _validate_dem_magic(ext: str, head: bytes) -> str | None:
    """Validate uploaded DEM file header magic bytes (WEB_APP_STANDARDS.md)."""
    if ext == ".npy":
        if not head.startswith(b"\x93NUMPY"):
            return "File does not have a valid NumPy (.npy) header."
    elif ext == ".npz":
        if not head.startswith(b"PK\x03\x04"):
            return "File does not have a valid NumPy archive (.npz) header."
    elif ext in (".tif", ".tiff"):
        if not (head.startswith(b"II*\x00") or head.startswith(b"MM\x00*") or head.startswith(b"II+\x00") or head.startswith(b"MM\x00+")):
            return "File does not have a valid GeoTIFF (.tif/.tiff) header."
    elif ext == ".asc":
        try:
            txt = head.decode("utf-8", errors="strict").lower()
        except UnicodeDecodeError:
            return "ASCII Grid (.asc) must be valid UTF-8 text."
        if "ncols" not in txt and "nrows" not in txt:
            return "ASCII Grid (.asc) missing required ncols/nrows header."
    return None


@require_POST
def api_dem_upload(request):
    """Phase 13D: Upload a custom DEM (.asc, .npy, .npz, .tif/.tiff) with strict validation."""
    import secrets
    import tempfile
    from pathlib import Path

    up = request.FILES.get("file")
    if up is None:
        return HttpResponseBadRequest("No DEM file uploaded (expected form field 'file').")
    if up.size <= 0 or up.size > _DEM_MAX_BYTES:
        return HttpResponseBadRequest(f"DEM file size must be between 1 byte and {_DEM_MAX_BYTES // (1024 * 1024)} MB.")
    orig_name = Path(str(up.name or "")).name
    ext = Path(orig_name).suffix.lower()
    if ext not in _DEM_ALLOWED_EXTS:
        return HttpResponseBadRequest(f"Unsupported DEM extension {ext!r}. Allowed: .asc, .npy, .npz, .tif, .tiff.")

    raw = up.read()
    magic_err = _validate_dem_magic(ext, raw[:512])
    if magic_err:
        return HttpResponseBadRequest(magic_err)

    upload_dir = Path(tempfile.gettempdir()) / "pitcraft_dems"
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / f"dem_{secrets.token_hex(12)}{ext}"
    dest.write_bytes(raw)
    try:
        world = get_world()
        world.reset({"terrain": {"mode": "dem", "dem_path": str(dest)}})
        t = world.sim.terrain
        z_min = float(t.heights.min())
        z_max = float(t.heights.max())
    except ValueError as e:
        dest.unlink(missing_ok=True)
        return HttpResponseBadRequest(str(e))
    return JsonResponse(
        {
            "ok": True,
            "reply": f"Loaded custom DEM ({ext}, relief {z_min:.1f}–{z_max:.1f} m).",
            "relief_m": round(z_max - z_min, 2),
            "z_min_m": round(z_min, 2),
            "z_max_m": round(z_max, 2),
            "reset": True,
        }
    )


@require_GET
def api_export_water_csv(request):
    """Phase 13E: Download closed site water balance, TSF/pond states & seasonal climate as CSV."""
    from mine.water import export_water_balance_csv

    world = get_world()
    with world.lock:
        csv_text = export_water_balance_csv(world.sim)
    resp = HttpResponse(csv_text, content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="pitcraft_water_balance.csv"'
    return resp


@require_GET
def api_export_economics_csv(request):
    """Download closed mass balance, production, CAPEX/OPEX, NPV/IRR & Scope 1/2 carbon as CSV."""
    from mine.plant import export_economics_csv

    world = get_world()
    with world.lock:
        csv_text = export_economics_csv(world.sim)
    resp = HttpResponse(csv_text, content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="pitcraft_economics_production.csv"'
    return resp


@require_GET
def api_export_report_md(request):
    """Download a self-contained 3-pillar Mine Engineering Report in Markdown."""
    from mine.report import build_engineering_report_md

    md_text = build_engineering_report_md(get_world())
    resp = HttpResponse(md_text, content_type="text/markdown; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="pitcraft_engineering_report.md"'
    return resp


@require_GET
def api_export_timeseries_csv(request):
    """Download chronological mine-life cashflow, production & TSF freeboard time-series CSV."""
    from mine.report import export_timeseries_csv

    world = get_world()
    with world.lock:
        csv_text = export_timeseries_csv(world.sim)
    resp = HttpResponse(csv_text, content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="pitcraft_timeseries.csv"'
    return resp


@require_GET
def api_export_bundle_zip(request):
    """Download all 4 engineering exports (report + water/economics/timeseries CSVs) as one ZIP."""
    from mine.report import export_engineering_bundle_zip

    raw = export_engineering_bundle_zip(get_world())
    resp = HttpResponse(raw, content_type="application/zip")
    resp["Content-Disposition"] = 'attachment; filename="pitcraft_engineering_bundle.zip"'
    return resp


@require_GET
def api_export_student_lab_md(request):
    """V89: Download a 1-page classroom Student Lab Worksheet in Markdown."""
    from mine.report import build_student_lab_worksheet_md

    md_text = build_student_lab_worksheet_md(get_world())
    resp = HttpResponse(md_text, content_type="text/markdown; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="pitcraft_student_lab.md"'
    return resp


@require_GET
def api_cross_section(request):
    """V96: Return a 2D elevation & geology bench cross-section profile along (x0, y0) -> (x1, y1)."""
    world = get_world()
    with world.lock:
        t = world.sim.terrain
        q = request.GET
        if all(k in q for k in ("x0", "y0", "x1", "y1")):
            try:
                x0, y0 = float(q["x0"]), float(q["y0"])
                x1, y1 = float(q["x1"]), float(q["y1"])
            except ValueError:
                return HttpResponseBadRequest("Coordinates x0, y0, x1, y1 must be numeric.")
        else:
            axis = str(q.get("axis", "ew")).lower()
            pit = world.sim.pit or (next(iter(world.layout.pits.values())) if world.layout.pits else None)
            w_m = t.nx * t.cell
            l_m = t.ny * t.cell
            if pit is not None:
                px, py, pw, pl = pit.rect
                if axis == "ns":
                    x0 = x1 = px + pw * 0.5
                    y0 = max(0.0, py - 25.0)
                    y1 = min(l_m, py + pl + 25.0)
                else:
                    y0 = y1 = py + pl * 0.5
                    x0 = max(0.0, px - 25.0)
                    x1 = min(w_m, px + pw + 25.0)
            else:
                x0, y0, x1, y1 = 0.0, l_m * 0.5, w_m, l_m * 0.5
        samples = int(q.get("samples", "80")) if str(q.get("samples", "80")).isdigit() else 80
        prof = t.sample_profile(
            x0, y0, x1, y1,
            samples=samples,
            block_model=world.sim.block_model,
            cutoff_gt=world.sim.cutoff_grade_gt,
        )
    return JsonResponse(prof)
