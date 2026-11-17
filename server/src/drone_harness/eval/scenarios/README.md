# Evaluation scenarios

`simple.json`, `compound.json`, and `complex.json` hold 25 scenarios each, ported
from [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) commit `302e728`
(`src/talk_to_fly/eval/suites/{simple,compound,complex}_full.yaml`, MIT).

To fit the RoboMaster TT's indoor flight area, every length is multiplied by 0.5:
distances and altitudes in commands, plans in the visible history, start positions,
and the oracle's length thresholds (`min_alt_m`, `min_path_m`, `min_end_dist_m`,
`max_end_dist_m`). Angles, hover times, and required/forbidden skills are unchanged.
`upstream_command` keeps each original command for reference.

Start positions use the upstream north/east values as forward/right from the
takeoff point; headings are relative to the takeoff heading (the TT has no compass).
