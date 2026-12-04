"""Judge sessions with one pinned approved model and compare prompt signs."""
import math

from scipy.integrate import quad
from scipy.stats import beta as beta_distribution

from src.enums import Sign


SLOW_POSTERIOR_MIN = 0.65
PROBABILITY_FLOOR = 0.1
PRIOR = 1.0


def pin_model(report):
    """Snapshot the approved mixture so every session is judged identically."""
    try:
        diagnostics = report["diagnostics"]
        components = diagnostics["components"]
        review_tail = float(diagnostics["review_tail"])
        labels = {component["label"] for component in components}
    except (KeyError, TypeError) as error:
        raise ValueError("The approved report does not carry a reusable duration model.") from error
    if len(components) != 2 or labels != {"quick", "slow"}:
        raise ValueError("The approved report does not carry a reusable duration model.")
    pinned = []
    for component in components:
        median = float(component["median_seconds"])
        scale = float(component["log_duration_scale"])
        weight = float(component["weight"])
        if median <= 0 or scale <= 0 or not 0 < weight < 1:
            raise ValueError("The approved model components are not reusable.")
        pinned.append({
            "label": component["label"], "mean_log": math.log(median),
            "scale_log": scale, "weight": weight,
        })
    return {"review_tail": review_tail, "components": pinned}


def _normal_pdf(z):
    return math.exp(-0.5 * z * z) / math.sqrt(2.0 * math.pi)


def _normal_cdf(z):
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def classify(model, dwell_seconds):
    """Judge one dwell with the pinned model, mirroring domain.algorithm."""
    point = math.log(dwell_seconds)
    densities = []
    survivals = []
    for component in model["components"]:
        z = (point - component["mean_log"]) / component["scale_log"]
        densities.append(component["weight"] * _normal_pdf(z) / component["scale_log"])
        survivals.append(component["weight"] * (1.0 - _normal_cdf(z)))
    slow = next(i for i, component in enumerate(model["components"]) if component["label"] == "slow")
    posterior_slow = densities[slow] / sum(densities)
    survival = sum(survivals)
    return {
        "slow_component_share": round(posterior_slow, 6),
        "survival_probability": round(survival, 6),
        "long_dwell": bool(posterior_slow >= SLOW_POSTERIOR_MIN and survival <= model["review_tail"]),
    }


def allocation_probability(outcomes):
    """Posterior probability the new sign long-dwells less, clipped so both stay drawable."""
    long_new = sum(1 for sign, flag in outcomes if sign == Sign.NEW and flag)
    total_new = sum(1 for sign, _flag in outcomes if sign == Sign.NEW)
    long_old = sum(1 for sign, flag in outcomes if sign == Sign.OLD and flag)
    total_old = sum(1 for sign, _flag in outcomes if sign == Sign.OLD)
    a_new, b_new = PRIOR + long_new, PRIOR + total_new - long_new
    a_old, b_old = PRIOR + long_old, PRIOR + total_old - long_old
    probability, _ = quad(
        lambda t: beta_distribution.pdf(t, a_old, b_old) * beta_distribution.cdf(t, a_new, b_new),
        0.0, 1.0, epsabs=1e-10,
    )
    return round(min(1.0 - PROBABILITY_FLOOR, max(PROBABILITY_FLOOR, probability)), 6)


def effect(sessions):
    """Inverse-propensity weighted long-dwell rates per sign over eligible sessions.

    Sessions that could only draw the old sign carry no randomization, so they
    are excluded. Recorded sign swaps never change the assigned sign used here.
    """
    eligible = [session for session in sessions if session["eligible"]]
    ready = [session for session in eligible if session["long_dwell"] is not None]
    report = {
        "eligible_sessions": len(eligible),
        "pending_outcomes": len(eligible) - len(ready),
        "excluded_sessions": len(sessions) - len(eligible),
        "swapped_sessions": sum(
            1 for session in sessions
            if session["actual_sign"] is not None and session["actual_sign"] != session["assigned_sign"]
        ),
        "signs": {},
        "adjusted_long_dwell_reduction": None,
        "unadjusted_long_dwell_reduction": None,
    }
    adjusted = {}
    unadjusted = {}
    for sign in (Sign.NEW, Sign.OLD):
        group = [session for session in ready if session["assigned_sign"] == sign]
        weight_total = sum(1.0 / session["propensity"] for session in group)
        long_dwells = sum(1 for session in group if session["long_dwell"])
        weighted_longs = sum(1.0 / session["propensity"] for session in group if session["long_dwell"])
        adjusted[sign] = weighted_longs / weight_total if group else None
        unadjusted[sign] = long_dwells / len(group) if group else None
        report["signs"][sign.value] = {
            "sessions": len(group),
            "long_dwells": long_dwells,
            "weight_total": round(weight_total, 6),
            "adjusted_long_dwell_rate": None if adjusted[sign] is None else round(adjusted[sign], 6),
            "unadjusted_long_dwell_rate": None if unadjusted[sign] is None else round(unadjusted[sign], 6),
        }
    if adjusted[Sign.NEW] is not None and adjusted[Sign.OLD] is not None:
        report["adjusted_long_dwell_reduction"] = round(adjusted[Sign.OLD] - adjusted[Sign.NEW], 6)
        report["unadjusted_long_dwell_reduction"] = round(unadjusted[Sign.OLD] - unadjusted[Sign.NEW], 6)
    return report
