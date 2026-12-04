"""Input contract for 会议物资返还台长停留复看."""
from pydantic import BaseModel, ConfigDict, Field


SLUG = 'yangyang-badge-return-lognormal'
TITLE = '会议物资返还台长停留复看'
METHOD = '两成分对数正态混合密度'
TEAM = '渡桥公共会议服务中心四人返还流程组，轮值六个返还工位'
WORKFLOW = '返还访客仅留下站点时段、停留时长及经手物品件数。均值把快速单件交回和讲解后多件归还揉在一起，少量长停留的工位又易被重复指派观察。'
DOWNSTREAM = '根据拟合慢成分、尾概率和真实时长汇总站点时段，给引导领班交出可复看工位与对应的单件或多件情景。'
RESOURCE = 'meeting-return-desk-dwell'
SAMPLE_FILE = 'duqiao-return-desk-D61.csv'
MIN_ROWS = 35


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    desk: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    return_wave: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    items_returned: int = Field(ge=1, le=16)
    dwell_seconds: float = Field(ge=1, le=3600)


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    review_tail: float = Field(0.12, ge=0.05, le=0.22)


def normalize(rows):
    identifiers = {row["id"] for row in rows}
    if len(identifiers) != len(rows):
        raise ValueError("Observation IDs must be unique within a batch.")
    return rows


RULE = {"metric": 'holdout_mixture_log_gain', "operator": '>=', "threshold": 0.045,
        "success_action": 'release_badge_desk_observations', "fallback_action": 'collect_more_desk_duration_examples'}


def handoff(result):
    value = result["metrics"][RULE["metric"]]
    eligible = value >= RULE["threshold"]
    return {
        **RULE, "observed": value, "eligible": eligible,
        "action": RULE["success_action"] if eligible else RULE["fallback_action"],
        "review_ids": [row["id"] for row in result["records"] if row["review"]],
    }
