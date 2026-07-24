import asyncio

from app.config import settings
from app.dev.repository import PostgresControlPlane
from app.evaluations.evaluator import DatasetEvaluationEngine
from app.evaluations.langsmith import LangSmithDatasetSync
from app.evaluations.repository import EvaluationCenterRepository


async def main() -> None:
    repository = EvaluationCenterRepository(settings.database_url)
    control_plane = PostgresControlPlane(settings.database_url)
    try:
        await control_plane.bootstrap()
        counts = await repository.seed()
        await repository.fail_orphaned_startup_runs()
        baselines = await repository.baselines()
        if not baselines:
            active = await control_plane.active()
            run = await repository.create_run(
                "system", ["router", "skill", "mcp"], "startup", active.id,
            )
            await DatasetEvaluationEngine(repository).execute(
                run["id"], active.configuration, create_baseline=True,
            )
        # External synchronization is best-effort and never blocks the local
        # baseline or application startup.
        try:
            await LangSmithDatasetSync(repository).push_all()
        except Exception as exc:
            print(f"LangSmith sync deferred: {type(exc).__name__}")
        print(
            "Evaluation Center ready: "
            + ", ".join(f"{name}={count}" for name, count in counts.items()),
        )
    finally:
        await repository.close()
        await control_plane.close()


if __name__ == "__main__":
    asyncio.run(main())
