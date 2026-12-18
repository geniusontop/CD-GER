# Route quality, certificates, and component diagnostics

The common-reference analysis uses the named implementation-selection and post-selection confirmation cohorts. Every workload in each cohort has a returned routing and an independently checked integer-arithmetic proof of the optimal peak. For each method, count equality between its routing peak and that optimum. A method's own exact certificates and its other closures using numerical solver output are scored separately. All methods on each workload receive the same reference.

```bash
python diagnostics/reference_peaks.py --out regenerated-tables
python diagnostics/ablation_results.py --out regenerated-tables
```

The second command verifies the frozen source hashes, reloads the original cases, checks each archived perturbation independently and reproduces the component tables. To rerun on a single permitted Linux logical CPU, write the new results to a fresh path.

```bash
python diagnostics/ablation.py --cpu 7 --out rerun/ablation.jsonl.gz
python diagnostics/ablation_results.py --input rerun/ablation.jsonl.gz --out rerun/tables
```

The full condition calls the released planner directly. For the matching diagnostic, omit the entire stage, including compatibility checks, Hall witnesses, and the repair pass that uses the matched choices. The price diagnostic suppresses only conversion, checking, and admission of the integer-price witness. The LP, integral decoding, restricted rounding, and MILP fallback remain available. The displacement diagnostic suppresses both calls to the overload-displacement search. Every other component uses its released source.

Each case runs once in each of the four settings under the same single-core, two-second hard deadline. Settings are shuffled within cases and cases within each cohort using the seeds in the freeze record. The four settings import the same warmed code and start separate workers. For each condition, route/bound evidence must reach the supervisor by the deadline. The removed stage changes downstream starting routes, target bounds, random draws, and time available. Differences measure the effect of removing a component under the full execution policy. One elapsed-time observation per condition and instance does not determine a precise timing effect.
