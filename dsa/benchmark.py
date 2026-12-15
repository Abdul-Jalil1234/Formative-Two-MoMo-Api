"""Benchmark linear search vs dictionary lookup (and binary search as a bonus).

Run:  python3 dsa/benchmark.py [path/to/transactions.json]
Outputs a table to stdout, docs/dsa_results.md and screenshots/dsa_benchmark.png
"""
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dsa.search import binary_search, build_index, dict_lookup, linear_search  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REPEATS = 7


def scale(records, n):
    """Return n records with unique ids 1..n by cycling the real data."""
    out = []
    for i in range(n):
        r = dict(records[i % len(records)])
        r["id"] = i + 1
        out.append(r)
    return out


def time_ns(fn, ids):
    """Median over REPEATS of the mean per-lookup time (ns) across all ids."""
    runs = []
    for _ in range(REPEATS):
        t0 = time.perf_counter_ns()
        for i in ids:
            fn(i)
        runs.append((time.perf_counter_ns() - t0) / len(ids))
    return statistics.median(runs)


def bench(records):
    n = len(records)
    ids = [r["id"] for r in records]
    index = build_index(records)
    s_ids = sorted(ids)
    s_recs = sorted(records, key=lambda r: r["id"])
    build_t0 = time.perf_counter_ns(); build_index(records); build_ns = time.perf_counter_ns() - build_t0
    # correctness check: all three must agree
    for i in ids[:: max(1, n // 50)]:
        a, b, c = linear_search(records, i), dict_lookup(index, i), binary_search(s_recs, s_ids, i)
        assert a is not None and a == b == c, "strategies disagree"
    assert linear_search(records, -1) is None and dict_lookup(index, -1) is None
    # average case = every id once; worst case for linear = last id repeatedly
    worst = [ids[-1]] * min(n, 200)
    return {
        "n": n,
        "linear_avg_ns": time_ns(lambda i: linear_search(records, i), ids if n <= 5000 else ids[:: n // 2000]),
        "linear_worst_ns": time_ns(lambda i: linear_search(records, i), worst),
        "dict_avg_ns": time_ns(lambda i: dict_lookup(index, i), ids),
        "binary_avg_ns": time_ns(lambda i: binary_search(s_recs, s_ids, i), ids),
        "index_build_ns": build_ns,
    }


def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "transactions.json"
    base = json.loads(src.read_text(encoding="utf-8"))
    sizes = [20, len(base), 1_000, 10_000, 100_000]
    sizes = sorted(set(sizes))
    results = [bench(scale(base, n)) for n in sizes]
    for r in results:
        r["speedup_avg"] = r["linear_avg_ns"] / r["dict_avg_ns"]

    hdr = f"{'records':>8} | {'linear avg (ns)':>15} | {'linear worst (ns)':>17} | {'dict (ns)':>10} | {'binary (ns)':>11} | {'dict speed-up':>13}"
    lines = [hdr, "-" * len(hdr)]
    for r in results:
        lines.append(f"{r['n']:>8} | {r['linear_avg_ns']:>15,.0f} | {r['linear_worst_ns']:>17,.0f} | "
                     f"{r['dict_avg_ns']:>10,.0f} | {r['binary_avg_ns']:>11,.0f} | {r['speedup_avg']:>12.1f}x")
    table = "\n".join(lines)
    print(table)

    (ROOT / "docs").mkdir(exist_ok=True)
    md = ["# DSA benchmark results", "",
          f"Mean time per lookup, median of {REPEATS} runs, Python {sys.version.split()[0]}.", "",
          "| Records | Linear avg (ns) | Linear worst (ns) | Dict (ns) | Binary (ns) | Dict speed-up |",
          "|---:|---:|---:|---:|---:|---:|"]
    for r in results:
        md.append(f"| {r['n']:,} | {r['linear_avg_ns']:,.0f} | {r['linear_worst_ns']:,.0f} | {r['dict_avg_ns']:,.0f} | {r['binary_avg_ns']:,.0f} | {r['speedup_avg']:.1f}x |")
    (ROOT / "docs" / "dsa_results.md").write_text("\n".join(md) + "\n")
    (ROOT / "docs" / "dsa_results.json").write_text(json.dumps(results, indent=2))

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        ns = [r["n"] for r in results]
        fig, ax = plt.subplots(figsize=(8, 4.8), dpi=150)
        ax.plot(ns, [r["linear_avg_ns"] for r in results], "o-", label="Linear search O(n)", color="#c0392b")
        ax.plot(ns, [r["binary_avg_ns"] for r in results], "s-", label="Binary search O(log n)", color="#2980b9")
        ax.plot(ns, [r["dict_avg_ns"] for r in results], "^-", label="Dictionary lookup O(1)", color="#27ae60")
        ax.set_xscale("log"); ax.set_yscale("log")
        ax.set_xlabel("Number of transactions"); ax.set_ylabel("Mean time per lookup (ns)")
        ax.set_title("Lookup by ID: time vs dataset size"); ax.grid(True, which="both", alpha=.3); ax.legend()
        fig.tight_layout(); (ROOT / "screenshots").mkdir(exist_ok=True)
        fig.savefig(ROOT / "screenshots" / "dsa_benchmark.png"); plt.close(fig)
    except ImportError:
        print("matplotlib missing: chart skipped")


if __name__ == "__main__":
    main()
