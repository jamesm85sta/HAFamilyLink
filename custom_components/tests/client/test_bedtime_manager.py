from unittest.mock import AsyncMock

import pytest

from custom_components.familylink.client.models import FamilyLinkTarget
from custom_components.familylink.client.restrictions.bedtime import BedtimeManager
from custom_components.familylink.client.schedule_data_classes import (
    TimeLimitData,
    TimeWindow,
)

# Simple example of potential unit tests.
from custom_components.tests.mock_http_client import MockHTTPClient


@pytest.mark.asyncio
async def test_toggle_bedtime_sends_correct_payload():
    mock_http = MockHTTPClient()

    mock_time_parser = AsyncMock()
    # Mock out the schedule fetch so it returns a valid rule ID
    mock_time_parser.get_schedule.return_value = None
    # TimeLimitData(
    #     bedtime_rule_id="rule_test_123",
    #     bedtime_schedule=[
    #         TimeWindow(
    #             day=1, start=(21, 0), end=(7, 0), slot_id="slot_abc", enabled=True
    #         ),
    #     ],
    # )
    manager = BedtimeManager(
        http_client=mock_http,
        time_parser=mock_time_parser,
        family_mng=None,
        timezone="UTC",
    )

    targets = [FamilyLinkTarget(account_id="child_google_id_789")]

    success = await manager.async_toggle_bedtime_weekly_schedule(
        targets, enable=True, apply_today=False
    )

    assert success is True
    assert mock_http.last_request is not None
    assert mock_http.last_request["method"] == "POST"
    assert (
        "people/child_google_id_789/timeLimit:update" in mock_http.last_request["url"]
    )
    assert mock_http.last_request["params"] == {"$httpMethod": "PUT"}
