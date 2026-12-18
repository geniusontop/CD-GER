"""Extract the undirected service topology from the pinned igraphdata USairports file."""
import argparse
import csv
from hashlib import sha256
from pathlib import Path

import rdata

SOURCE_SHA = "1816cb2bb59102f882240881c3c9d99075614bd874821ff32675351926dd98dd"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if sha256(args.source.read_bytes()).hexdigest() != SOURCE_SHA:
        raise ValueError("Expected the December 2010 USairports release specified in the guide")
    # The old R igraph representation stores zero-based edge endpoints in slots 2 and 3.
    graph = rdata.read_rda(args.source)["USairports"]
    origin, destination = graph[2], graph[3]
    names = graph[8][2]["name"]
    service = graph[8][3]
    assert len(set(names)) == len(names) == int(graph[0][0])
    edges = set()
    for u, v, count, passengers in zip(origin, destination, service["Departures"],
                                       service["Passengers"], strict=True):
        if count > 0 and passengers > 0 and u != v:
            edges.add(tuple(sorted((str(names[int(u)]), str(names[int(v)])))))
    with args.output.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("airport_a", "airport_b"))
        writer.writerows(sorted(edges))


if __name__ == "__main__":
    main()
