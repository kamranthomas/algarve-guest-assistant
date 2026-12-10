# The booking system (n8n)

A fake booking system as one n8n workflow: Webhook → Code → Respond to Webhook.
All bookings in it are made up.

## Set up
1. In n8n: **Workflows → Import from file** → `booking-workflow.json`.
2. **Activate** the workflow.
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

Test bookings: `AMD-1042` Silva, `AMD-1043` Jones, `AMD-1044` Müller.

## Ways to break it for the demo
- Ask about booking `AMD-ERROR` (server error)
- **Deactivate** the workflow (n8n returns 404, the app treats it as "unavailable")
- Wrong surname (not found)
- Timeouts are covered by the tests, which use a fake instead of n8n.
