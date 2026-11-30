// Needs Manual Routing: the agent failed the checks on the first try and both retries.
// Stop here and say so clearly. We don't pass on a recommendation we couldn't verify.

const check = $input.first().json;
const i = $('Build Agent Prompt').first().json;

const summary = [
  'NEEDS MANUAL ROUTING',
  '',
  'The routing assistant could not produce a recommendation that passed the safety checks',
  `after ${check.attempt} attempts, so please route this incident by hand:`,
  'ask your shift lead, or check the Team Directory sheet yourself.',
  '',
  `Incident: ${i.error_summary}`,
  `Severity: ${i.severity_hint.toUpperCase()} | ${i.urgency} (${i.minutes_since_start} min)`,
  '',
  'What kept failing:',
  ...check.reasons.map((r) => `- ${r}`),
].join('\n');

return [{ json: { status: 'manual_routing_needed', summary } }];
