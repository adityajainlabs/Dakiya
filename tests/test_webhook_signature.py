import pytest

from app import config

from .helpers import razorpay_body, sign


async def test_empty_secret_rejects_every_webhook(client, mongo, monkeypatch):
    """If RAZORPAY_WEBHOOK_SECRET is not set, even a signature made with "" must fail."""
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "")
    config.get_settings.cache_clear()
    body = razorpay_body("payment.captured")
    r = await client.post("/webhooks/razorpay", content=body, headers={"X-Razorpay-Signature": sign(body, "")})
    assert r.status_code == 400
    assert await mongo.dakiya.events.count_documents({}) == 0


async def test_good_signature_is_accepted(client, mongo):
    body = razorpay_body("payment.failed")
    r = await client.post("/webhooks/razorpay", content=body, headers={"X-Razorpay-Signature": sign(body)})
    assert r.status_code == 200
    assert await mongo.dakiya.jobs.count_documents({}) == 1


@pytest.mark.parametrize("headers", [
    pytest.param({}, id="missing"),
    pytest.param({"X-Razorpay-Signature": "0" * 64}, id="wrong"),
    pytest.param({"X-Razorpay-Signature": sign(razorpay_body("payment.failed"), "other-secret")},
                 id="signed-with-other-secret"),
    pytest.param({"X-Razorpay-Signature": sign(razorpay_body("payment.captured"))},
                 id="signature-of-another-body"),
])
async def test_bad_signature_is_rejected_and_changes_nothing(client, mongo, headers):
    r = await client.post("/webhooks/razorpay", content=razorpay_body("payment.failed"), headers=headers)
    assert r.status_code == 400
    assert await mongo.dakiya.jobs.count_documents({}) == 0
    assert await mongo.dakiya.events.count_documents({}) == 0
