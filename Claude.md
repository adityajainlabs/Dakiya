# CLAUDE.md: Dakiya

Read this first in every session.

## What this project is
**Dakiya** is a WhatsApp post-purchase support agent for small Indian prepaid D2C stores, built on
**Kipps.AI** for the Kipps.AI Agentic AI Hackathon, Season 2 (Customer Support track).
It handles: payment failed recovery, order tracking, failed delivery (NDR) rescue, returns, and escalation to a human.

**Deadline: 23 Dec 2026 (extended by Kipps from 20 Dec).** Submission = working demo + video (max 5 min) + public GitHub repo
with a README that explains how Kipps.AI is used, plus an architecture diagram.

## Hackathon rules that shape the code
- Must use **both** Kipps Contacts (CMS) and the Kipps WhatsApp Agent.
- Every flow shows **SAVE → ACTION → FOLLOW-UP**.
- Judged on: problem clarity, workflow depth (steps + decision logic), meaningful use of Contacts and the
  WhatsApp agent, feasibility, escalation/handoff design. Bonus: Indian language support, reporting genuine
  security issues.
- Work must be original and built during build week.

## Demo setup (important)
We do **not** connect to the real client store. The demo runs on a **sandbox store**:
- Orders: our own MongoDB (seeded with demo orders; customer phone = the developer's own number)
- Payments: Razorpay **test mode**
- Courier: a **mock Delhivery** inside this app (same response shape), controllable from a demo panel
Switching to a real store should only need `.env` changes.

## Architecture
- `app/` FastAPI backend. It does only what Kipps cannot: Razorpay, courier, store data, scheduled follow-ups.
- Kipps does the conversation (Flow agent + AI agents), contact tags/fields, and human handoff.
- Kipps AI agents call our backend through **API Functions** → `app/routes/tools.py` (`/tools/*`, protected by `X-Tool-Key`).
- Proactive messages go out through Kipps WhatsApp templates (`app/kipps.py: send_template`).
- Follow-ups are Mongo-backed jobs (`app/jobs.py`), so they survive restarts.
- Every step is logged with `log_event` (Dakiya DB, `events` collection); `/stats` shows counts for the demo.

Kipps API facts we know (from `https://backend.kipps.ai/api/schema/?format=json`):
- Auth header: `Authorization: Api-Key <key>` (checked live; `Bearer` gives 401). `X-Organization-ID` is optional.
- Contacts: `/api/v1/contacts/contacts/` (POST, PATCH `{id}/`) with `first_name`, `last_name`, `phone_number`,
  `tags` (tag names), `custom_fields` (name → value). `/api/v1/contacts/view-details/{phone}/` returns
  `"id": null` for an unknown number. Custom fields `/api/v1/contacts/custom-fields/`, tags `/api/v1/contacts/tags/`
- Send template: `POST /integrations/whatsapp-agent/send-template/` with `to`, `template_name`, `parameters`, `agent_uuid`
- Campaign trigger: `POST /campaign/webhook/{campaign_uuid}/inbound/` (free-form string key/values)
- PATCH on a contact (checked live): `custom_fields` are merged (send `null` to clear one), `tags` are replaced.
- Still **not confirmed**: the shape of `parameters` in send-template.

## Rules for working in this repo
1. **One task at a time.** Do only what the current prompt asks. Keep changes small.
2. **Explain every change in simple Hinglish** after doing it: what changed, why, and how to test it.
   The developer is learning from this and must be able to explain every part in the demo.
3. **Never** commit or push unless asked. Never print, log or commit secrets. `.env` stays out of git.
4. Keep `DRY_RUN=true` behaviour working: with it on, nothing real is sent to Kipps.
5. The store DB is **read-only** from Dakiya's side. Dakiya writes only to its own DB.
6. **Security**: `/tools/*` must never return another customer's data. Never trust a phone number typed by the
   customer; only the WhatsApp sender number. Do not return addresses or emails to the agent.
7. Do not guess Kipps API shapes. If unsure, say so and mark it `VERIFY:` in a comment.
8. After a change, run the tests (`pytest`) and fix failures before saying a task is done.
9. When a task changes how things work, update `README.md`.

## How to run
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
uvicorn app.main:app --reload
```
Local webhooks from Razorpay/Kipps need a public URL: `ngrok http 8000`.

## Style
Python 3.11+, async everywhere, type hints, small functions, short comments that say *why*.
WhatsApp template names start with `dakiya_` and are listed in `docs/whatsapp-templates.md`.