"""Regenerate two LaTeX tables from the recorded direct formulation benchmark."""
from pathlib import Path
import csv
from statistics import median

ROOT=Path(__file__).resolve().parents[1]
NAMES=("Per-demand","Destination","Ordered block","Reversible block")


def winners(values,functions):
    """Bold each winning value and every method that wins a column, allowing ties."""
    best=[fn(col) for fn,col in zip(functions,zip(*values))]
    return [[v==b for v,b in zip(row,best)] for row in values]


def bold(text,yes):
    return r"\textbf{"+str(text)+"}" if yes else str(text)


def tabulate(names,rows,formatters,criteria):
    flags=winners(rows,criteria)
    return "\n".join(" & ".join([bold(name,any(win)),*[bold(fmt(v),yes) for v,fmt,yes in zip(row,formatters,win)]])+r" \\"
                    for name,row,win in zip(names,rows,flags))


def main():
    with (ROOT/"data/formulations/runs.csv").open() as f:records=list(csv.DictReader(f))
    assert len(records)==72
    for r in records:
        for k in ("n","multiplicity","seed","limit_s","variables","rows","nnz"):
            r[k]=int(r[k])
        for k in ("input_s","model_s","solver_s","model_solver_s","prep_s","decode_check_s"):
            r[k]=float(r[k])
        r["total_s"] = sum(r[k] for k in ("input_s", "prep_s", "model_solver_s", "decode_check_s"))
        r["peak"]=int(r["peak"]) if r["peak"] else None
    compact=[]
    for name in NAMES:
        subset=[r for r in records if r["limit_s"]==2 and r["method"]==name]
        assert len(subset)==14
        compact.append([sum(r['peak'] is not None for r in subset),sum(r["solver_optimal"]=="True" for r in subset),
                        round(1000*median(r["model_s"] for r in subset),1),
                        round(1000*median(r["solver_s"] for r in subset),1),
                        round(1000*median(r["total_s"] for r in subset),1)])
    summary=r"""\begin{table}[t]
\centering\small\setlength{\tabcolsep}{5pt}
\caption{Direct formulation comparison on 14 workloads with a two-second solver limit. Feasible counts independently checked incumbents. Optimal counts runs with both such an incumbent and optimal solver status. Times are medians in milliseconds. Total includes input construction, preprocessing, assembly, solution and route checking. Bold indicates the highest counts and lowest displayed times, including ties.}\label{tab:directsummary}
\begin{tabular}{lrrrrr}\toprule
Formulation & Feasible & Optimal & Build & Solve & Total \\ \midrule
"""+tabulate(NAMES,compact,[str, str, *([lambda v: f"{v:.1f}"] * 3)], [max, max, min, min, min])+r"""
\bottomrule\end{tabular}
\end{table}
"""
    sample=r"""\begin{table}[t]
\centering\scriptsize
\caption{Two contrasting workloads at a two-second solver limit. Columns include the peak variable. Time in seconds includes building and solving the model. Peak is recomputed from the returned shortest paths. Bold marks column minima within each workload, including ties.}\label{tab:directexamples}
\begin{tabular}{lrrrrr}\toprule
Formulation & Columns & Rows & Nonzeros & Time (s) & Peak \\ \midrule
"""
    for idx,(family,n,m,seed,name) in enumerate([
        ("common sink",256,1,475633,"Grid, 256 vertices, 32 requests to one destination"),
        ("shared branches",1024,4,0,"Shared middle layers, 1,024 vertices, 672 requests")]):
        sample+=r"\multicolumn{6}{l}{\emph{"+name+r"}} \\"+"\n"
        by_method={r["method"]:r for r in records if (r["family"],r["n"],r["multiplicity"],r["seed"],r["limit_s"])==(family,n,m,seed,2)}
        vals=[]
        for k in NAMES:
            r=by_method[k]
            vals.append([r["variables"],r["rows"],r["nnz"],round(r["model_solver_s"],3),r["peak"]])
        sample+=tabulate(NAMES,vals,[str,str,str,lambda v:f"{v:.3f}",str],[min]*5)+"\n"
        if idx==0:sample+=r"\midrule"+"\n"
    sample+=r"""\bottomrule\end{tabular}
\end{table}
"""
    (ROOT/"tables/formulations_summary.tex").write_text(summary)
    (ROOT/"tables/formulations_examples.tex").write_text(sample)

if __name__=="__main__":
    main()
