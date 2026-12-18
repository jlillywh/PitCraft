# Questions for you

Answer when convenient (batch). Until then the default in brackets is used.

## Open
1. **Units and currency.** Metric throughout, gold in troy ounces, money in USD? [Yes: metric, oz, USD]
2. **Shift pattern.** Should the mine run 24/7, or two 12 h shifts with shift change, meal breaks and an availability/utilisation factor on equipment? [24/7 with no losses until Phase 5, then simple availability factors]
3. **Phase 2 agent model and key.** OK to read `ANTHROPIC_API_KEY` from the environment and use the latest Claude model? Any monthly spend cap you want built in? [env var, no cap, show token use in the console]
4. **Agent autonomy.** When you say "build a pit here", should the agent build at once, or show a preview footprint and wait for "OK"? [show a preview, then build on confirmation]
5. **Water balance detail (Phase 6).** Do you want a daily time step with climate inputs (rainfall, evaporation) from a file, or constant average rates? Is there a model structure you use at work (e.g. GoldSim-style nodes and links) you'd like the water side to mirror? [daily step, constant rates first]
6. **Real DEM (Phase 7).** Do you have a specific site or DEM you want to load (a GeoTIFF, its CRS and resolution)? [a public 1 m lidar tile chosen later]

## Answered
- **Public repo and license?** Public on GitHub (jlillywh/PitCraft), MIT license. (2026-12-17)
- **Tests on GitHub?** Yes, GitHub Actions runs pytest on every push; the owner's own checks live in `tests/test_my_checks.py`. (2026-12-17)
