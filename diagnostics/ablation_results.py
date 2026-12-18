"""Recheck component diagnostics, compare with exact reference peaks, and export tables."""
import argparse
from collections import Counter,defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import statistics
import sys

import reference_peaks as ref
from vertex_forwarding.audit import check_case


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,default=ref.ROOT/"data/ablation.jsonl.gz")
    p.add_argument("--out",type=Path,default=ref.ROOT/"tables")
    args=p.parse_args()
    lock=json.loads(args.input.with_suffix(".freeze.json").read_text())
    for path,value in lock["sources"].items():
        assert hashlib.sha256((ref.ROOT/path).read_bytes()).hexdigest()==value,path
    cases={}
    base={}
    rows=[]
    for cohort in lock["cohorts"]:
        cases[cohort]={ref.identity(rec["case"]):rec["case"] for rec in ref.read_records(cohort)}
        base[cohort],_=ref.references(cohort)
    seen=set()
    with gzip.open(args.input,"rt") as stream:
        for raw in stream:
            record=json.loads(raw)
            cohort=record["cohort"]
            key=ref.identity(record["workload"])
            assert (cohort,key) not in seen
            seen.add((cohort,key))
            items=record["records"]
            assert sorted(i["setting"] for i in items)==sorted(lock["settings"])
            optimum,old_origin,old_time=base[cohort][key]
            checked,_=check_case(cases[cohort][key],[item["trial"] for item in items])
            for row,item in zip(checked,items):
                setting=item["setting"]
                assert row["lower"]<=optimum and (row["peak"] is None or row["peak"]>=optimum)
                events=item["trial"]["history"]
                if setting=="Matching disabled":
                    assert not any(e["event"]=="matching_witness" or e.get("origin") in ("matching","compatible matching","guided repair") for e in events)
                if setting=="Price bound disabled":
                    assert not any(e["event"]=="price_witness" or e.get("origin")=="integer prices" for e in events)
                if setting=="Displacement disabled":
                    assert not any(e.get("origin")=="overload displacement" for e in events)
                rows.append(dict(cohort=cohort,setting=setting,**row,reference_optimum=optimum,old_source=old_origin,
                                 old_elapsed_s=old_time,optimal_against_common_witness=row["peak"]==optimum,
                                 own_numerical_only=row["certified"] and not row["integer_verified"]))
    assert len(seen)==128 and len(rows)==512
    groups=defaultdict(list)
    for r in rows:
        groups[r["cohort"],r["setting"]].append(r)
    summary=[];sources=[];strata=[]
    for (cohort,setting),g in sorted(groups.items()):
        peaks=[r["peak"] for r in g if r["peak"] is not None]
        summary.append(dict(cohort=cohort,setting=setting,cases=len(g),available=len(peaks),
                            optimal_routes=sum(r["optimal_against_common_witness"] for r in g),
                            own_exact=sum(r["integer_verified"] for r in g),
                            own_numerical_only=sum(r["own_numerical_only"] for r in g),
                            mean_peak=statistics.mean(peaks),median_elapsed_s=statistics.median(r["elapsed_s"] for r in g),
                            mean_elapsed_s=statistics.mean(r["elapsed_s"] for r in g),
                            cutoffs=sum(r["outcome"]=="cutoff" for r in g),
                            agrees_with_published_certificate_source=sum(r["certified"] and r["bound_origin"]==r["old_source"] for r in g)))
        for source,n in sorted(Counter(r["bound_origin"] for r in g if r["certified"]).items()):
            sources.append(dict(cohort=cohort,setting=setting,source=source,count=n))
        for topo in sorted(set(r["topology"] for r in g)):
            group=[r for r in g if r["topology"]==topo]
            strata.append(dict(cohort=cohort,setting=setting,topology=topo,cases=len(group),
                               optimal_routes=sum(r["optimal_against_common_witness"] for r in group),
                               own_exact=sum(r["integer_verified"] for r in group),
                               own_numerical_only=sum(r["own_numerical_only"] for r in group)))
    args.out.mkdir(exist_ok=True,parents=True)
    for name,table in (("ablation_runs",rows),("ablation_summary",summary),
                       ("ablation_sources",sources),("ablation_families",strata)):
        ref.write(args.out/(name+".csv"),table)
    print("Validated 512 single-core trials against independently verified optimum peaks.")


if __name__=="__main__":
    main()
