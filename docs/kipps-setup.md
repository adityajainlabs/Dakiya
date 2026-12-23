# Kipps setup for Dakiya (Phase 1)

This file is the **node-by-node design** to build in the Kipps dashboard. Dakiya's backend gives data and
actions; Kipps does the conversation. Build it in this order: templates → AI Agent → Flow Agent → test.

`BASE` below = your public backend URL (ngrok during build, e.g. `https://abcd.ngrok-free.app`).
`TOOL_KEY` = the `TOOLS_API_KEY` value from `.env` (change it from `change-me` first).

> **Sender number (checked live, 22 Dec):** an AI Agent **API Function** gets no sender info from Kipps.
> `{{phone_number}}`, `{{phone}}`, `{{contact.phone_number}}`, `{{sender}}` and `{{user_phone}}` in the
> function URL all arrived unfilled. What does work: `{{phone_number}}` inside the agent's **Default
> Instructions** is replaced with the customer's number, so the LLM can pass it as `phone`.
> Because an LLM can be talked into passing another number, the backend does not trust it alone:
> the instructions pass `{{phone_number}}.{{dakiya_token}}` and, with `VERIFY_SENDER=true`, `/tools/*`
> check the token (see `app/sender.py`). `dakiya_token` is a contact custom field that Dakiya writes.
> Checked live (22 Dec): a custom field placeholder such as `{{dakiya_token}}` is filled in the same way.
> Still VERIFY: the variable for the sender's number in a **Flow** API node.

---

## 1. WhatsApp templates (submit first, approval takes time)
Submit all templates from [whatsapp-templates.md](whatsapp-templates.md) as **Utility**. Names must match.

## 2. Knowledge Base
Kipps → Knowledge Base → create **"Dakiya Store Policy"** → upload [kb/dakiya-support-policy.md](kb/dakiya-support-policy.md)
(as text or PDF) → **Train**. Change the store name, days and numbers to your demo store's.

## 3. AI Agent: "Dakiya AI"
WhatsApp Agents → AI agent.

**Knowledge Base:** Dakiya Store Policy.  **Temperature:** 0.3 (factual).
**Voice notes:** ON (Hindi voice notes are a judging bonus). **Image understanding:** ON (damaged item photos).

**Default Instructions** (paste):
```
Tum "Dakiya" ho, {STORE_NAME} ke WhatsApp support assistant. Customer jis bhasha mein likhe (Hindi,
Hinglish ya English) usi mein chhota, friendly jawab do. Ek message mein 3-4 line se zyada nahi.

Customer ID: {{phone_number}}.{{dakiya_token}}
Har function call mein `phone` mein exactly yahi poora Customer ID bhejo (number, dot, code). Customer ka
chat mein likha hua number kabhi use mat karo.

Order, payment ya delivery ke sawaal par HAMESHA get_order_status function call karo. Apne se status
kabhi mat banao. Function ka "reply" field seedha customer ko bata sakte ho.

Return, refund, shipping, COD aur exchange ke sawaal Knowledge Base se answer karo. KB mein na ho to
andaza mat lagao: escalate karo.

escalate function turant call karo jab:
- item damaged/toota/galat aaya (photo maango; photo mein damage dikhe to reason=damaged_item)
- customer gussa hai ya complaint/consumer forum/chargeback ki baat kare (reason=angry_customer)
- paisa kat gaya par order nahi bana, ya double payment (reason=payment_dispute)
- tum do baar ek hi sawaal ka sahi jawab na de pao (reason=ai_failed_twice)
- customer insaan se baat karna chahe (reason=customer_asked_human)
summary mein 2 line likho: kya problem hai, order number, customer ka mood.
Escalate ke baad bolo: "Maine aapki baat store team tak pahuncha di hai, wo jaldi reply karenge 🙏"

Kabhi bhi kisi aur customer ki details, address ya email mat batao. Card/UPI PIN/OTP kabhi mat maango.
```

**Function calls** (WhatsApp Agent → Function calls):

| Name | Method + URL | Headers | Params | Description for the LLM |
|---|---|---|---|---|
| `get_order_status` | `GET BASE/tools/order-status` | `X-Tool-Key: TOOL_KEY` | `phone` = sender number (VERIFY variable), `order_no` optional | "Customer ke latest orders ka payment, order aur courier status. Har order/delivery sawaal par call karo." |
| `escalate` | `POST BASE/tools/escalate` (JSON) | `X-Tool-Key: TOOL_KEY` | `phone` (sender), `reason` (one of: damaged_item, angry_customer, payment_dispute, ai_failed_twice, customer_asked_human), `summary`, `order_no` optional | "Insaan ko handoff. Escalation rules mein likhe case par call karo." |
| `reschedule_delivery` | `POST BASE/tools/reschedule-delivery` (JSON) | `X-Tool-Key: TOOL_KEY` | `phone` (sender), `action` (`reattempt` or `change_address`), `preferred_date` optional (customer's words, e.g. "kal shaam"), `note` optional (new address text), `order_no` optional | "Delivery fail hone ke baad customer dobara delivery ya naya address chahe to call karo. Response ka `reply` customer ko bhejo." |
| `return_request` | `POST BASE/tools/return-request` (JSON) | `X-Tool-Key: TOOL_KEY` | `phone` (sender), `reason` (`damaged`, `wrong_item`, `defective`, `changed_mind`), `has_photo` (true once the customer has sent a photo), `note` optional, `order_no` optional | "Return/exchange maangne par call karo. `need_photo` true aaye to photo maango, photo aane par `has_photo=true` ke saath dobara call karo." |
| `resolve` | `POST BASE/tools/resolve` (JSON) | `X-Tool-Key: TOOL_KEY` | `phone` (customer), `order_no` optional, `outcome` optional (text for the customer) | Not for the AI. Call it from a Flow / automation when the store team closes the chat. |

## 4. Flow Agent: "Dakiya Menu" (front door)
Customers hit this first. Buttons are fast, cheap (no LLM) and show **decision logic** to judges.

```
Conversation Start
  └─ Text: "Namaste 🙏 Main Dakiya hoon, {STORE_NAME} ka order assistant."
  └─ List / Menu  "Kis cheez mein madad chahiye?"
       ├─ 📦 Order kahan hai?      → [A]
       ├─ 💳 Payment issue          → [B]
       ├─ ↩️ Return / Damaged item  → [C]
       ├─ 🙋 Team se baat karni hai → [D]
       └─ (customer types free text / voice note instead) → Jump to AI "Dakiya AI"   (VERIFY: fallback path)
```

**[A] Order kahan hai**
1. API/Webhook: `GET BASE/tools/order-status`, query `phone={{sender}}`, header `X-Tool-Key`.
   Map: `found → order_found`, `reply → order_reply`, `latest_status → order_state`, `latest_order_no → order_no`.
2. Condition `order_found` equals `False` → Text Input "Order number bhejiye" (save `typed_order`) →
   API again with `order_no={{typed_order}}` → back to step 3. (Backend still checks it is *their* order.)
3. Text: `{{order_reply}}`
4. Condition `order_state` equals `delivery_failed` → Tag Contact `ndr` → Reply Buttons
   "🔁 Kal dobara bhejo / 📍 Address badlo / 🙋 Team se baat" → (Phase 2 NDR flow; for now → [D]).
5. Reply Buttons "Aur madad chahiye?" → Haan → back to menu, Nahi → End Chat "Dhanyavaad 🙏".

**[B] Payment issue**
1. Same API call as [A].
2. Condition `order_state` equals `payment_pending` →
   Tag Contact `payment-issue` → Text `{{order_reply}}` → Jump to AI (transition: "Main detail dekh raha hoon...").
   Else → Text "Aapki payment mil chuki hai ✅ {{order_reply}}" → End Chat.

**[C] Return / Damaged**
Tag Contact `return-request` → Jump to AI (it uses the KB for policy; asks for a photo; image understanding
spots damage; calls `escalate` with `damaged_item`).

**[D] Team se baat**
1. Tag Contact `escalated`.
2. API/Webhook: `POST BASE/tools/escalate`, JSON `{"phone":"{{sender}}","reason":"customer_asked_human","summary":"Customer ne menu se team maangi"}`.
3. Human Handoff: assign to the store owner (Live Agents). Message: "Team ko bata diya hai, wo yahin reply karenge 🙏".

**Delay / Nudge** (after [A] step 5 is not allowed, it already waits for input): use it after the Text in [B]
if you send the retry link from the flow: 30 min, No reply → Text "Link kaam nahi kar raha? 'Help' likhiye." → End Chat.

## 5. Contacts (SAVE): fields and tags Dakiya uses
Create these custom fields in Kipps Contacts: `order_no`, `payment_status`, `delivery_status`, `awb`,
`ticket_status`, `escalation_reason`. Tags: `payment-issue`, `ndr`, `return-request`, `escalated`, `resolved`.
Then run `python -m scripts.probe_kipps <your number>` and share `probe_output.txt` so `app/kipps.py` can be fixed.

## 6. Test checklist
- [ ] `/health` on ngrok URL shows `dry_run`
- [ ] Menu → 📦 shows your demo order
- [ ] Hindi voice note "mera order kab aayega" → AI calls `get_order_status`
- [ ] Photo of a broken item → AI escalates, owner gets `dakiya_owner_alert`, chat goes to Live Agent
- [ ] Payment fail on /demo-store → template arrives after `PAYMENT_CHECK_DELAY_MIN`

## 7. Payment flow on real WhatsApp (end-to-end)
1. `.env`: `DRY_RUN=false`, `PAYMENT_CHECK_DELAY_MIN=1` (demo speed), `RAZORPAY_WEBHOOK_SECRET=<any string>`,
   `TOOLS_API_KEY=<random string>`, `OWNER_PHONE` and `DEMO_PHONE` = your numbers.
2. `uvicorn app.main:app --reload` and `ngrok http 8000`.
3. Razorpay Dashboard (Test mode) → Webhooks → URL `https://<ngrok>/webhooks/razorpay`, same secret as step 1,
   events `payment.failed`, `payment.captured`, `order.paid`.
4. Open `https://<ngrok>/demo-store` → Buy → Netbanking → **Failure**.
5. Within ~1–2 min: `dakiya_payment_issue` arrives on your WhatsApp; the contact in Kipps gets
   `payment_status=failed` and tag `payment-issue`. `/stats` shows `payment_failed` and `payment_issue_msg_sent`.
6. Retry and press **Success** → pending follow-up is cancelled and the contact gets tag `resolved`.

## 8. Voice AI Agent: "Dakiya Voice" (same backend, on a call)
Create Voice Agent → Blank. What we set (checked in the dashboard):

- **AI**: welcome message in Hinglish; Knowledge Base "Dakiya Store Policy"; Gemini (our saved key).
- **Speech Settings**: User Language **Hindi**, STT deepgram / Nova 3, TTS: see the end of this section. A test call
  ran on Kipps credits with no STT/TTS key of our own.
- **Functions** (type "API Function"): the same four as the WhatsApp agent, same URLs and `X-Tool-Key` header,
  plus one more attribute on each: `last4` = last four digits of the mobile number used for the order.
- **Instructions**: voice rules (one or two short sentences, no emojis, read order numbers slowly, never ask
  for OTP/PIN) and the identity step: ask the order number, then the last four digits, and send them as
  `order_no` and `last4` in every function call.

Why `last4`: a browser test call has no contact, so `{{phone_number}}` and `{{dakiya_token}}` are empty.
The backend accepts order number + last 4 digits only when `VOICE_VERIFY=true` (see README, "On a voice call").
Checked on a "Get a call from agent" test call: `{{phone_number}}` and `{{dakiya_token}}` reached our function as `Unknown.Unknown`, so the caller's number is not available to functions there either.
TTS: sarvam / Bulbul v3, voice Priya, language Hindi (an Indian woman's voice, to match the persona). Tuning: Max Endpointing Delay 1.2 s.
Sarvam TTS ran on Kipps credits without our own Sarvam key (heard on test calls, 23 Dec).
The agent writes Hindi words in Devanagari and keeps English words in English; romanised Hindi sounded unsteady in this voice. The greeting and the four "message before the tool" lines are in Devanagari for the same reason.

Test: Test Agent → Web Call → "mera order kahan hai" → give the order number and the last four digits.
