# Demo video script (max 5 minutes)

Record the screen at 1080p. Keep three things open: the **demo panel** (`http://localhost:8000/demo-panel`),
**Kipps** (Contacts, Inbox, the Dakiya Voice agent), and the **server terminal**. Speak in simple Hinglish or English.

| Time | Show | Say |
|---|---|---|
| 0:00 - 0:30 | README top + architecture image | The problem: after checkout a small store answers "paisa kat gaya", "order kahan hai", failed deliveries and returns by hand. Dakiya does this on Kipps: Contacts is the memory, the agent is the voice, our backend does payments, courier and follow-ups. |
| 0:30 - 1:10 | Demo panel: **Add paid order** → **Ship** → **Check courier now** | SAVE → ACTION → FOLLOW-UP. Point at "What Dakiya did" on the card, then open the contact in **Kipps Contacts**: `order_no`, `awb`, `delivery_status` are filled in. |
| 1:10 - 2:20 | Panel: **Delivery failed** → **Check courier now**. Kipps contact now has tag `ndr`, `ndr_attempts=1`. Then **Test Agent → Web Call** on Dakiya Voice | Say on the call: "Mera order kahan hai" → order number, letter by letter → last 4 digits of the mobile → "haan, sahi hai" when she reads them back → "kal bhej dijiye". (Optional: first give wrong digits once, to show the refusal.) Show the terminal line for `reschedule-delivery`, and the contact: `ndr_action=reattempt`. |
| 2:20 - 2:50 | Panel: **Delivered** → **Check courier now** | The ticket closes on its own, tag `resolved`, and a feedback job is scheduled for 2 hours later. Decision logic is in code: 3rd failed attempt or silence goes to a human. |
| 2:50 - 3:30 | Same call or a new one | "Mujhe ye return karna hai, item toota hua aaya" → policy check (delivered? within 7 days?) → tag `return-request`, the team decides. Then "mujhe insaan se baat karni hai" → `escalate`, tag `escalated` with the reason. |
| 3:30 - 4:10 | WhatsApp screenshots from 22 Dec + Kipps Inbox | The same tools on WhatsApp: the agent answered with live order data. Say honestly: Meta is still approving the test number's display name (error 131037), so new replies show in the Kipps Inbox but are not delivered. |
| 4:10 - 4:40 | Terminal: a call with the wrong last 4 digits, and one with another customer's number | Security: tools need a key, never return address/email, and refuse anyone who cannot prove the order is theirs. We also reported three issues to Kipps. |
| 4:40 - 5:00 | `pytest` output (134 passed) + README "What is verified" table | What is real, what is mocked (courier), and that a real store needs only `.env` changes. |

Before recording:
- Start the server and `ngrok http 8000`; check `/health` shows `"dry_run": false`.
- In the demo panel make one fresh order, so the Kipps contact starts clean.
- Keep the order number and your last 4 digits written down: you have to say them on the call.
