// Build Agent Prompt: the incident details (already redacted) + derived values,
// and the exact JSON shape we want back. The checks after the agent rely on this shape.
// The input here is sheet rows (this runs after the two Read nodes), so the incident is
// taken from Enrich Context by name.

const i = $('Enrich Context').first().json;

// Spelling out what "fits" means for this exact case works better than hoping the model
// applies the general rules from the system message (first test run got the tone wrong).
const ACTION_GUIDE = {
  high: 'get the on-call team involved right now - name the actual channel and email from the Team Directory.',
  medium: "contact the owning team in its escalation channel (name it) within 30 minutes, with the details.",
  low: 'a concrete low-key step, e.g. "Log a ticket for <team> with <what was reported> and reply to the customers who reported it". Do not page anyone.',
};
const TONE_GUIDE = {
  new: "calm and short, e.g. we're aware and looking into it. No alarming words.",
  ongoing: 'acknowledge it is taking a while and say we will send an update soon.',
  prolonged: 'apologise for how long it has taken and say when they will hear from us next.',
};

const prompt = `New incident reported to the ShopNow front desk.

What has been reported: ${i.error_summary || '(nothing given)'}
Exact error customers see: ${i.specific_error || '(none given)'}
Customers affected (front desk estimate): ${i.users_affected || 'unknown'}
Minutes since the first report: ${i.minutes_since_start}

Derived context:
- severity_hint: ${i.severity_hint} (${i.severity_reasons.join('; ')})
- urgency: ${i.urgency}
- scope: ${i.scope}

For this incident specifically:${i.scope === 'single customer' ? `
- Only ONE customer is affected. First decide if this is a ShopNow system problem at all. If the
  report says the cause is on the customer's side (e.g. their bank), it is not a past incident:
  skip incident_history, set history_checked to false and matched_incident_id to "None".` : ''}
- first_action (severity ${i.severity_hint}): ${ACTION_GUIDE[i.severity_hint]}
- customer_message (urgency ${i.urgency}): ${TONE_GUIDE[i.urgency]}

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
