import asyncio
import json
import statistics
from pathlib import Path

from ragas.dataset_schema import SingleTurnSample
from ragas.metrics._context_precision import IDBasedContextPrecision
from ragas.metrics._context_recall import IDBasedContextRecall


async def main():
    results = json.loads(Path("data/ranking.json").read_text())
    for run in results:
        for name, metric in [
            ("recall5", IDBasedContextRecall()),
            ("precision5", IDBasedContextPrecision()),
        ]:
            scores = [
                await metric.single_turn_ascore(
                    SingleTurnSample(
                        retrieved_context_ids=r["top"],
                        reference_context_ids=[r["gold"]],
                    )
                )
                for r in run["rows"]
            ]
            run[name] = round(statistics.mean(scores), 4)
    Path("versions/retrieval.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2)
    )


asyncio.run(main())
