"""A create whose follow-up fetch fails must not look like a failed create."""

import httpcore2
import httpx
import pytest
import pytest_asyncio
import respx

from hyperping import HyperpingAPIError, HyperpingCreateUnconfirmedError
from hyperping._async_client import AsyncHyperpingClient
from hyperping.client import HyperpingClient, RetryConfig
from hyperping.endpoints import API_BASE, Endpoint
from hyperping.models import (
    IncidentCreate,
    IncidentType,
    LocalizedText,
    MaintenanceCreate,
)


@pytest_asyncio.fixture
async def async_client() -> AsyncHyperpingClient:
    c = AsyncHyperpingClient(
        api_key="sk_test_key", base_url=API_BASE, retry_config=RetryConfig(max_retries=0)
    )
    yield c
    await c.close()


def _incident() -> IncidentCreate:
    return IncidentCreate(
        title=LocalizedText(en="Down"),
        text=LocalizedText(en="Investigating"),
        type=IncidentType.INCIDENT,
        statuspages=["sp_1"],
    )


def _maintenance() -> MaintenanceCreate:
    return MaintenanceCreate(
        name="Window",
        start_date="2024-01-20T00:00:00Z",
        end_date="2024-01-20T02:00:00Z",
        monitors=["mon_1"],
    )


def _mock(endpoint: str, uuid: str, get_status: int) -> tuple[respx.Route, respx.Route]:
    post = respx.post(f"{API_BASE}{endpoint}").mock(
        return_value=httpx.Response(201, json={"message": "ok", "uuid": uuid})
    )
    get = respx.get(f"{API_BASE}{endpoint}/{uuid}").mock(
        return_value=httpx.Response(get_status, json={"error": "boom"})
    )
    return post, get


@respx.mock
def test_create_incident_followup_failure_carries_uuid(client: HyperpingClient) -> None:
    post, _ = _mock(Endpoint.INCIDENTS, "inci_new", 503)
    with pytest.raises(HyperpingCreateUnconfirmedError) as exc:
        client.create_incident(_incident())
    assert exc.value.uuid == "inci_new"
    assert exc.value.resource == "incident"
    assert isinstance(exc.value, HyperpingAPIError)
    assert isinstance(exc.value.__cause__, HyperpingAPIError)
    assert post.call_count == 1


@respx.mock
def test_create_maintenance_followup_failure_carries_uuid(client: HyperpingClient) -> None:
    post, _ = _mock(Endpoint.MAINTENANCE, "mw_new", 500)
    with pytest.raises(HyperpingCreateUnconfirmedError) as exc:
        client.create_maintenance(_maintenance())
    assert exc.value.uuid == "mw_new"
    assert exc.value.resource == "maintenance"
    assert post.call_count == 1


@respx.mock
@pytest.mark.asyncio
async def test_async_create_incident_followup_failure_carries_uuid(
    async_client: AsyncHyperpingClient,
) -> None:
    post, _ = _mock(Endpoint.INCIDENTS, "inci_new", 503)
    with pytest.raises(HyperpingCreateUnconfirmedError) as exc:
        await async_client.create_incident(_incident())
    assert exc.value.uuid == "inci_new"
    assert post.call_count == 1


@respx.mock
@pytest.mark.asyncio
async def test_async_create_maintenance_followup_failure_carries_uuid(
    async_client: AsyncHyperpingClient,
) -> None:
    post, _ = _mock(Endpoint.MAINTENANCE, "mw_new", 500)
    with pytest.raises(HyperpingCreateUnconfirmedError) as exc:
        await async_client.create_maintenance(_maintenance())
    assert exc.value.uuid == "mw_new"
    assert post.call_count == 1


@respx.mock
def test_create_incident_post_failure_is_not_wrapped(client: HyperpingClient) -> None:
    """If the POST itself fails nothing was created: keep the original error."""
    respx.post(f"{API_BASE}{Endpoint.INCIDENTS}").mock(
        return_value=httpx.Response(503, json={"error": "down"})
    )
    with pytest.raises(HyperpingAPIError) as exc:
        client.create_incident(_incident())
    assert not isinstance(exc.value, HyperpingCreateUnconfirmedError)


@respx.mock
def test_create_incident_posts_exactly_once_on_timeout(client: HyperpingClient) -> None:
    """Regression for the duplicate-incident report: default retries never replay a POST."""
    c = HyperpingClient(
        api_key="sk_test_key", base_url=API_BASE, retry_config=RetryConfig(max_retries=3)
    )
    post = respx.post(f"{API_BASE}{Endpoint.INCIDENTS}").mock(
        side_effect=httpcore2.ReadTimeout("t")
    )
    try:
        with pytest.raises(HyperpingAPIError):
            c.create_incident(_incident())
    finally:
        c.close()
    assert post.call_count == 1
