# The booking system (n8n)

A fake booking system as one n8n workflow, built from standard nodes only (no Code nodes):

Webhook → IF "Simulated crash?" → Edit Fields "Bookings (made up)" → Split Out →
Filter "Match reference and surname" → IF "Found?" → Respond to Webhook

The bookings live in the Edit Fields node, so you can change them without touching code.
The Filter node has "Always Output Data" on, so "no match" still reaches the Found? check and
gets a reply. All bookings in it are made up. Tested on n8n 3.5.6.

## Set up
1. In n8n: new workflow → **⋯ → Import from File…** → `booking-workflow.json` → **Save**.
2. **Publish** the workflow (older n8n versions: the **Active** toggle). Only one workflow can
   use the `casa-amendoeira-booking` path, so unpublish any older copy first.
3. Copy the **Production URL** from the "Booking request" node into `.env`:
   ```
   BOOKING_API_URL=https://<your-instance>/webhook/casa-amendoeira-booking
   ```
4. Restart the server.

## What it returns
`POST {"reference": "AMD-1042", "surname": "Silva"}`
- match → `200 {"found": true, "booking": {"guest", "arrival", "departure", "door_code", "code_active"}}`
- no match → `200 {"found": false}`
- reference `AMD-ERROR` → `500`, to show a crash on purpose

Test bookings, with dates that move with today: `AMD-1042` Silva (staying now), `AMD-1043` Jones (left five
days ago, so the app refuses the door code) and `AMD-1044` Müller (arrives in three days).

## Ways to break it for the demo
- Ask about booking `AMD-ERROR` (server error)
- **Unpublish** the workflow (n8n returns 404, the app treats it as "unavailable")
- Wrong surname (not found)
- Timeouts are covered by the tests, which use a fake instead of n8n.

## Next step if this were real
Swap the Edit Fields node for an n8n Data Table (or the real property-management system's API),
and keep the same reply shape so the app doesn't change.
