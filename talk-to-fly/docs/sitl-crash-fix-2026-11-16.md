# Native SITL crash and recovery fix

## Cause

The benchmark stopped twice after the native ArduCopter process exited. macOS
crash reports at 16:07:43 and 18:05:03 on November 16 (Taipei time) show the
same `SIGILL` in `AC_AttitudeControl_Multi::update_throttle_rpy_mix()`, at the
same instruction offset. The web server subsequently stopped, leaving its last
displayed flight on screen.

Disassembly identifies the instruction as a floating-point division. The
original optimized Apple arm64 build evaluates both sides of this conditional
before selecting the result:

```cpp
if (throttle_out < throttle_hover) {
    mix_used = (throttle_out - throttle_in) / (throttle_hover - throttle_in);
} else {
    mix_used = throttle_out / throttle_hover;
}
```

When `throttle_in == throttle_hover`, the unused first expression can become
`0/0`, even though the selected second expression is valid. SITL enables
floating-point exception traps. A reduced native reproducer with the original
optimization settings exits with signal 4 for the valid selected case.

Clang's default exception behavior assumes floating-point exceptions are
masked; strict behavior preserves the original exception semantics. See the
[Clang floating-point documentation](https://clang.llvm.org/docs/UsersManual.html#controlling-floating-point-behavior).

## Fix

`patches/ardupilot-macos-fp.patch` enables strict exception semantics only inside
the affected routine on Apple Clang. The rebuilt binary branches before the
divisions, so the unused expression is skipped. The control formulas and physics
parameters remain the same. Real arithmetic faults still trap; checks were not
disabled. Setup applies this patch after the macOS linker patch.

The baseline now checks for a dead simulator while an episode is running,
terminates its worker, and records a simulator-crash failure once. If the worker
already wrote a result, that result is retained exactly. It avoids attempting
to reconnect and land through a process that has exited.

The detached service supervises the simulator process. A native exit during an
unfinished benchmark archives evidence and resumes the saved workload, mode,
and review setting. It allows at most three automatic restarts per service
launch. Completed, cancelled, and ordinary task/provider failures do not
trigger this recovery. The browser clears stale activity into a reconnecting
state when its API connection is lost.

## Verification

- Native ArduCopter build completed successfully.
- All 48 Python integration tests passed, including three native arithmetic
  cases and six crash/checkpoint/supervisor cases.
- The hover-boundary reproducer returns `1.000000` with the fix; a genuinely
  selected division by zero still traps.
- The rebuilt routine's disassembly has separate guarded division branches.
- An isolated real-process supervisor check simulated a native exit and verified
  restart with the saved full-mode, review, and profile settings.
- JavaScript syntax checks passed.
- Trials 285 and 286 passed after the fix. The browser showed advancing flight
  steps, live telemetry, and the next test, confirming the preview reconnected.

The benchmark is resumed from trial 285 in run `20261116_135643`. Its earlier
284 records (275 passes and nine failures) are retained, including failures
caused by the two simulator crashes. `runtime-fixes.jsonl` records the new binary
hash, source hashes, first affected trial, and SHA-256 of the preserved result
prefix. This run therefore includes a documented native-build change; the fix
does not retroactively turn earlier failures into passes.
