# Questions for you

Answer when convenient (batch). Until then the default in brackets is used.

## Open
1. **Units and currency.** Metric throughout, gold in troy ounces, money in USD? [Yes: metric, oz, USD]
2. **Shift pattern.** Should the mine run 24/7, or two 12 h shifts with shift change, meal breaks and an availability/utilisation factor on equipment? [24/7 with no losses until Phase 5, then simple availability factors]
3. **Phase 2 agent model and key.** OK to read `ANTHROPIC_API_KEY` from the environment and use the latest Claude model? Any monthly spend cap you want built in? [env var, no cap, show token use in the console]
4. **Agent autonomy.** When you say "build a pit here", should the agent build at once, or show a preview footprint and wait for "OK"? [show a preview, then build on confirmation]
5. **Water balance detail (Phase 6).** Do you want a daily time step with climate inputs (rainfall, evaporation) from a file, or constant average rates? Is there a model structure you use at work (e.g. GoldSim-style nodes and links) you'd like the water side to mirror? [daily step, constant rates first]
6. **Real DEM (Phase 7).** Do you have a specific site or DEM you want to load (a GeoTIFF, its CRS and resolution)? [a public 1 m lidar tile chosen later]
7. **Climate time series & water balance depth (Phase 6 follow-up).** Phase 6 uses constant average daily rainfall (`2.5 mm/day`) and evaporation (`4.5 mm/day`). Would you like CSV daily climate time-series upload (e.g. seasonal wet/dry years, storm surge events, runoff coefficients) and a GoldSim-style node/link water diagram next? [constant rates kept for now]
8. **Equipment availability & capex (Phase 5 follow-up).** Phase 5 currently tracks operating costs (mining, haul, blasting, processing, drilling, G&A) at 24/7 availability. Would you like initial capital costs (plant/TSF/fleet capex, NPV/IRR) and shift availability/utilisation factors added? [opex-only 24/7 kept for now]
9. **Grade-dependent surface haul speed (Phase 7 follow-up).** On the Valley DEM, surface haul roads drape over slopes visually, while flat road speeds (`20`/`35 km/h`) are still used outside the pit (in-pit ramps already use `10`/`20 km/h`). Want rimpull/grade-limited surface truck speeds along sloped DEM road segments? [flat surface speeds kept for now]
10. **Pushing commits to GitHub.** There are now local commits covering Phase 3 tasks 3–5 through Phase 7 task 3 ready on `main`. Should I push them to `origin/main` or would you like to review/try them locally first? [wait for your OK before pushing]

## Answered
- **Public repo and license?** Public on GitHub (jlillywh/PitCraft), MIT license. (2026-12-17)
- **Tests on GitHub?** Yes, GitHub Actions runs pytest on every push; the owner's own checks live in `tests/test_my_checks.py`. (2026-12-17)
