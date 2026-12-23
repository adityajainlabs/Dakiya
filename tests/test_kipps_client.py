"""What Dakiya really sends to Kipps when DRY_RUN is off. Shapes were checked against the live API."""
import asyncio
import json

import httpx
import pytest

from app import kipps

from .helpers import PHONE


@pytest.fixture
def api(settings, monkeypatch):
    """A fake Kipps. `known` is the contact that view-details returns; requests are recorded."""
    monkeypatch.setattr(settings, "dry_run", False)
    monkeypatch.setattr(settings, "kipps_api_key", "kp_test.key")
    monkeypatch.setattr(settings, "kipps_whatsapp_agent_uuid", "agent-1")
    state = {"known": None, "requests": []}

    def reply(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        state["requests"].append((request.method, request.url.path, body, request.headers.get("authorization")))
        if request.method == "GET":  # an unknown number is NOT a 404 on Kipps
            return httpx.Response(200, json=state["known"] or {"id": None, "tags": [], "custom_fields": {}})
        return httpx.Response(200, json={"id": "c1"})

    client = kipps.Kipps()
    client.client = httpx.AsyncClient(base_url="https://kipps.test", transport=httpx.MockTransport(reply),
                                      headers=client.client.headers)
    state["kipps"] = client
    return state


async def test_new_contact_is_created_with_api_key_auth(api):
    await api["kipps"].upsert_contact(PHONE, name="Asha Devi Sharma", fields={"order_no": "KI-1"}, tags=["ndr"])
    method, path, body, auth = api["requests"][-1]
    assert (method, path, auth) == ("POST", "/api/v1/contacts/contacts/", "Api-Key kp_test.key")
    assert body == {"phone_number": PHONE, "first_name": "Asha", "last_name": "Devi Sharma",
                    "custom_fields": {"order_no": "KI-1"}, "tags": ["ndr"]}


async def test_existing_contact_keeps_its_old_tags_and_fields(api):
    api["known"] = {"id": "c9", "tags": ["payment-issue"], "custom_fields": {"order_no": "KI-1", "awb": "A1"}}
    await api["kipps"].upsert_contact(PHONE, fields={"delivery_status": "delivered"}, tags=["resolved"])
    method, path, body, _ = api["requests"][-1]
    assert (method, path) == ("PATCH", "/api/v1/contacts/contacts/c9/")
    assert body["tags"] == ["payment-issue", "resolved"]
    assert body["custom_fields"] == {"order_no": "KI-1", "awb": "A1", "delivery_status": "delivered"}


async def test_template_goes_out_with_parameters_and_the_agent(api):
    await api["kipps"].send_template(PHONE, "dakiya_feedback", ["Asha", "KI-1"])
    assert api["requests"][-1][:3] == ("POST", "/integrations/whatsapp-agent/send-template/", {
        "to": PHONE, "template_name": "dakiya_feedback", "parameters": ["Asha", "KI-1"], "agent_uuid": "agent-1"})


async def test_saved_contact_carries_its_sender_token(api, settings, monkeypatch):
    from app.sender import sender_token
    monkeypatch.setattr(settings, "sender_token_secret", "test-sender-secret")
    await api["kipps"].upsert_contact(PHONE, fields={"order_no": "KI-1"})
    assert api["requests"][-1][2]["custom_fields"] == {"order_no": "KI-1", "dakiya_token": sender_token(PHONE)}


async def test_templates_can_stay_off_while_contacts_are_live(api, settings, monkeypatch):
    monkeypatch.setattr(settings, "send_templates", False)
    assert await api["kipps"].send_template(PHONE, "dakiya_order_shipped", ["A", "KI-1"]) == {"dry_run": True}
    assert api["requests"] == []


async def test_background_save_answers_first_and_still_saves(api, settings, monkeypatch):
    monkeypatch.setattr(settings, "kipps_save_in_background", True)
    client = api["kipps"]
    assert await client.upsert_contact(PHONE, fields={"order_no": "KI-1"}, tags=["ndr"]) == {"queued": True}
    await asyncio.gather(*client._tasks)
    assert api["requests"][-1][:2] == ("POST", "/api/v1/contacts/contacts/")
