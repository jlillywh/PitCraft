"""HTTP endpoints. All mine logic lives in the mine package; these are thin."""
import json

from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from mine.commands import run_command
from mine.world import get_world


@ensure_csrf_cookie
def index(request):
    return render(request, "web/index.html")


@require_GET
def api_state(request):
    """Full scene: terrain grid, layout, trucks, stats."""
    return JsonResponse(get_world().full_state())


@require_POST
def api_tick(request):
    """Advance by real elapsed seconds (scaled by speed) and return changes."""
    try:
        body = json.loads(request.body or b"{}")
        real_dt = float(body.get("real_dt", 0.0))
    except (ValueError, TypeError):
        return HttpResponseBadRequest("real_dt must be a number")
    return JsonResponse(get_world().tick(real_dt))


@require_POST
def api_command(request):
    try:
        text = str(json.loads(request.body or b"{}").get("text", ""))
    except ValueError:
        return HttpResponseBadRequest("bad JSON")
    world = get_world()
    before = world.scenario
    reply = run_command(world, text)
    return JsonResponse({"reply": reply, "reset": world.scenario != before})
