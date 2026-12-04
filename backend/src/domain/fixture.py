"""Generate anonymous meeting supply return sessions from two duration regimes."""
import numpy as np


WAVES = ("session-close", "midday-break", "wrap-up")


def sample_rows():
    rng = np.random.default_rng(13997)
    rows = []
    for i in range(180):
        slow = rng.random() < 0.33
        seconds = rng.lognormal(4.77 if slow else 3.20, 0.30 if slow else 0.18)
        items = int(rng.integers(2, 8) if slow else rng.integers(1, 4))
        rows.append({
            "id": f"dq-return-{i + 1:03d}", "desk": f"DQ-{i % 6 + 1}",
            "return_wave": WAVES[(i // 6) % len(WAVES)],
            "items_returned": items, "dwell_seconds": round(float(seconds), 3),
        })
    return rows
