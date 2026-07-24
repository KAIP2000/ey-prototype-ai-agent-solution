import asyncio

from app.config import settings
from app.dev.evaluator import BuiltInRegressionEvaluator, EvaluationRunner
from app.dev.repository import PostgresControlPlane
from app.evaluations.repository import EvaluationCenterRepository


async def main() -> None:
    repository = PostgresControlPlane(settings.database_url)
    evaluation_center = EvaluationCenterRepository(settings.database_url)
    await repository.bootstrap()
    try:
        runner = EvaluationRunner(
            repository, BuiltInRegressionEvaluator(check_mcp_contract=True),
        )
        while True:
            processed = await runner.process_next()
            await evaluation_center.purge_expired_traces()
            if not processed:
                await asyncio.sleep(2)
    finally:
        await evaluation_center.close()
        await repository.close()


if __name__ == "__main__":
    asyncio.run(main())
