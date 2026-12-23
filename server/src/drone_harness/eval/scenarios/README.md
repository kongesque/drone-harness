# Evaluation scenarios

`simple.json`, `compound.json`, and `complex.json` hold 25 scenarios each, ported
from [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) commit `302e728`
(`src/talk_to_fly/eval/suites/{simple,compound,complex}_full.yaml`, MIT).

To fit the RoboMaster TT's indoor flight area, every length is multiplied by 0.5:
distances and altitudes in commands, plans in the visible history, start positions,
and the oracle's length thresholds (`min_alt_m`, `min_path_m`, `min_end_dist_m`,
`max_end_dist_m`). Angles, hover times, and required/forbidden skills are unchanged.
`upstream_command` keeps each original command for reference.

`reference_plans` (added here, not upstream) lists the correct plan(s) for each
scenario, used by the strict path check in `../strict.py`. Where a command names no
turn direction ("rotate 180 degrees") or the TT's missing compass makes "remaining
sides" ambiguous (`complex_06`, `complex_07`), every reasonable reading is listed.

`full/` holds the same 75 scenarios at the upstream lengths (`length_scale` 1.0):
commands, oracle, start states, and visible history are copied unchanged from the
upstream YAML, and `reference_plans` are the TT references with every length × 2.
`load_scenarios(suite="full")` loads it, and
`python -m drone_harness.eval regrade` uses it for a run that was flown with it.

Start positions use the upstream north/east values as forward/right from the
takeoff point; headings are relative to the takeoff heading (the TT has no compass).
