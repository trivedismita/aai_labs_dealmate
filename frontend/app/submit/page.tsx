// Submit — Manual deal submit: Paste URL → AI extraction → side-by-side correction UI
// POST /v1/deals/validate-url (no fetch, allowlist) → POST /v1/deals (SSRF guard, dupe L1) → GET /v1/deals/{id} (field_confidence + evidence) → PATCH (logs correction_events) → POST /publish (3 criticals)
// No background crawl, respect TTL, robots.txt
export default function SubmitPage() { return <div>Submit — Paste URL → side-by-side correction (see API Spec F1, §8.2)</div> }
