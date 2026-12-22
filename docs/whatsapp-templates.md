# WhatsApp templates for Dakiya

Submit these in Kipps (category **Utility**, language **Hindi** or **English**). Names must match exactly,
because the code sends them by name. Utility templates usually get approved faster than Marketing ones.

Approval tips: give a sample value for every variable; a body must not **start or end** with a variable
(Meta rejects it), so every template below ends with plain text; keep URLs inside a variable.

## dakiya_payment_issue
Variables: {{1}} name, {{2}} order number, {{3}} retry link

> Namaste {{1}} 🙏
> Aapke order {{2}} ki payment complete nahi ho payi.
> Aap is link se dobara payment kar sakte hain: {{3}}
> Agar aapke account se paise kat gaye hain, to wo 5–7 working days mein apne aap wapas aa jayenge.
> Koi sawaal ho to yahin reply karein.

## dakiya_payment_followup
Variables: {{1}} name, {{2}} order number

> Hi {{1}}, aapke order {{2}} ki payment abhi bhi pending hai.
> Agar aap order karna chahte hain, to "PAY" likh kar reply karein, hum naya link bhej denge.
> Kata hua amount (agar koi hai) 5–7 working days mein bank mein wapas aa jayega.

## dakiya_order_shipped
Variables: {{1}} name, {{2}} order number, {{3}} tracking link

> Hi {{1}}, aapka order {{2}} ship ho gaya hai 🚚
> Track karein: {{3}}
> Koi sawaal ho to yahin reply karein.

## dakiya_out_for_delivery
Variables: {{1}} name, {{2}} order number

> Hi {{1}}, aapka order {{2}} aaj delivery ke liye nikal chuka hai 🚚
> Phone on rakhiye, courier call kar sakta hai.

## dakiya_feedback  (sent a few hours after delivery)
Variables: {{1}} name, {{2}} order number

> Hi {{1}}, aapka order {{2}} deliver ho gaya hai ✅
> Sab theek pahuncha? 1 se 5 ke beech rating yahin reply karein.
> Koi dikkat ho to "Help" likhiye.

## dakiya_delivery_failed
Variables: {{1}} name, {{2}} order number

> Hi {{1}}, courier aaj aapka order {{2}} deliver nahi kar paya.
> Kab deliver karein? Date ya naya address yahin reply karein, hum courier ko update kar denge.

Buttons (Quick reply): `Kal dobara bhejo` · `Address badlo` · `Team se baat`
(tapping a button starts the Kipps Flow Agent, see [kipps-setup.md](kipps-setup.md)).

## dakiya_ndr_reminder  (customer did not answer `dakiya_delivery_failed`)
Variables: {{1}} name, {{2}} order number

> Hi {{1}}, aapka order {{2}} abhi bhi deliver nahi ho paya hai.
> Courier sirf 3 baar koshish karta hai, uske baad parcel wapas aa jaata hai.
> Kab bhejein? Date ya "Help" yahin reply karein.

## dakiya_return_update
Variables: {{1}} name, {{2}} order number, {{3}} status

> Hi {{1}}, aapke order {{2}} ke return ka update: {{3}}
> Koi sawaal ho to yahin reply karein.

## dakiya_owner_alert  (goes to the store owner, not customers)
Variables: {{1}} reason, {{2}} customer phone, {{3}} order number, {{4}} AI summary

> 🔔 Dakiya escalation: {{1}}
> Customer: {{2}} | Order: {{3}}
> Summary: {{4}}
> Kipps Inbox mein chat dekhein aur reply karein.
