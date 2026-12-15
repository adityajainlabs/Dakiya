"""Thin client for the Kipps.AI API.

Endpoints come from https://backend.kipps.ai/api/schema/ :
  Contacts : /api/v1/contacts/contacts/ (create, update), /api/v1/contacts/view-details/{phone}/
  Template : /integrations/whatsapp-agent/send-template/
  Campaign : /campaign/webhook/{campaign_uuid}/inbound/

VERIFY: the exact JSON shape for contact custom fields and tags is not documented in the
schema we could read. Run scripts/probe_kipps.py once, then fix `_contact_payload` below.
"""
from typing import Any

import httpx

from .config import get_settings
from .utils import log


class KippsError(RuntimeError):
    pass


class Kipps:
    def __init__(self) -> None:
        s = get_settings()
        self.s = s
        self.client = httpx.AsyncClient(
            base_url=s.kipps_base_url,
            timeout=20,
            headers={
                "Authorization": f"{s.kipps_auth_prefix} {s.kipps_api_key}".strip(),
                "X-Organization-ID": s.kipps_org_id,
                "Content-Type": "application/json",
            },
        )

    async def _req(self, method: str, path: str, **kw) -> Any:
        r = await self.client.request(method, path, **kw)
        if r.status_code == 404:
            return None
        if r.status_code >= 400:
            raise KippsError(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
        return r.json() if r.content else {}

    # ---------- Contacts (SAVE) ----------
    async def get_contact(self, phone: str) -> dict | None:
        return await self._req("GET", f"/api/v1/contacts/view-details/{phone}/")

    def _contact_payload(self, phone: str, name: str | None, fields: dict, tags: list[str]) -> dict:
        # VERIFY against a real contact from probe_kipps.py
        body: dict[str, Any] = {"phone_number": phone, "custom_fields": fields}
        if name:
            body["name"] = name
        if tags:
            body["tags"] = tags
        return body

    async def upsert_contact(
        self, phone: str, name: str | None = None, fields: dict | None = None, tags: list[str] | None = None
    ) -> dict:
        """Create the contact if missing, otherwise patch it. Tags are added, not replaced."""
        fields, tags = fields or {}, tags or []
        if self.s.dry_run:
            log.info("[DRY_RUN] upsert contact %s fields=%s tags=%s", phone, fields, tags)
            return {"dry_run": True}

        existing = await self.get_contact(phone)
        if not existing:
            return await self._req(
                "POST", "/api/v1/contacts/contacts/", json=self._contact_payload(phone, name, fields, tags)
            )
        contact_id = existing.get("id") or existing.get("uuid")
        old_tags = [t.get("name", t) if isinstance(t, dict) else t for t in existing.get("tags", [])]
        merged_tags = sorted(set(old_tags) | set(tags))
        return await self._req(
            "PATCH",
            f"/api/v1/contacts/contacts/{contact_id}/",
            json=self._contact_payload(phone, name, fields, merged_tags),
        )

    async def assign_contact(self, phone: str, assignee_id: Any) -> dict | None:
        """Human handoff: set the contact's assignee (an org member id)."""
        if self.s.dry_run:
            log.info("[DRY_RUN] assign %s -> %s", phone, assignee_id)
            return None
        existing = await self.get_contact(phone)
        if not existing:
            return None
        cid = existing.get("id") or existing.get("uuid")
        return await self._req("PATCH", f"/api/v1/contacts/contacts/{cid}/", json={"assignee": assignee_id})

    # ---------- WhatsApp (ACTION) ----------
    async def send_template(self, phone: str, template: str, params: list[str] | dict | None = None) -> dict:
        """Positional templates take a list ({{1}}, {{2}}); named templates take a dict."""
        if isinstance(params, dict):
            body_params: Any = [{"name": k, "value": str(v)} for k, v in params.items()]
        else:
            body_params = [str(p) for p in (params or [])]
        payload = {"to": phone, "template_name": template, "body": body_params}
        if self.s.kipps_whatsapp_agent_uuid:
            payload["agent_uuid"] = self.s.kipps_whatsapp_agent_uuid
        if self.s.dry_run:
            log.info("[DRY_RUN] template %s -> %s %s", template, phone, body_params)
            return {"dry_run": True}
        return await self._req("POST", "/integrations/whatsapp-agent/send-template/", json=payload)

    async def trigger_campaign(self, campaign_uuid: str, data: dict[str, Any]) -> dict:
        """Push one person into a Kipps campaign workflow. Values must be strings."""
        body = {k: str(v) for k, v in data.items()}
        if self.s.dry_run:
            log.info("[DRY_RUN] campaign %s <- %s", campaign_uuid, body)
            return {"dry_run": True}
        return await self._req("POST", f"/campaign/webhook/{campaign_uuid}/inbound/", json=body)


_kipps: Kipps | None = None


def kipps() -> Kipps:
    global _kipps
    if _kipps is None:
        _kipps = Kipps()
    return _kipps
