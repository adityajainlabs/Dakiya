"""Thin client for the Kipps.AI API.

Checked against the live API and https://backend.kipps.ai/api/schema/ on 22 Dec 2026:
  Auth     : header `Authorization: Api-Key <key>` ("Bearer" is for dashboard logins and gives 401)
  Contacts : POST /api/v1/contacts/contacts/ and PATCH .../{id}/ take
             first_name, last_name, phone_number, tags (list of tag NAMES), custom_fields (name -> value)
  Lookup   : GET /api/v1/contacts/view-details/{phone}/ answers 200 with "id": null for an unknown number
  Template : POST /integrations/whatsapp-agent/send-template/ takes to, template_name, parameters, agent_uuid
  Campaign : POST /campaign/webhook/{campaign_uuid}/inbound/

  PATCH    : custom_fields are MERGED (a field is cleared only by sending null); tags are REPLACED.
             So upsert_contact reads the old tags first and sends old + new together.

  Sender   : Kipps does NOT tell an API Function who is chatting; the LLM passes the number. So every
             contact we save also gets a `dakiya_token` field, which /tools/* check. See app/sender.py.

VERIFY: the shape of `parameters` (the schema allows anything). It can only be tested once a real
template is approved.
"""
import asyncio
from typing import Any

import httpx

from .sender import TOKEN_FIELD, sender_token
from .config import get_settings
from .utils import log


class KippsError(RuntimeError):
    pass


class Kipps:
    def __init__(self) -> None:
        s = get_settings()
        self.s = s
        headers = {"Authorization": f"{s.kipps_auth_prefix} {s.kipps_api_key}".strip(),
                   "Content-Type": "application/json"}
        if s.kipps_org_id:  # the key already belongs to one organisation, so this is optional
            headers["X-Organization-ID"] = s.kipps_org_id
        self.client = httpx.AsyncClient(base_url=s.kipps_base_url, timeout=20, headers=headers)
        self._tasks: set[asyncio.Task] = set()        # keeps background saves alive until they finish
        self._locks: dict[str, asyncio.Lock] = {}

    async def _req(self, method: str, path: str, **kw) -> Any:
        r = await self.client.request(method, path, **kw)
        if r.status_code == 404:
            return None
        if r.status_code >= 400:
            raise KippsError(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
        return r.json() if r.content else {}

    # ---------- Contacts (SAVE) ----------
    async def get_contact(self, phone: str) -> dict | None:
        contact = await self._req("GET", f"/api/v1/contacts/view-details/{phone}/")
        return contact if contact and contact.get("id") else None  # unknown number: 200 with "id": null

    def _contact_payload(self, phone: str, name: str | None, fields: dict, tags: list[str]) -> dict:
        body: dict[str, Any] = {"phone_number": phone}
        if fields:
            body["custom_fields"] = fields
        if name:
            first, _, last = name.strip().partition(" ")
            body["first_name"] = first
            if last:
                body["last_name"] = last
        if tags:
            body["tags"] = tags
        return body

    async def upsert_contact(
        self, phone: str, name: str | None = None, fields: dict | None = None, tags: list[str] | None = None
    ) -> dict:
        """Create the contact if missing, otherwise patch it. Tags and fields are added, never removed."""
        fields, tags = fields or {}, tags or []
        if self.s.dry_run:
            log.info("[DRY_RUN] upsert contact %s fields=%s tags=%s", phone, fields, tags)
            return {"dry_run": True}
        if self.s.kipps_save_in_background:
            # One Kipps call takes 3-6 s and a save needs two. An agent waiting on a tool gives up before
            # that, so the save runs after we answer. Saves for one contact still run one after another.
            task = asyncio.create_task(self._save_later(phone, name, fields, tags))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
            return {"queued": True}
        return await self._save(phone, name, fields, tags)

    async def _save_later(self, phone: str, name: str | None, fields: dict, tags: list[str]) -> None:
        async with self._locks.setdefault(phone, asyncio.Lock()):
            try:
                await self._save(phone, name, fields, tags)
            except Exception:  # nobody awaits this task, so say it here
                log.exception("Kipps contact save failed for a contact")

    async def _save(self, phone: str, name: str | None, fields: dict, tags: list[str]) -> dict:
        if self.s.sender_token_secret:  # lets the agent prove later that it is talking to this contact
            fields = {**fields, TOKEN_FIELD: sender_token(phone)}
        existing = await self.get_contact(phone)
        if not existing:
            return await self._req(
                "POST", "/api/v1/contacts/contacts/", json=self._contact_payload(phone, name, fields, tags)
            )
        old_tags = [t.get("name", t) if isinstance(t, dict) else t for t in existing.get("tags") or []]
        merged_tags = sorted(set(old_tags) | set(tags))
        merged_fields = {**(existing.get("custom_fields") or {}), **fields}
        return await self._req(
            "PATCH",
            f"/api/v1/contacts/contacts/{existing['id']}/",
            json=self._contact_payload(phone, name, merged_fields, merged_tags),
        )

    async def assign_contact(self, phone: str, assignee_id: Any) -> dict | None:
        """Human handoff: set the contact's assignee (an org member id)."""
        if self.s.dry_run:
            log.info("[DRY_RUN] assign %s -> %s", phone, assignee_id)
            return None
        existing = await self.get_contact(phone)
        if not existing:
            return None
        return await self._req("PATCH", f"/api/v1/contacts/contacts/{existing['id']}/", json={"assignee": assignee_id})

    # ---------- WhatsApp (ACTION) ----------
    async def send_template(self, phone: str, template: str, params: list[str] | dict | None = None) -> dict:
        """Positional templates take a list ({{1}}, {{2}}); named templates take a dict."""
        if isinstance(params, dict):
            body_params: Any = [{"name": k, "value": str(v)} for k, v in params.items()]
        else:
            body_params = [str(p) for p in (params or [])]
        payload = {"to": phone, "template_name": template, "parameters": body_params}
        if self.s.kipps_whatsapp_agent_uuid:
            payload["agent_uuid"] = self.s.kipps_whatsapp_agent_uuid
        if self.s.dry_run or not self.s.send_templates:
            # SEND_TEMPLATES=false: contacts are live but templates wait (e.g. for Meta's approval)
            log.info("[%s] template %s -> %s %s", "DRY_RUN" if self.s.dry_run else "TEMPLATES_OFF",
                     template, phone, body_params)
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
