"""Measure mining time with the same miner used by the network."""

import argparse
import csv
import json
import platform
import statistics
import time
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from .ledger import GENESIS
from .model import Header
from .pow import mine_header

LEVELS = (2, 3, 4, 5)


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def measure(runs: int) -> list[dict]:
    template = Header(1, GENESIS.header.timestamp + 1, GENESIS.header.hash,
                      GENESIS.header.merkle_root, LEVELS[0], 0)
    mine_header(template)  # Warm up Python and the hashing implementation.
    rows = []
    for trial in range(1, runs + 1):
        for difficulty in LEVELS:
            # Distinct fixed-length roots, all measured with the same initial nonce.
            root = sha256(f"ownchain-benchmark/{difficulty}/{trial}".encode("ascii")).hexdigest()
            candidate = replace(template, difficulty=difficulty, merkle_root=root)
            start = time.perf_counter_ns()
            mined, attempts = mine_header(candidate)
            elapsed_ns = time.perf_counter_ns() - start
            digest = mined.hash
            if not digest.startswith("0" * difficulty) or attempts != mined.nonce + 1:
                raise RuntimeError("The benchmark miner returned an inconsistent result")
            rows.append({"difficulty": difficulty, "trial": trial, "elapsed_ns": elapsed_ns,
                         "attempts": attempts, "winning_nonce": mined.nonce,
                         "merkle_root": root, "hash": digest})
    return rows


def summarize(rows: list[dict]) -> list[dict]:
    result = []
    previous_mean = None
    for difficulty in LEVELS:
        group = [row for row in rows if row["difficulty"] == difficulty]
        times = [row["elapsed_ns"] / 1e9 for row in group]
        mean = statistics.mean(times)
        result.append({"difficulty": difficulty, "runs": len(times), "mean_seconds": mean,
                       "median_seconds": statistics.median(times),
                       "stdev_seconds": statistics.stdev(times),
                       "min_seconds": min(times), "max_seconds": max(times),
                       "mean_ratio": mean / previous_mean if previous_mean is not None else "",
                       "mean_attempts": statistics.mean(row["attempts"] for row in group)})
        previous_mean = mean
    return result


def plot(path: Path, rows: list[dict], summary: list[dict]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axis = plt.subplots(figsize=(8, 4.8), layout="constrained")
    for difficulty in LEVELS:
        times = [row["elapsed_ns"] / 1e9 for row in rows if row["difficulty"] == difficulty]
        axis.scatter([difficulty] * len(times), times, s=22, alpha=0.55, color="#08938b",
                     label="Окремі запуски" if difficulty == LEVELS[0] else None)
    means = [row["mean_seconds"] for row in summary]
    axis.errorbar(LEVELS, means,
                  yerr=([mean - row["min_seconds"] for mean, row in zip(means, summary)],
                        [row["max_seconds"] - mean for mean, row in zip(means, summary)]),
                  label="Середнє та діапазон мін–макс", marker="o", capsize=6, color="#233a63")
    axis.set(title="Вплив складності Proof of Work на час майнінгу",
             xlabel="Кількість початкових шістнадцяткових нулів",
             ylabel="Час майнінгу, с (логарифмічна шкала)", yscale="log", xticks=LEVELS)
    axis.grid(axis="y", which="major", alpha=0.3)
    axis.legend(loc="upper left")
    fig.savefig(path, dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description="Measure four PoW difficulty levels")
    parser.add_argument("--output", type=Path, default=Path("results/benchmark"))
    parser.add_argument("--runs", type=int, default=10)
    args = parser.parse_args()
    if args.runs < 10:
        parser.error("--runs must be at least 10")
    args.output.mkdir(parents=True, exist_ok=True)
    rows = measure(args.runs)
    summary = summarize(rows)
    write_csv(args.output / "mining-runs.csv", rows)
    write_csv(args.output / "mining-summary.csv", summary)
    plot(args.output / "mining-difficulty.png", rows, summary)
    metadata = {"python": platform.python_version(), "platform": platform.platform(),
                "processor": platform.processor(), "timer": "time.perf_counter_ns",
                "runs_per_difficulty": args.runs, "parallel_workers": 1}
    (args.output / "mining-environment.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"PASS: {len(rows)} measured runs and PNG saved under {args.output}")


if __name__ == "__main__":
    main()
