"""Persistent store for AI Autopilot runs and content campaigns."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from fillip_content.errors import CMSNotFoundError
from fillip_content.integrations.storage.exclusive_json import ExclusiveJsonStore
from fillip_content.schemas.autopilot import (
    AutopilotCampaign,
    AutopilotCampaignPost,
    AutopilotCampaignStatus,
    AutopilotPostStatus,
    AutopilotRun,
)
from fillip_content.schemas.social import utcnow

_EMPTY = {"version": 1, "runs": {}, "campaigns": {}}


class AutopilotStore(ExclusiveJsonStore):
    def __init__(self, path: str) -> None:
        super().__init__(path)

    def _read_data(self) -> dict:
        data = self.read(empty=_EMPTY)
        data.setdefault("version", 1)
        if not isinstance(data.get("runs"), dict):
            data["runs"] = {}
        if not isinstance(data.get("campaigns"), dict):
            data["campaigns"] = {}
        return data

    # -------------------------------------------------------------------- runs

    async def get_run(self, run_id: str) -> AutopilotRun | None:
        async with self._exclusive():
            data = self._read_data()
            record = data["runs"].get(run_id)
        if not isinstance(record, dict):
            return None
        return AutopilotRun.model_validate(record)

    async def find_run_by_idempotency(
        self, idempotency_key: str
    ) -> AutopilotRun | None:
        key = (idempotency_key or "").strip()
        if not key:
            return None
        async with self._exclusive():
            data = self._read_data()
            for record in data["runs"].values():
                if not isinstance(record, dict):
                    continue
                if record.get("idempotency_key") == key:
                    return AutopilotRun.model_validate(record)
        return None

    async def list_runs(self, *, limit: int = 20) -> list[AutopilotRun]:
        async with self._exclusive():
            data = self._read_data()
            records = list(data["runs"].values())
        items = [
            AutopilotRun.model_validate(record)
            for record in records
            if isinstance(record, dict)
        ]
        items.sort(key=lambda item: item.created_at, reverse=True)
        return items[: max(1, int(limit))]

    async def create_run(self, run: AutopilotRun) -> tuple[AutopilotRun, bool]:
        """Persist a run, or return an existing match for the same idempotency key."""
        async with self._exclusive():
            data = self._read_data()
            key = (run.idempotency_key or "").strip()
            if key:
                for record in data["runs"].values():
                    if isinstance(record, dict) and record.get("idempotency_key") == key:
                        return AutopilotRun.model_validate(record), False
            data["runs"][run.id] = run.model_dump(mode="json")
            self.write(data)
        return run, True

    async def save_run(self, run: AutopilotRun) -> AutopilotRun:
        async with self._exclusive():
            data = self._read_data()
            data["runs"][run.id] = run.model_dump(mode="json")
            self.write(data)
        return run

    # --------------------------------------------------------------- campaigns

    async def find_campaign_by_idempotency(
        self, idempotency_key: str
    ) -> AutopilotCampaign | None:
        key = (idempotency_key or "").strip()
        if not key:
            return None
        async with self._exclusive():
            data = self._read_data()
            for record in data["campaigns"].values():
                if isinstance(record, dict) and record.get("idempotency_key") == key:
                    return AutopilotCampaign.model_validate(record)
        return None

    async def create_campaign(
        self, campaign: AutopilotCampaign
    ) -> tuple[AutopilotCampaign, bool]:
        async with self._exclusive():
            data = self._read_data()
            key = (campaign.idempotency_key or "").strip()
            if key:
                for record in data["campaigns"].values():
                    if isinstance(record, dict) and record.get("idempotency_key") == key:
                        return AutopilotCampaign.model_validate(record), False
            data["campaigns"][campaign.id] = campaign.model_dump(mode="json")
            self.write(data)
        return campaign, True

    async def get_campaign(self, campaign_id: str) -> AutopilotCampaign | None:
        async with self._exclusive():
            data = self._read_data()
            record = data["campaigns"].get(campaign_id)
        if not isinstance(record, dict):
            return None
        return AutopilotCampaign.model_validate(record)

    async def list_campaigns(
        self,
        *,
        status: AutopilotCampaignStatus | None = None,
        limit: int = 100,
    ) -> list[AutopilotCampaign]:
        async with self._exclusive():
            data = self._read_data()
            records = list(data["campaigns"].values())
        items = [
            AutopilotCampaign.model_validate(record)
            for record in records
            if isinstance(record, dict)
        ]
        if status:
            items = [item for item in items if item.status == status]
        items.sort(key=lambda item: item.created_at, reverse=True)
        return items[: max(1, int(limit))]

    async def mutate_campaign(
        self,
        campaign_id: str,
        mutator: Callable[[AutopilotCampaign], None],
    ) -> AutopilotCampaign | None:
        """Apply a synchronous in-place mutation under the store lock."""
        async with self._exclusive():
            data = self._read_data()
            record = data["campaigns"].get(campaign_id)
            if not isinstance(record, dict):
                return None
            campaign = AutopilotCampaign.model_validate(record)
            mutator(campaign)
            campaign.updated_at = utcnow()
            data["campaigns"][campaign_id] = campaign.model_dump(mode="json")
            self.write(data)
            return campaign

    async def claim_campaign_post(
        self,
        campaign_id: str,
        post_id: str,
        *,
        allowed_statuses: tuple[AutopilotPostStatus, ...] = ("pending",),
        now: datetime | None = None,
    ) -> AutopilotCampaign | None:
        """Atomically move one campaign post to ``generating``.

        Returns the updated campaign copy, or ``None`` when the campaign is not
        active or the post is not claimable (another worker already took it).
        """
        moment = now or utcnow()
        async with self._exclusive():
            data = self._read_data()
            record = data["campaigns"].get(campaign_id)
            if not isinstance(record, dict):
                return None
            campaign = AutopilotCampaign.model_validate(record)
            if campaign.status != "active":
                return None
            post = next((item for item in campaign.posts if item.id == post_id), None)
            if post is None or post.status not in allowed_statuses:
                return None
            post.status = "generating"
            post.attempts += 1
            post.error = ""
            post.updated_at = moment
            campaign.updated_at = moment
            data["campaigns"][campaign_id] = campaign.model_dump(mode="json")
            self.write(data)
            return campaign.model_copy(deep=True)

    async def update_campaign_post(
        self,
        campaign_id: str,
        post: AutopilotCampaignPost,
    ) -> AutopilotCampaign | None:
        async with self._exclusive():
            data = self._read_data()
            record = data["campaigns"].get(campaign_id)
            if not isinstance(record, dict):
                return None
            campaign = AutopilotCampaign.model_validate(record)
            index = next(
                (i for i, item in enumerate(campaign.posts) if item.id == post.id),
                None,
            )
            if index is None:
                raise CMSNotFoundError(
                    f"Campaign post '{post.id}' was not found in campaign '{campaign_id}'."
                )
            campaign.posts[index] = post
            campaign.updated_at = post.updated_at or utcnow()
            data["campaigns"][campaign_id] = campaign.model_dump(mode="json")
            self.write(data)
            return campaign.model_copy(deep=True)
