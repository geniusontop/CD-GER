"""Score all recorded routes against the same independently verified integer optimum."""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from vertex_forwarding.audit import CANDIDATE,check_case


def write(path,rows):
    with path.open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=rows[0]);writer.writeheader();writer.writerows(rows)


def read_records(name):
    with gzip.open(ROOT/"data"/(name+".jsonl.gz"),"rt") as f:
        yield from map(json.loads,f)


def identity(case):
    return tuple(case[k] for k in ("nodes","seed","topology","traffic"))


def references(cohort):
    base={}
    table=defaultdict(Counter)
    for record in read_records(cohort):
        case=record["case"]
        rows,_=check_case(case,record["runs"])
        complete=next(r for r in rows if r["method"]==CANDIDATE)
        assert complete["integer_verified"] and complete["peak"]==complete["lower"]
        optimum=complete["lower"]
        key=identity(case)
        assert key not in base
        base[key]=(optimum,complete["bound_origin"],complete["elapsed_s"])
        for row in rows:
            assert row["peak"] is None or row["peak"]>=optimum
            c=table[row["method"]]
            c["cases"]+=1
            c["available"]+=row["peak"] is not None
            c["optimal_against_common_witness"]+=row["peak"]==optimum
            c["own_exact"]+=row["integer_verified"]
            c["own_numerical_only"]+=row["certified"] and not row["integer_verified"]
            if row["certified"]:
                c["source_"+str(row["bound_origin"])]+=1
                assert row["peak"]==optimum
    assert len(base)==64
    return base,table


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,default=ROOT/"tables")
    out=p.parse_args().out
    out.mkdir(parents=True,exist_ok=True)
    allrows=[];sources=[]
    for cohort in ("confirmation","primary"):
        _,by_method=references(cohort)
        for method,c in sorted(by_method.items()):
            allrows.append(dict(cohort=cohort,method=method,**{k:c[k] for k in
                  ("cases","available","optimal_against_common_witness","own_exact","own_numerical_only")}))
            for k,v in sorted(c.items()):
                if k.startswith("source_"):
                    sources.append(dict(cohort=cohort,method=method,source=k[7:],count=v))
    write(out/"common_reference.csv",allrows)
    write(out/"certificate_sources.csv",sources)


if __name__=="__main__":
    main()
