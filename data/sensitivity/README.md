# Parameter sensitivity

Four settings ran once on each of the 64 confirmation inputs, in the case and setting order saved in `protocol.json` before measurement. This follow-up was designed after the original comparison. All settings use the same input, request order, seed and two-second total deadline for a given case. The fresh worker and its supervisor share one logical CPU. The timer starts after JIT warm-up and worker readiness and includes case preprocessing, incumbent and witness computation, route checks and delivery of the events.

| Setting | Changed parameter | Optimal routes | Integer-exact closures | Mean elapsed time (s) |
| --- | --- | ---: | ---: | ---: |
| **Published settings** | Initial overload weight 10,000, eight construction passes, displacement slices 0.17 and 0.35 s | **64** | **64** | 0.0624 |
| **Smaller initial overload weight** | Weight reduced to 100 | **64** | **64** | 0.0628 |
| **Fewer construction passes** | Four passes | **64** | **64** | 0.0625 |
| **Shorter displacement slices** | Both slices halved | **64** | **64** | **0.0491** |

The optimal-route and integer-exact counts tie in every row. These descriptive elapsed times include runs returning before the changed stage. The study reused the published settings for all other components and made no parameter selection on the confirmation inputs.

Run the following command from the release root to check all traces against the common exact reference peaks and the supplied summary, using the pinned dependencies.

```bash
python diagnostics/sensitivity.py data/sensitivity
```

To collect new timings, use a fresh output directory and an available logical CPU, for example `python diagnostics/sensitivity.py --run --cpu 3 new-sensitivity`. The schedule and source hashes are written before timing. Startup and compilation use a separate warm-up instance.
