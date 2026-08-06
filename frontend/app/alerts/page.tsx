// Alerts — NL price-drop alerts + Weekly digest stub (MVP: new_deals_only, no continuous polling)
// POST /v1/alerts/parse {raw_nl_input} → {parsed, ambiguities} → POST /v1/alerts → pause/edit/delete
// Digest: PUT /v1/users/me/digest {opted_in, timezone IANA}, GET /preview, POST /unsubscribe
export default function AlertsPage() { return <div>Alerts — NL input + digest stub (API Spec F6/F7, §6.6/§6.7)</div> }
