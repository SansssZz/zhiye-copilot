"""An optional local worker. Messages carry the split name, never chat content."""

from pathlib import Path
from uuid import uuid4
from celery import Celery
from scripts.eval_core import run

app = Celery("zhiye", broker="redis://127.0.0.1:6379/9")
app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    task_default_queue="zhiye_core_eval",
)


@app.task(name="zhiye.offline_eval", ignore_result=True)
def evaluate(split):
    if split not in ("dev", "holdout"):
        raise ValueError("Unknown split")
    run(Path("data/eval") / uuid4().hex, split)
