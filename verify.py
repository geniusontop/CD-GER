"""Replay all stored route and bound evidence and regenerate the published summaries."""
import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median

from vertex_forwarding.audit import check_case

HERE = Path(__file__).resolve().parent
PLANNER = "Vertex-price routing"


def write_csv(path, rows):
    with path.open("w",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,default=HERE/"tables")
    p.add_argument("--checksums",action="store_true",help="Check the archive's source, data and table hashes")
    args=p.parse_args()
    if not __debug__:
        p.error("Enable Python assertions for independent witness verification")
    if args.checksums:
        for line in (HERE/"SHA256SUMS").read_text().splitlines():
            digest,name=line.split("  ",1)
            assert hashlib.sha256((HERE/name).read_bytes()).hexdigest()==digest,name
    freeze=json.loads((HERE/"data/confirmation.jsonl.freeze.json").read_text())
    for filename,digest in freeze["sources"].items():
        assert hashlib.sha256((HERE/filename).read_bytes()).hexdigest()==digest,filename
    original=[]
    with (HERE/"data/historical_controls.csv").open() as f:
        for r in csv.DictReader(f):
            original.append(dict(cohort="historical",nodes=int(r["nodes"]),seed=int(r["seed"]),topology=r["topology"],
                                 traffic=r["traffic"],method=r["method"],peak=int(r["peak"]),lower=int(r["lower"]),
                                 certified=int(r["peak"])==int(r["lower"]),integer_verified=None,bound_origin=None,
                                 elapsed_s=float(r["elapsed_s"]),outcome="archived summary"))
    rows=[]
    checks=0
    for name,count in (("confirmation",64),("primary",64),("earlier",64),("historical",480)):
        seen=set()
        with gzip.open(HERE/"data"/(name+".jsonl.gz"),"rt") as f:
            for line in f:
                record=json.loads(line)
                case=record["case"]
                key=tuple(case[k] for k in ("seed","nodes","topology","traffic"))
                assert key not in seen
                seen.add(key)
                assert len(set(r["method"] for r in record["runs"]))==len(record["runs"])
                assert len(record["runs"])==(1 if name=="historical" else 7)
                audited,prices=check_case(case,record["runs"])
                checks+=prices
                rows.extend(dict(cohort=name,**r) for r in audited)
        assert len(seen)==count
    rows.extend(original)
    groups=defaultdict(dict)
    for r in rows:
        key=tuple(r[k] for k in ("nodes","seed","topology","traffic"))
        dest=groups[(r["cohort"],r["method"])]
        assert key not in dest
        dest[key]=r
    summary=[]
    paired=[]
    for (cohort,method),entries in sorted(groups.items()):
        proposed=groups[cohort,PLANNER]
        assert set(entries)==set(proposed)
        values=list(entries.values())
        historical=cohort=="historical" and method!=PLANNER
        clock="archived per-solve study" if historical else "two-second total deadline"
        peaks=[r["peak"] for r in values if r["peak"] is not None]
        summary.append(dict(cohort=cohort,method=method,cases=len(values),available_routes=len(peaks),
                            certified=sum(r["certified"] for r in values),integer_verified=None if historical else sum(r["integer_verified"] for r in values),
                            mean_peak=mean(peaks),median_s=median(r["elapsed_s"] for r in values),
                            mean_s=mean(r["elapsed_s"] for r in values),cutoffs=None if historical else sum(r["outcome"]=="cutoff" for r in values),clock=clock))
        if method!=PLANNER:
            common=[(proposed[k]["peak"],v["peak"]) for k,v in entries.items() if v["peak"] is not None and proposed[k]["peak"] is not None]
            for k,v in entries.items():
                if v["peak"] is not None:
                    assert proposed[k]["lower"]<=v["peak"]
                if proposed[k]["peak"] is not None:
                    assert v["lower"]<=proposed[k]["peak"]
            paired.append(dict(cohort=cohort,control=method,common=len(common),
                               lower=sum(a<b for a,b in common),tied=sum(a==b for a,b in common),higher=sum(a>b for a,b in common),
                               additional_certificates=sum(proposed[k]["certified"] and not v["certified"] for k,v in entries.items()),
                               lost_certificates=sum(v["certified"] and not proposed[k]["certified"] for k,v in entries.items())))
    args.out.mkdir(exist_ok=True,parents=True)
    oracle=[]
    for cohort in ("confirmation","primary","earlier","historical"):
        proposed=groups[cohort,PLANNER]
        choices=[g for (c,m),g in groups.items() if c==cohort and m!=PLANNER]
        totals=Counter()
        for key, candidate in proposed.items():
            others=[g[key] for g in choices if g[key]["peak"] is not None]
            if candidate["peak"] is None or not others:
                continue
            cap=min(r["peak"] for r in others)
            totals["lower"]+=candidate["peak"]<cap
            totals["tied"]+=candidate["peak"]==cap
            totals["higher"]+=candidate["peak"]>cap
            extra=candidate["certified"] and not any(r["certified"] for r in others)
            lost=not candidate["certified"] and any(r["certified"] for r in others)
            totals["additional"]+=extra
            totals["lost"]+=lost
        oracle.append(dict(cohort=cohort,controls=len(choices),**{k:totals[k] for k in
                           ("lower","tied","higher","additional","lost")}))
    write_csv(args.out/"best_control_by_case.csv",oracle)
    write_csv(args.out/"runs.csv",rows)
    write_csv(args.out/"scores.csv",summary)
    write_csv(args.out/"paired.csv",paired)
    print("Verified",len(rows)-len(original),"event histories and",checks,"vertex-price witnesses.")
    print("Included",len(original),"archived historical control rows.")


if __name__=="__main__":
    main()
