# Dakiya 📮

**Order ki har khabar, WhatsApp par.**

Dakiya is an autonomous WhatsApp post-purchase support agent for small Indian D2C stores, built on
**Kipps.AI** (Contacts CMS + WhatsApp Agent) for the Kipps.AI Agentic AI Hackathon, Season 2 (Customer Support track).
It is piloted on a live prepaid store that uses Razorpay and Delhivery.

> Status: build week, work in progress.

## The problem

After checkout, small stores answer the same urgent WhatsApp questions by hand: *"paisa kat gaya par order nahi
bana"*, *"mera order kahan hai?"*, failed deliveries, and return/refund status. Every reply needs the owner to check
Razorpay, the admin panel and Delhivery separately. Slow replies lead to panic, chargebacks, parcels returning to
origin (RTO), and lost repeat customers.

## How Dakiya works: SAVE → ACTION → FOLLOW-UP

| Feature | SAVE (Kipps Contacts) | ACTION (WhatsApp) | FOLLOW-UP |
|---|---|---|---|
| Payment failed recovery | `payment_status=failed`, tag `payment-issue` | Retry link after 15 min if still unpaid | Reminder + refund timeline after 6 h |
| Order tracking | `awb`, `delivery_status` | Shipped / out-for-delivery updates | Feedback after delivery |
| Failed delivery (NDR) | tag `ndr` | Ask for new date/address, update courier | Reminder if no reply |
| "Where is my order?" | event logged | Agent answers from live order + tracking data | — |
| Returns | `ticket_status=return_requested` | Collect photo, check eligibility | Refund status update |
| Escalation | tag `escalated`, assignee | Owner alerted with an AI summary | Tag `resolved` when closed |

### Escalation rules
A human takes over when: the item arrived damaged, the customer is angry, there is a payment dispute,
the AI failed twice on the same question, or the customer asks for a human.

## Architecture

```
Razorpay webhooks ─┐
Delhivery polling ─┼──► Dakiya (FastAPI) ──SAVE──► Kipps Contacts (custom fields + tags)
Store DB (read) ───┘        │  job queue  ──ACTION─► Kipps WhatsApp templates / campaigns
                            │             ──FOLLOW-UP (scheduled jobs)
                            ▼
                 /tools/*  ◄── Kipps WhatsApp Agent (function calls during chat)
                            │
                            └──► escalation → owner alert + assignee
```

- The store database is used **read-only**; Dakiya keeps its own jobs and event log in a separate database.
- Follow-ups are stored as jobs in Mongo, so they survive restarts.
- `/stats` returns counts of every event type for demo metrics.

## How Kipps.AI is used

| Kipps feature | API | Used for |
|---|---|---|
| Contacts CMS | `/api/v1/contacts/...` | Every customer is a contact; order, payment, delivery and ticket state live in custom fields and tags |
| WhatsApp Agent | Kipps dashboard | Talks to customers in Hindi/English, understands voice notes, calls Dakiya's tools |
| WhatsApp templates | `/integrations/whatsapp-agent/send-template/` | Proactive messages (payment issue, shipped, delivery failed) |
| Campaigns | `/campaign/webhook/{uuid}/inbound/` | Event-triggered flows with built-in follow-ups |
| Live Agents | Kipps dashboard | Human handoff |

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/Mac: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env          # then fill it in; keep DRY_RUN=true at first
uvicorn app.main:app --reload
```

Local webhooks: run `ngrok http 8000` and set the Razorpay webhook URL to
`https://<ngrok-id>.ngrok-free.app/webhooks/razorpay` (events: `payment.failed`, `payment.captured`, `order.paid`).

### Useful scripts
```bash
python -m scripts.probe_kipps                       # check the Kipps key and see contact/field shapes
python -m scripts.send_test_template 91XXXXXXXXXX dakiya_payment_issue Aditya KI-1001 https://example.com
python -m scripts.simulate_razorpay failed order_TEST123 91XXXXXXXXXX
```

WhatsApp template texts: [docs/whatsapp-templates.md](docs/whatsapp-templates.md)

## Project layout
```
app/
  main.py          FastAPI app, job worker, /health, /stats
  config.py        settings from .env
  db.py            store DB (read-only) + Dakiya DB, event log
  kipps.py         Kipps API client (contacts, templates, campaigns)
  store.py         order lookups (field names configurable)
  razorpay.py      webhook verification, payment checks, payment links
  delhivery.py     shipment tracking
  jobs.py          persistent scheduled jobs (follow-ups)
  escalation.py    human handoff
  flows/payment.py feature 1: payment failed recovery
  routes/          webhooks and agent tools
scripts/           probes and simulators
docs/              WhatsApp templates
```
