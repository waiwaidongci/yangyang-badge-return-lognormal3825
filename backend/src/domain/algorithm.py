"""Model skewed desk durations and distinguish the latent slower component."""
import numpy as np
from scipy.special import ndtr
from scipy.stats import norm
from sklearn.mixture import GaussianMixture

from src.domain.numeric import matrix, number


SEED = 92623
MIN_COMPONENT_SHARE = 0.06
MIN_SPREAD_IN_LOG_SECONDS = 0.08


def evaluate(rows, params):
    duration = matrix(rows, ("dwell_seconds",))
    log_duration = np.log(duration)
    ordered = np.array(sorted(range(len(rows)), key=lambda i: rows[i]["id"]))
    shuffled = np.random.default_rng(SEED).permutation(ordered)
    holdout = shuffled[::5]
    reference = np.delete(shuffled, np.s_[::5])
    reference_logs = log_duration[reference]
    if np.std(reference_logs) < 0.12 or len(np.unique(reference_logs)) < 8:
        raise ValueError("Collect a wider spread of anonymous desk durations before fitting a mixture.")
    model = GaussianMixture(n_components=2, covariance_type="diag", n_init=10, random_state=SEED, reg_covar=0.001)
    model.fit(reference_logs)
    means = model.means_.ravel()
    scales = np.sqrt(model.covariances_.ravel())
    weights = model.weights_.ravel()
    if (not model.converged_ or float(np.min(weights)) < MIN_COMPONENT_SHARE
            or float(np.min(scales)) < MIN_SPREAD_IN_LOG_SECONDS or np.ptp(means) < 0.25):
        raise ValueError("The fitted fast and slow duration components are not sufficiently supported.")
    slow = int(means.argmax())
    baseline_mu = float(reference_logs.mean())
    baseline_sigma = float(reference_logs.std())
    baseline_logs = norm.logpdf(log_duration[holdout, 0], loc=baseline_mu, scale=baseline_sigma)
    mixture_logs = model.score_samples(log_duration[holdout])
    # Both log densities over the original seconds include the same log-Jacobian.
    gain = float(np.mean(mixture_logs - baseline_logs))
    posteriors = model.predict_proba(log_duration)[:, slow]
    slower_than = ndtr(-(log_duration - means) / scales) @ weights
    records = []
    for i, row in enumerate(rows):
        records.append({
            "id": row["id"], "desk": row["desk"], "return_wave": row["return_wave"],
            "items_returned": row["items_returned"], "dwell_seconds": row["dwell_seconds"],
            "slow_component_share": number(posteriors[i]), "survival_probability": number(slower_than[i]),
            "review": bool(posteriors[i] >= 0.65 and slower_than[i] <= params.review_tail),
        })
    return {
        "metrics": {
            "holdout_mixture_log_gain": number(gain),
            "holdout_mean_dwell_seconds": number(np.mean(duration[holdout])),
            "long_duration_flags": sum(record["review"] for record in records),
        },
        "diagnostics": {
            "fit_rows": len(reference), "holdout_rows": len(holdout), "seed": SEED,
            "review_tail": params.review_tail, "iterations": model.n_iter_,
            "components": [{
                "label": "slow" if i == slow else "quick", "median_seconds": number(np.exp(means[i])),
                "log_duration_scale": number(scales[i]), "weight": number(weights[i]),
            } for i in np.argsort(means)],
        },
        "records": records,
    }
