// Final Summary: what the front desk actually reads. Plain text, no JSON.

const v = $input.first().json;
const d = v.decision;
const i = $('Build Agent Prompt').first().json;

const seenBefore = d.matched_incident_id && d.matched_incident_id !== 'None'
  ? `Yes, it looks like ${d.matched_incident_id} (fixed by ${d.matched_incident_team}).`
  : (d.history_checked ? 'No similar past incident found.' : 'Not checked (looks like a one-off).');

const lines = [
  `ROUTE TO: ${d.primary_team}`,
  `Severity: ${i.severity_hint.toUpperCase()}   |   Status: ${i.urgency} (${i.minutes_since_start} min since first report)`,
  '',
  'DO THIS FIRST:',
  `  ${d.first_action}`,
  '',
  'CONTACT:',
  `  On-call email: ${d.on_call_contact}`,
  `  Channel:       ${d.escalation_channel}`,
  '',
  'MESSAGE FOR CUSTOMERS:',
  `  "${d.customer_message}"`,
  '',
  `SEEN BEFORE? ${seenBefore}`,
  `WHY: ${d.reasoning}`,
  '',
  'Checks: ' + v.validation.map((r) => `${r.ok ? 'OK' : 'WARNING'} - ${r.check}`).join(' | '),
];

const warnings = v.validation.filter((r) => !r.ok);
if (warnings.length) {
  lines.push('', 'Please double-check before acting:', ...warnings.map((w) => `  - ${w.why}`));
}
if (v.attempt > 1) {
  lines.push('', `(The first answer failed an automatic check; this is attempt ${v.attempt}.)`);
}
if (i.redactions && i.redactions.count) {
  lines.push('', `Note: ${i.redactions.count} personal/secret detail(s) (${i.redactions.types.join(', ').toLowerCase()}) were masked before analysis.`);
}

return [{ json: { status: 'routed', summary: lines.join('\n') } }];
