# DSA benchmark results

Mean time per lookup, median of 7 runs, Python 3.14.3.

| Records | Linear avg (ns) | Linear worst (ns) | Dict (ns) | Binary (ns) | Dict speed-up |
|---:|---:|---:|---:|---:|---:|
| 20 | 335 | 565 | 60 | 145 | 5.6x |
| 1,000 | 11,536 | 24,054 | 51 | 159 | 226.2x |
| 1,691 | 20,253 | 43,050 | 52 | 169 | 387.9x |
| 10,000 | 119,623 | 310,933 | 74 | 246 | 1609.8x |
| 100,000 | 3,319,045 | 12,406,376 | 158 | 896 | 20992.8x |
