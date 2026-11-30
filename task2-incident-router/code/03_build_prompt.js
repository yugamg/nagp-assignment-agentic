// Build Agent Prompt: the incident details (already redacted) + derived values,
// and the exact JSON shape we want back. The checks after the agent rely on this shape.
// The input here is sheet rows (this runs after the two Read nodes), so the incident is
// taken from Enrich Context by name.

const i = $('Enrich Context').first().json;

const prompt = `New incident reported to the ShopNow front desk.

What has been reported: ${i.error_summary || '(nothing given)'}
Exact error customers see: ${i.specific_error || '(none given)'}
Customers affected (front desk estimate): ${i.users_affected || 'unknown'}
Minutes since the first report: ${i.minutes_since_start}

Derived context:
- severity_hint: ${i.severity_hint} (${i.severity_reasons.join('; ')})
- urgency: ${i.urgency}

Decide which team should handle this and what the front desk should do first.
Reply with ONLY this JSON object, no other text:
{
  "primary_team": "exact team name as written in the Team Directory",
  "on_call_contact": "that team's on_call_contact from the Team Directory",
  "escalation_channel": "that team's escalation_channel from the Team Directory",
  "matched_incident_id": "an incident_id from Incident History, or \\"None\\"",
  "matched_incident_team": "resolving_team of that incident, or \\"None\\"",
  "history_checked": true or false,
  "first_action": "one clear instruction for the front desk, starting with a verb",
  "customer_message": "one or two sentences the front desk can send to affected customers",
  "reasoning": "one or two sentences: why this team, and what the history told you"
}`;

return [{ json: { ...i, prompt } }];
