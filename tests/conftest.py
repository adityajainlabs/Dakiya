"""Shared test setup. Nothing here touches a real database, the network or your .env file."""
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest
from mongomock_motor import AsyncMongoMockClient

from app import config, db, jobs, kipps, razorpay
from app.main import app
from app.utils import now as real_now

TOOL_KEY = "test-tool-key"
WEBHOOK_SECRET = "test-webhook-secret"


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    """Fixed settings. Ignores .env and OS variables, so real keys can never leak into a test.
    Fixtures that read settings must list `settings` as an argument, so that this one runs first."""
    monkeypatch.setitem(config.Settings.model_config, "env_file", None)
    for name in config.Settings.model_fields:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)
    test_values = {
        "STORE_DB_NAME": "store_test",
        "DAKIYA_DB_NAME": "dakiya_test",
        "RAZORPAY_WEBHOOK_SECRET": WEBHOOK_SECRET,
        "TOOLS_API_KEY": TOOL_KEY,
        "STORE_RETRY_URL_TEMPLATE": "https://shop.test/orders/{order_number}",
        "PAYMENT_CHECK_DELAY_MIN": "15",
        "PAYMENT_FOLLOWUP_DELAY_HOURS": "6",
        "DRY_RUN": "true",
    }
    for name, value in test_values.items():
        monkeypatch.setenv(name, value)
    config.get_settings.cache_clear()
    yield config.get_settings()
    config.get_settings.cache_clear()


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    """Any real HTTP call fails the test loudly. Fakes use their own transport, so they still work."""
    async def refuse(self, request):
        raise AssertionError(f"test tried to use the network: {request.method} {request.url}")
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refuse)


@pytest.fixture(autouse=True)
def mongo(settings, monkeypatch):
    """In-memory Mongo, new for every test. Returns the store's orders and Dakiya's own DB."""
    monkeypatch.setattr(db, "_store_client", AsyncMongoMockClient(tz_aware=True))
    monkeypatch.setattr(db, "_dakiya_client", AsyncMongoMockClient(tz_aware=True))
    return SimpleNamespace(orders=db.store_orders(), dakiya=db.dakiya_db())


@pytest.fixture
def clock(monkeypatch):
    """A clock we can move forward, so a 6 hour wait takes no time in a test."""
    class Clock:
        current = real_now()

        def advance(self, **delta):
            self.current += timedelta(**delta)

    c = Clock()
    monkeypatch.setattr(jobs, "now", lambda: c.current)
    monkeypatch.setattr(db, "now", lambda: c.current)
    return c


@pytest.fixture(autouse=True)
def sent(settings, monkeypatch):
    """Records what Dakiya would send to Kipps. The real client still runs, with DRY_RUN on."""
    log = SimpleNamespace(templates=[], contacts=[])

    class RecordingKipps(kipps.Kipps):
        async def send_template(self, phone, template, params=None):
            log.templates.append((phone, template, params))
            return await super().send_template(phone, template, params)

        async def upsert_contact(self, phone, name=None, fields=None, tags=None):
            log.contacts.append({"phone": phone, "fields": fields or {}, "tags": tags or []})
            return await super().upsert_contact(phone, name, fields, tags)

    monkeypatch.setattr(kipps, "_kipps", RecordingKipps())
    return log


@pytest.fixture(autouse=True)
def razorpay_payments(monkeypatch):
    """Fake Razorpay API. Append {"status": "captured"} to the list to mark the order as paid."""
    payments = [{"status": "failed"}]

    def reply(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": payments})

    monkeypatch.setattr(razorpay, "_client", lambda: httpx.AsyncClient(
        base_url="https://razorpay.test/v1", transport=httpx.MockTransport(reply)))
    return payments


@pytest.fixture
async def client():
    """Calls the FastAPI app in memory. Startup does not run, so there is no background worker."""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c
