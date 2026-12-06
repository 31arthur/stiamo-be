"""Every AI job, by name: the stories' jobs and the jobs of gauging a person. Each can be put on its own model and scored on its test set."""

from app.domain.aijobs import Job
from app.domain.insight_jobs import INSIGHT_JOBS
from app.domain.story_jobs import JOBS as STORY_JOBS
from app.domain.planbrief import PLAN_DAY
from app.domain.teaching_jobs import RULE_WORDING

ALL_JOBS: dict[str, Job] = {**STORY_JOBS, **INSIGHT_JOBS, RULE_WORDING.name: RULE_WORDING, PLAN_DAY.name: PLAN_DAY}
