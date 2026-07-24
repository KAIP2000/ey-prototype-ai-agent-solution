import os
from typing import Any

from app.evaluations.repository import EvaluationCenterRepository


class LangSmithDatasetSync:
    def __init__(self, repository: EvaluationCenterRepository):
        self.repository = repository

    @property
    def enabled(self) -> bool:
        return bool(os.getenv("LANGSMITH_API_KEY"))

    async def push_all(self) -> dict[str, Any]:
        if not self.enabled:
            return {"status": "not_configured", "datasets": 0}
        from langsmith import Client
        client = Client()
        synced = 0
        pool = await self.repository.pool()
        for summary in await self.repository.datasets():
            detail = await self.repository.dataset(summary["id"])
            try:
                try:
                    remote = client.read_dataset(dataset_name=detail["name"])
                except Exception:
                    remote = client.create_dataset(
                        dataset_name=detail["name"],
                        description=detail["description"],
                    )
                remote_examples = {
                    str(item.metadata.get("stable_id")): item
                    for item in client.list_examples(dataset_id=remote.id)
                    if isinstance(getattr(item, "metadata", None), dict)
                }
                new_examples = []
                for entry in detail["entries"]:
                    if entry["stable_id"] in remote_examples:
                        continue
                    new_examples.append({
                        "inputs": entry["inputs"], "outputs": entry["expected"],
                        "metadata": {
                            **entry["metadata"], "stable_id": entry["stable_id"],
                            "local_dataset_version": detail["version"],
                        },
                    })
                if new_examples:
                    client.create_examples(dataset_id=remote.id, examples=new_examples)
                await pool.execute(
                    "UPDATE eval_datasets SET langsmith_dataset_id=$2,"
                    "langsmith_status='synced',last_synced_at=NOW() WHERE id=$1",
                    detail["id"], str(remote.id),
                )
                synced += 1
            except Exception:
                await pool.execute(
                    "UPDATE eval_datasets SET langsmith_status='error' WHERE id=$1",
                    detail["id"],
                )
        return {"status": "synced", "datasets": synced}

    async def pull(self, dataset_id: int, actor: str) -> dict[str, Any]:
        if not self.enabled:
            return {"status": "not_configured", "imported": 0}
        from langsmith import Client
        client = Client()
        detail = await self.repository.dataset(dataset_id)
        remote = client.read_dataset(dataset_name=detail["name"])
        local_ids = {entry["stable_id"] for entry in detail["entries"]}
        imported = 0
        from app.evaluations.schemas import DatasetEntryCreate
        for example in client.list_examples(dataset_id=remote.id):
            metadata = dict(example.metadata or {})
            stable_id = str(metadata.get("stable_id") or example.id)
            if stable_id in local_ids:
                continue
            await self.repository.add_entry(
                dataset_id,
                DatasetEntryCreate(
                    inputs=dict(example.inputs or {}),
                    expected=dict(example.outputs or {}),
                    metadata={**metadata, "pulled_from_langsmith": True},
                ),
                actor,
            )
            imported += 1
        return {"status": "pulled", "imported": imported}
