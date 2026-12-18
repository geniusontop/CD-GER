# Reversing complete requests and internal blocks

The six workloads compare one model per demand, pooling by directed or unordered terminal pair, common-destination pooling, ordered block pooling, and reversible block pooling. Each column count includes the peak variable. For unordered pairs, orient each demand from the lower indexed terminal to the higher one, reuse the ordinary directed-pair model, then reverse decoded routes back to their original direction as needed. This rule alone permits pooling a demand with its return trip. Two requests with different unordered endpoint pairs can still share an internal block.

| Workload | Per demand | Directed pair | Unordered pair | Destination | Ordered block | Reversible block |
|---|---:|---:|---:|---:|---:|---:|
| One common sink, 32 requests | 5,168 | 5,168 | 5,168 | **467** | 5,167 | 5,167 |
| Shared middle layers, 672 requests | 29,569 | 7,393 | 7,393 | 7,057 | 721 | **697** |
| Parallel tracks, mixed directions, 64 requests | 1,665 | 417 | 417 | 385 | 53 | **27** |
| All ordered pairs of the 6 × 6 grid | 14,425 | 14,425 | 7,213 | **2,041** | 13,733 | 6,933 |
| Airport topology, 745 requests | 11,383 | 11,383 | 11,383 | 9,131 | 7,933 | **7,651** |
| Airport topology with return requests, 1,490 requests | 22,765 | 22,765 | 11,383 | 17,414 | 13,922 | **7,651** |

**Destination pooling** and **reversible block pooling** each yield the smallest model on some of these inputs. Bold counts identify the minimum within each workload. All six models were built. In the two terminal-pair models, an explicit feasible routing was encoded as an integer matrix solution, decomposed back to indexed shortest routes, and checked vertex by vertex against the initial load vector. A second check used actual HiGHS MILP solutions with a two-second solver limit. Each model received the constructed route's peak as its upper bound. The routes were not supplied to HiGHS as a starting solution. The CSV records each solver status and the peak of its independently checked returned routes.

## Observed topology and prescribed demand lists

The source is Gábor Csárdi's *igraphdata* 1.0.1 dataset **USairports**, based on flights reported to the U.S. Research and Innovative Technology Administration for December 2010. The source represents airline and aircraft combinations by directed arcs. We kept arcs with positive departures and positive passenger counts, dropped self-loops, discarded direction and multiplicity, and took the largest connected component. The file `us_airports_dec2010.csv` stores the 4,623 distinct undirected edges before component selection; the largest component has 745 airports and 4,618 edges. The upstream license identifies the USairports dataset as public domain. [Dataset description](https://cran.r-project.org/web/packages/igraphdata/refman/igraphdata.html#USairports) · [Original data file](https://github.com/cran/igraphdata/blob/deedc8a65d0f789342a17f3b06a356b50a99c4d6/data/USairports.rda) · [Dataset-specific license](https://github.com/cran/igraphdata/blob/deedc8a65d0f789342a17f3b06a356b50a99c4d6/LICENSE#L28-L32)

The 745 airport codes are sorted lexicographically. With Python's random seed 731419, each airport originates one request to a uniformly drawn different airport. The second workload appends each return request, in the same order. The request lists and unit edge lengths are experimental choices. Observed flight counts are used solely to determine whether an edge exists. In both lists, 161 canonical block types, including 13 multilayer types, occur across at least two different unordered terminal pairs. Pair reversal alone cannot account for these occurrences.

## Verification and regeneration

From the release root, `python diagnostics/od_pooling.py` rebuilds all six formulations, reconstructs the explicit feasible routes for both pair formulations, and replays the 12 stored MILP outputs. The script checks the source hashes, fixed order, row equations and decoded original-direction shortest routes, then byte-compares the regenerated table with `summary.csv`. For new solver runs use `python diagnostics/od_pooling.py --record new-od-pooling --cpu 2` with an available CPU. Only the solver receives the two-second limit in this diagnostic. The measured solutions are saved separately from the repeated end-to-end study.

To regenerate the included edge list from the upstream R file, use the optional Python converter `python data/od_pooling/convert_airports.py USairports.rda converted.csv` followed by `cmp converted.csv data/od_pooling/us_airports_dec2010.csv`. The converter verifies the pinned source SHA-256. Conversion used the Python package rdata 0.11.2 and xarray 2024.6.0; the graph and model replay reads the included CSV directly.
