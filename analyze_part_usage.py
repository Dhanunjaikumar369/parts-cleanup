#!/usr/bin/env python3
"""
Wear-and-tear usage analysis over job_cards.csv.

For each (VIN, part category) pair, tracks consecutive service events in
chronological order and computes the odometer distance driven between them --
i.e. how much usage a part category saw before it was next serviced on that
vehicle. Flags unusually short intervals as candidate premature replacements.

Also traces reuse chains: a part's serial number can appear multiple times
across the dataset (removed from one VIN, later installed on another), so
this reports how many distinct vehicles each reused part has actually served.

Usage:
  python3 analyze_part_usage.py --input job_cards.csv
  python3 analyze_part_usage.py --input job_cards.csv --out usage_report.csv
"""
import argparse
import csv
import statistics
from collections import defaultdict
from datetime import date


def load_rows(path):
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        row["odometer_km"] = int(row["odometer_km"])
        y, m, d = (int(x) for x in row["job_date"].split("-"))
        row["job_date_obj"] = date(y, m, d)
    rows.sort(key=lambda r: (r["job_date_obj"], r["job_card_id"]))
    return rows


def compute_usage_since_last_service(rows):
    """Attach km_since_last_service to each row: the odometer delta since the
    previous job card for the same VIN and part category, or None if this is
    the first recorded service of that category on that vehicle."""
    last_seen = {}
    for row in rows:
        key = (row["vin"], row["part_category"])
        prev = last_seen.get(key)
        row["km_since_last_service"] = (
            row["odometer_km"] - prev["odometer_km"] if prev else None
        )
        last_seen[key] = row
    return rows


def percentile(values, pct):
    values = sorted(values)
    k = (len(values) - 1) * (pct / 100)
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    if lo == hi:
        return values[lo]
    return values[lo] * (hi - k) + values[hi] * (k - lo)


def summarize_by_category(rows, early_pct):
    by_cat = defaultdict(list)
    for row in rows:
        if row["km_since_last_service"] is not None:
            by_cat[row["part_category"]].append(row["km_since_last_service"])

    summary = {}
    for cat, deltas in by_cat.items():
        threshold = percentile(deltas, early_pct)
        summary[cat] = {
            "n": len(deltas),
            "mean_km": statistics.mean(deltas),
            "median_km": statistics.median(deltas),
            "min_km": min(deltas),
            "max_km": max(deltas),
            "early_threshold_km": threshold,
            "early_count": sum(1 for d in deltas if d <= threshold),
        }
    return summary


def trace_reuse_chains(rows):
    """Build each serial number's timeline across the dataset and return the
    serials that served more than one VIN, ordered by vehicles served."""
    timelines = defaultdict(list)
    for row in rows:
        timelines[row["serial_number_removed"]].append(
            (row["job_date_obj"], row["vin"], "removed", row["job_card_id"])
        )
        timelines[row["serial_number_installed"]].append(
            (row["job_date_obj"], row["vin"], "installed", row["job_card_id"])
        )

    chains = []
    for serial, events in timelines.items():
        events.sort()
        vins = [v for _, v, _, _ in events]
        distinct_vins = list(dict.fromkeys(vins))
        if len(distinct_vins) > 1:
            chains.append({
                "serial_number": serial,
                "vehicles_served": len(distinct_vins),
                "job_cards_involved": len({jc for _, _, _, jc in events}),
                "vins": distinct_vins,
            })
    chains.sort(key=lambda c: c["vehicles_served"], reverse=True)
    return chains


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", default="job_cards.csv")
    parser.add_argument("--out", default=None, help="optional CSV of per-job usage data")
    parser.add_argument("--early-percentile", type=float, default=15.0,
                         help="percentile below which a service interval counts as an early/premature replacement")
    parser.add_argument("--top-chains", type=int, default=10)
    args = parser.parse_args()

    rows = load_rows(args.input)
    compute_usage_since_last_service(rows)
    summary = summarize_by_category(rows, args.early_percentile)

    print(f"Usage-since-last-service by part category (n={len(rows)} job cards)\n")
    print(f"{'category':<24}{'n':>6}{'mean_km':>10}{'median_km':>11}{'min_km':>9}{'max_km':>9}{'early(<=p'+str(int(args.early_percentile))+')':>14}")
    for cat in sorted(summary, key=lambda c: summary[c]["n"], reverse=True):
        s = summary[cat]
        print(f"{cat:<24}{s['n']:>6}{s['mean_km']:>10.0f}{s['median_km']:>11.0f}"
              f"{s['min_km']:>9}{s['max_km']:>9}{s['early_count']:>14}")

    chains = trace_reuse_chains(rows)
    print(f"\nReuse chains (parts that served more than one vehicle): {len(chains)}")
    for chain in chains[: args.top_chains]:
        print(f"  {chain['serial_number']}: {chain['vehicles_served']} vehicles, "
              f"{chain['job_cards_involved']} job cards")

    if args.out:
        fieldnames = ["job_card_id", "vin", "job_date", "part_category", "odometer_km", "km_since_last_service"]
        with open(args.out, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow({k: row[k] for k in fieldnames})
        print(f"\nWrote per-job usage data to {args.out}")


if __name__ == "__main__":
    main()
