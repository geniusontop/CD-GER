"""Time four settings of the frozen planner on two archived cohorts."""
import argparse
import gzip
import hashlib
import inspect
import json
import os
from pathlib import Path
from random import Random
import sys
from types import FunctionType, SimpleNamespace
import warnings

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from vertex_forwarding import planner, runtime
from vertex_forwarding.audit import check_case

SETTINGS=("Complete", "Matching disabled", "Price bound disabled", "Displacement disabled")


def settings():
    """Construct test-only controls. The complete condition calls the production function."""
    source=inspect.getsource(planner.run)
    start=source.index("    p.stage('matching')")
    end=source.index("    p.stage('overload displacement')",start)
    # This contiguous block computes the Hall bound, matches paths, and uses
    # the resulting choices for guided repair. An unused preference stays -1.
    omitted=source[:start]+source[end:]
    namespace=dict(planner.run.__globals__)
    exec(compile(omitted,"<matching-disabled>","exec"),namespace)
    without_matching=namespace["run"]
    # Retain the fractional solution, its potential integral decoding, and
    # residual-flow rounding. Omit only price extraction and the bound update.
    price_globals=dict(planner.run.__globals__)
    price_globals["base"]=SimpleNamespace(**vars(planner.base))
    price_globals["base"]._record_prices=lambda p,raw: None
    without_prices=FunctionType(planner.run.__code__,price_globals)
    # Both displacement calls become identity operations on the incumbent.
    eject_globals=dict(planner.run.__globals__,_eject=lambda p,paths,seconds:paths)
    without_displacement=FunctionType(planner.run.__code__,eject_globals)
    return dict(zip(SETTINGS,(planner.run,without_matching,without_prices,without_displacement)))


def read_inputs(cohort):
    with gzip.open(ROOT/"data"/(cohort+".jsonl.gz"),"rt") as f:
        return [json.loads(line)["case"] for line in f]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cpu",type=int,default=None)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    if not __debug__ or a.out.exists() or a.out.with_suffix(".freeze.json").exists():
        p.error("Use a fresh output path and enable Python assertions")
    cpu=min(os.sched_getaffinity(0)) if a.cpu is None else a.cpu
    os.sched_setaffinity(0,{cpu})
    warnings.filterwarnings("ignore",message="Unrecognized options detected.*")
    frozen=json.loads((ROOT/"data/confirmation.jsonl.freeze.json").read_text())
    for name,digest in frozen["sources"].items():
        assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest,name
    config=dict(sources={**frozen["sources"],"diagnostics/ablation.py":hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},
                cpu=cpu,seconds=2.0,case_order_seeds=[871347,871348],within_case_seed_base=49820,
                settings=SETTINGS,cohorts=["confirmation","primary"])
    a.out.parent.mkdir(exist_ok=True,parents=True)
    a.out.with_suffix(".freeze.json").write_text(json.dumps(config,indent=2)+"\n")
    runtime.warm()
    configured=settings()
    runtime.Planner.run=lambda self,condition: configured[condition](self)
    with gzip.open(a.out,"xt") as f:
        for i,cohort in enumerate(config["cohorts"]):
            cases=read_inputs(cohort)
            Random(config["case_order_seeds"][i]).shuffle(cases)
            for j,case in enumerate(cases):
                labels=list(SETTINGS)
                Random(config["within_case_seed_base"]+64*i+j).shuffle(labels)
                records=[]
                for label in labels:
                    r=runtime.one_run(case,label,config["seconds"])
                    if r["outcome"] not in ("finished","cutoff"):
                        raise RuntimeError(r)
                    r["method"]=runtime.NAME
                    records.append(dict(setting=label,trial=r))
                check_case(case,[item["trial"] for item in records])
                key={k:case[k] for k in ("seed","nodes","topology","traffic")}
                f.write(json.dumps(dict(cohort=cohort,workload=key,records=records),separators=(",",":"),allow_nan=False)+"\n")
                if (j+1)%16==0:
                    print(cohort,j+1,flush=True)


if __name__=="__main__":
    main()
