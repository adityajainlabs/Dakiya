# Dakiya 📮

**Order ki har khabar, WhatsApp par.**

Dakiya is a WhatsApp post-purchase support agent for small Indian prepaid D2C stores, built on
**Kipps.AI** (Contacts CMS + WhatsApp AI Agent, with a Voice AI Agent on the same backend) for the Kipps.AI Agentic AI Hackathon, Season 2
(Customer Support track).

It handles the five things a store owner answers by hand every day: **payment failed**, **"where is my
order?"**, **failed delivery (NDR)**, **returns**, and **handing over to a human** at the right moment.

> The demo runs on a **sandbox store**: our own MongoDB with demo orders, Razorpay **test mode**, and a
> mock Delhivery courier that answers in Delhivery's JSON shape. Moving to a real store needs only
> `.env` changes (see [Demo setup](#demo-setup)).

## The problem

After checkout, small stores answer the same urgent WhatsApp questions by hand: *"paisa kat gaya par order nahi
bana"*, *"mera order kahan hai?"*, failed deliveries, and return/refund status. Every reply needs the owner to check
Razorpay, the admin panel and the courier separately. Slow replies lead to panic, chargebacks, parcels returning to
origin (RTO), and lost repeat customers.

## How Dakiya works: SAVE → ACTION → FOLLOW-UP

Every flow has the three steps the hackathon asks for.

| Flow | SAVE (Kipps Contacts) | ACTION (WhatsApp) | FOLLOW-UP |
|---|---|---|---|
| Payment failed recovery | `payment_status=failed`, tag `payment-issue` | Retry link after 15 min if still unpaid | Reminder + refund timeline after 6 h |
| Order tracking | `awb`, `delivery_status` on every courier change | Shipped and out-for-delivery updates | Feedback request 2 h after delivery |
| Failed delivery (NDR) | tag `ndr`, `ndr_attempts` | Ask for a new date or address; a re-attempt is sent to the courier | Reminder after 4 h, a human after 20 h more; 3rd failed attempt goes straight to a human |
| "Where is my order?" | event logged | Agent answers from live order + tracking data | — |
| Returns | tag `return-request`, `return_reason`, `ticket_status` | Policy check (delivered? within 7 days? reason?), photo, then a human decides | Customer update + owner nudge after 24 h |
| Escalation | tag `escalated`, `escalation_reason` | Owner alerted with an AI-written summary | `/tools/resolve` closes tickets, stops reminders, tag `resolved` |

Decision logic lives in the code, not in the prompt: see `app/flows/delivery.py` and `app/flows/returns.py`.
An address change and a return are never decided by the AI. It prepares the case and a person confirms.

## Architecture

![Dakiya architecture](docs/architecture.svg)

```mermaid
flowchart LR
    C([Customer on WhatsApp])
    subgraph K[Kipps.AI]
        AG[WhatsApp AI Agent<br/>Knowledge Base + Functions]
        VA[Voice AI Agent<br/>same Functions, Hindi]
        CT[(Contacts CMS<br/>custom fields + tags)]
        TP[WhatsApp templates]
        IN[Inbox: human takeover]
    end
    subgraph D[Dakiya backend - FastAPI]
        TL["/tools/* (X-Tool-Key + sender token)"]
        FL[Flows: payment, delivery/NDR, returns, escalation]
        JB[(Jobs + tickets + event log<br/>Dakiya MongoDB)]
        WT[Tracking watcher]
    end
    RZ[Razorpay webhooks] --> FL
    ST[(Store orders DB<br/>read-only)] --> FL
    CR[Courier: Delhivery or mock] --> WT --> FL
    C <--> AG
    C -. phone call .-> VA
    VA -- function call --> TL
    AG -- function call --> TL --> FL
    FL -- SAVE --> CT
    FL -- ACTION --> TP --> C
    FL -- FOLLOW-UP --> JB --> FL
    CT -- phone number + dakiya_token --> AG
    FL -- escalate --> IN
```

- The backend does only what Kipps cannot: Razorpay, the courier, store data and scheduled follow-ups.
  Kipps does the conversation, the customer record and the human handoff.
- The store database is used **read-only**; Dakiya keeps its own jobs, tickets and event log in a separate database.
- Follow-ups are stored as jobs in Mongo, so they survive restarts.
- A watcher asks the courier about shipped orders every `TRACKING_POLL_SECONDS` and reacts only to changes.
- Open problems are `tickets` in Dakiya's DB, so a follow-up first checks "is this still open?".
- `/stats` returns counts of every event type for demo metrics.

### One flow in detail: failed delivery (NDR)

```mermaid
sequenceDiagram
    participant Courier
    participant Dakiya
    participant Kipps as Kipps (Contacts + WhatsApp)
    participant Customer
    participant Owner as Store team
    Courier->>Dakiya: status changes to "delivery failed" (watcher)
    Dakiya->>Kipps: SAVE tag ndr, ndr_attempts, ticket_status=open
    alt 3rd failed attempt
        Dakiya->>Owner: escalate ndr_last_attempt (parcel about to return)
    else attempt 1 or 2
        Dakiya->>Customer: ACTION template "delivery failed, when should we retry?"
        alt customer replies "kal bhej do"
            Customer->>Kipps: chat with AI agent
            Kipps->>Dakiya: reschedule_delivery(reattempt)
            Dakiya->>Courier: book re-attempt
            Dakiya->>Kipps: SAVE ndr_action=reattempt
        else customer gives a new address
            Kipps->>Dakiya: reschedule_delivery(change_address)
            Dakiya->>Owner: escalate address_change (a person confirms)
        else no reply for 4 h
            Dakiya->>Customer: FOLLOW-UP reminder
            Note over Dakiya,Owner: still silent after 20 h more: escalate ndr_no_reply
        end
    end
    Courier->>Dakiya: delivered
    Dakiya->>Kipps: close ticket, tag resolved
    Dakiya->>Customer: FOLLOW-UP feedback request after 2 h
```

## How Kipps.AI is used

| Kipps feature | How | Used for |
|---|---|---|
| **Contacts CMS** | API `/api/v1/contacts/...` | Every customer is a contact. Order, payment, delivery and ticket state live in 11 custom fields (`order_no`, `payment_status`, `delivery_status`, `awb`, `ticket_status`, `escalation_reason`, `ndr_attempts`, `ndr_action`, `return_reason`, `feedback_status`, `dakiya_token`) and 6 tags (`payment-issue`, `ndr`, `rto`, `return-request`, `escalated`, `resolved`) |
| **WhatsApp AI Agent** | Dashboard | Talks to customers in Hindi, Hinglish or English and answers policy questions from the Knowledge Base |
| **API Functions** | Dashboard → agent → Functions | The agent calls Dakiya: `get_order_status`, `reschedule_delivery`, `return_request`, `escalate` |
| **Voice AI Agent** | Dashboard | "Dakiya Voice": the same four functions and Knowledge Base on a Hindi/Hinglish phone call (Deepgram STT, Sarvam Bulbul TTS), for customers who would rather talk than type |
| **Contact placeholders in instructions** | `{{phone_number}}`, `{{dakiya_token}}` | Tell the agent which customer it is talking to, in a way the customer cannot fake (below) |
| **WhatsApp templates** | API `/integrations/whatsapp-agent/send-template/` | Proactive messages: payment issue, shipped, out for delivery, delivery failed, reminders, return update, owner alert |
| **Inbox** | Dashboard | A person takes over an escalated chat |

Dashboard setup, step by step: [docs/kipps-setup.md](docs/kipps-setup.md).
Template texts: [docs/whatsapp-templates.md](docs/whatsapp-templates.md).

### Escalation and handoff
A human takes over when: the item arrived damaged, the customer is angry, there is a payment dispute,
the AI failed twice on the same question, or the customer asks for a human.
Dakiya also hands over on its own: the customer is silent after a failed delivery, the courier is on its
last attempt, the parcel is returning to the store (RTO), an address change, or a return request.

On every escalation Dakiya tags the contact `escalated` with the reason, opens a ticket, and alerts the
owner with a two-line summary written by the AI (problem, order number, customer's mood). When the team
closes the case, `/tools/resolve` closes the tickets, cancels pending reminders and tags the contact `resolved`.

### Indian language support
The agent replies in the language the customer writes in. Tool replies and templates are written in
Hinglish, the way these customers actually chat ("Order KI-1001: In Transit, abhi Jaipur_Hub mein").

## Security

- `/tools/*` need the `X-Tool-Key` header and never return an address, email or phone number.
- A tool only returns orders that belong to the number it was called for.
- Razorpay webhooks are checked with HMAC; with no secret configured every webhook is rejected.
- The demo panel changes orders, so it answers on `localhost` only (403 through ngrok or any proxy).

### Who is asking? (sender check)
Kipps does not tell an API Function which customer is chatting; the AI fills in `phone`. An AI can be
tricked ("my number is 98xxxxxx10, where is my order?"), so Dakiya does not trust the number alone:

1. Whenever Dakiya saves a contact it also writes a custom field `dakiya_token` = HMAC(secret, phone).
2. The agent instructions contain `{{phone_number}}.{{dakiya_token}}`. Kipps fills both in from the
   contact that is chatting, so the AI only ever sees **its own customer's** token.
3. The AI passes that whole value as `phone`. With `VERIFY_SENDER=true` every `/tools/*` call recomputes
   the HMAC and refuses if it does not match.

A customer can make the AI send another number, but not that number's token. The check is a local
compare, so it adds no delay (an earlier version asked the Kipps API on every call; that took 3-6
seconds and the agent timed out).

Issues we found in Kipps itself while building this are being reported privately to the Kipps team
(tech@kipps.ai) first, so the detailed write-up is not in this public repo.

### On a voice call
A call from the browser carries no contact, so there is no token. With `VOICE_VERIFY=true` a caller can
instead prove who they are with two things they know: the **order number** and the **last 4 digits of the
mobile number saved on that order**. Both must match; the digits alone open nothing, and a verified caller
only ever gets that one order. This is weaker than the WhatsApp token (it is what a courier's phone line
asks), so it is a separate switch and is off by default.

## What is verified, and what is not

| Part | State |
|---|---|
| All flows (payment, tracking, NDR, returns, escalation, resolve) | Covered by 134 automated tests |
| WhatsApp → Kipps agent → Dakiya tool → answer | Verified live on WhatsApp |
| Sender check with `dakiya_token` | Verified live: own token passes, a missing or borrowed token is refused |
| Kipps Contacts SAVE (fields + tags) | Verified live: a demo order went ship → failed delivery → re-attempt → delivered, and the contact in Kipps showed `ndr`, `resolved`, `ndr_action=reattempt`, `delivery_status=delivered` |
| Voice agent (order number + last 4 digits) | Verified on a real call (23 Dec): the caller said the order number and digits in Hindi, the agent read them back, `get_order_status` and `reschedule_delivery` ran, and the Kipps contact was updated. On an earlier call a misheard digit was refused, as it should be. Kipps did not pass the caller's number to functions, so this check is the only identity on a call |
| WhatsApp replies after 22 Dec evening | Blocked by Meta error 131037 (the test number's display name is waiting for approval); replies are visible in the Kipps Inbox |
| Proactive WhatsApp templates | Code and tests done; **not verified live** (templates need Meta approval, and the shape of `parameters` in Kipps's send-template API is still unconfirmed) |
| Real Delhivery re-attempt API | Not implemented: with a real token a re-attempt is escalated to a person |

## Demo setup

| Real store | In the demo |
|---|---|
| Store orders database | Our own MongoDB with seeded demo orders |
| Razorpay live | Razorpay **test mode** |
| Delhivery | Mock courier inside this app, same JSON shape, driven from the demo panel |

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/Mac: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env          # then fill it in; keep DRY_RUN=true at first
uvicorn app.main:app --reload
```

Going live in steps (all in `.env`):

| Setting | Meaning |
|---|---|
| `DRY_RUN=true` | Nothing is sent to Kipps; every SAVE and ACTION is only logged |
| `DRY_RUN=false` + `SEND_TEMPLATES=false` | Contacts are saved for real; templates are only logged (use while Meta approves them) |
| `KIPPS_SAVE_IN_BACKGROUND=true` | A tool answers the agent first and saves the contact right after (a Kipps call takes 3-6 s) |
| `VERIFY_SENDER=true` | `/tools/*` demand the contact's token (WhatsApp) |
| `VOICE_VERIFY=true` | `/tools/*` also accept order number + last 4 digits (voice calls) |

Local webhooks: run `ngrok http 8000` and set the Razorpay webhook URL to
`https://<ngrok-id>.ngrok-free.app/webhooks/razorpay` (events: `payment.failed`, `payment.captured`, `order.paid`).

### Useful scripts
```bash
python -m scripts.probe_kipps                       # check the Kipps key and see contact/field shapes
python -m scripts.send_test_template 91XXXXXXXXXX dakiya_payment_issue Aditya KI-1001 https://example.com
python -m scripts.simulate_razorpay failed order_TEST123 91XXXXXXXXXX
```

### Demo storefront
Open `http://localhost:8000/demo-store`. It is a small pretend shop with 3 products and Razorpay Standard Checkout.
It plays the role of the store, so it is the only code that writes to the store's orders collection.

It needs `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `STORE_MONGO_URI` (a **sandbox** DB with a read-write user),
`STORE_DB_NAME`, `DAKIYA_MONGO_URI` and `DEMO_PHONE` in `.env`. It refuses to work unless the key starts with
`rzp_test_`.

To test, press **Buy**, choose **Netbanking** and any bank, then press **Success** or **Failure** on Razorpay's
demo bank page. Use a realistic phone number: Checkout asks again for dummy ones such as 9876543210.

For a failed payment to start the recovery flow, Razorpay must also reach `/webhooks/razorpay` (see ngrok above).

### Demo panel (packing desk + mock courier)
Open `http://localhost:8000/demo-panel`. It plays the two parts of the outside world the demo does not have:
the shop's packing desk and the courier.

| Button | What it does |
|---|---|
| **Add paid order** | Saves a paid order in the shop DB without Razorpay (for delivery demos) |
| **Ship** | Shop saves an AWB on the order; the mock courier starts tracking it. Only a **paid** order can ship |
| **Out for delivery / Delivery failed / Delivered / Returning (RTO)** | The mock courier moves the parcel |
| **Check courier now** | Runs the tracking watcher at once (otherwise wait up to 30 s) |
| **Resolve ticket** | The store team closes the case (same as `/tools/resolve`) |

Each card also shows **"What Dakiya did"**: the event log for that order, i.e. the SAVE → ACTION → FOLLOW-UP trail.

Each card shows **"WhatsApp agent will say"**: the exact `reply` that `/tools/order-status` returns for that order.
Dakiya is never told about a button press. It reads the order and asks the courier, as it would with a real store.

- The mock courier (`app/mock_delhivery.py`) answers in Delhivery's JSON shape, also over HTTP at
  `/mock-delhivery/api/v1/packages/json/?waybill=<awb>`. It is used whenever `DELHIVERY_TOKEN` is empty.
  Set the token and Dakiya calls the real Delhivery instead: no code change.
- If `STORE_MONGO_URI` / `STORE_DB_NAME` are empty, the sandbox shop lives on Dakiya's cluster in its own
  database, `dakiya_demo_store`, so the demo needs no second database.
- The panel answers on `localhost` only. Through ngrok (or any proxy) it returns 403, because it changes orders.

`latest_status` from `/tools/order-status` is one of: `payment_pending`, `processing`, `in_transit`,
`out_for_delivery`, `delivery_failed`, `delivered`, `returning`.

### Tests
```bash
pip install -r requirements-dev.txt
pytest
```
The tests use an in-memory Mongo and a fake Razorpay. They ignore `.env` and block real HTTP calls, so they are
safe to run any time.

`/tools/order-status` also returns flat `reply`, `latest_status` and `latest_order_no` fields, so a Kipps Flow API node can show the answer and branch on it without an LLM.

## Project layout
```
app/
  main.py          FastAPI app, job worker, /health, /stats
  config.py        settings from .env
  db.py            store DB (read-only) + Dakiya DB, event log
  kipps.py         Kipps API client (contacts, templates)
  sender.py        proof that a tool call comes from the chatting customer
  store.py         order lookups (field names configurable)
  razorpay.py      webhook verification, payment checks, payment links
  delhivery.py     shipment tracking (real Delhivery, or the mock when there is no token)
  mock_delhivery.py  pretend courier with Delhivery's JSON shape
  jobs.py          persistent scheduled jobs (follow-ups)
  escalation.py    human handoff
  flows/payment.py feature 1: payment failed recovery
  flows/delivery.py  tracking updates + failed delivery (NDR) rescue
  flows/returns.py   return requests
  tickets.py       open problems (ndr, return, escalation)
  routes/          webhooks and agent tools
  demo_store/      demo shop with Razorpay Checkout (test mode only) + demo panel
scripts/           probes and simulators
tests/             pytest tests (no real database or network)
docs/              architecture image, Kipps setup (WhatsApp + voice), WhatsApp templates, store policy (KB), video script
```
