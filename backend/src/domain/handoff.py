"""Allocate guided return simulations once per affected desk wave."""
from collections import Counter, defaultdict


def plan(records, capacity):
    windows = defaultdict(list)
    for row in records:
        if row["review"]:
            windows[row["desk"], row["return_wave"]].append(row)
    candidates = []
    for batch in windows.values():
        most_delayed = min(batch, key=lambda row: (row["survival_probability"], row["id"]))
        multi = sum(row["items_returned"] > 1 for row in batch)
        walk_type = "multiple_supply_categories" if 2 * multi >= len(batch) else "single_supply_category"
        candidates.append((most_delayed, walk_type, len(batch)))
    candidates.sort(key=lambda entry: (-entry[2], entry[0]["survival_probability"], entry[0]["id"]))
    rates = Counter()
    chosen = []
    while candidates and len(chosen) < capacity:
        index = min(range(len(candidates)), key=lambda i: rates[candidates[i][0]["return_wave"]])
        row, task, flagged_count = candidates.pop(index)
        rates[row["return_wave"]] += 1
        chosen.append({
            "id": row["id"], "desk": row["desk"], "return_wave": row["return_wave"],
            "walkthrough": task, "flagged_sessions": flagged_count,
            "longest_reference_seconds": row["dwell_seconds"], "example_items": row["items_returned"],
        })
    return {
        "items": chosen, "capacity_unit": "return_desk_observation_slots",
        "unassigned_desk_windows": len(candidates), "represented_waves": dict(sorted(rates.items())),
        "sessions_represented": sum(item["flagged_sessions"] for item in chosen),
    }
