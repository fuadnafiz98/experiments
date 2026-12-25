"""Monte Carlo of compare.py's rule: fail iff min(candidate p99 x2) > max(baseline p99 x2).
p99 per run modelled as lognormal with sigma estimated from the run pairs in PERF.md."""

import math
import random
import statistics

pairs = {  # PERF.md p99 base and final run pairs
    "count": [(69.34, 75.61), (19.85, 25.15)],
    "ann": [(26.67, 41.08), (36.68, 23.96)],
    "bm25": [(34.63, 34.54), (23.82, 22.24)],
    "metadata": [(4.99, 8.16), (7.53, 5.64)],
    "mixed": [(55.00, 54.38), (24.36, 21.09)],
}
d = [abs(math.log(a / b)) for v in pairs.values() for a, b in v]
sigma = statistics.mean(d) * math.sqrt(math.pi) / 2  # E|X1-X2| = 2 sigma / sqrt(pi)
print(f"pooled per-run log sigma of p99 ~ {sigma:.3f} (from {len(d)} pairs)")
rng = random.Random(1)
N = 200000


def fail(r, s):
    b = [rng.lognormvariate(0, s) for _ in range(2)]
    c = [r * rng.lognormvariate(0, s) for _ in range(2)]
    return min(c) > max(b)


for s in (sigma, sigma / 2):
    print(
        f"sigma={s:.3f}: "
        + ", ".join(
            f"x{r}: {sum(fail(r, s) for _ in range(N)) / N:.3f}" for r in (1.0, 1.1, 1.25, 1.5, 2.0)
        )
    )
print(
    "no-change false-fail, 5 independent groups:",
    round(1 - (5 / 6) ** 5, 3),
    "; 1 group:",
    round(1 / 6, 3),
)
