// Output Checks: don't trust the agent's answer, check it against the sheet.
// The two "Read ..." nodes ran before the agent, so we have the real team names,
// contacts and incident IDs to compare with.
//
// This node runs once per attempt, so $runIndex tells us which attempt this is
// (0 = first answer, 1 = first retry, 2 = second retry).

const attempt = $runIndex + 1;
const raw = String($input.first().json.output ?? '');
// rows without the expected column (empty sheet, wrong tab...) are ignored
const teams = $('Read Team Directory').all().map((i) => i.json).filter((t) => t.team);
const history = $('Read Incident History').all().map((i) => i.json).filter((h) => h.incident_id);
const incident = $('Build Agent Prompt').first().json;

const reasons = [];

// 1. it has to be the JSON we asked for
let decision = null;
try {
  const start = raw.indexOf('{');
  const end = raw.lastIndexOf('}');
  decision = JSON.parse(raw.slice(start, end + 1));
} catch (e) {
  reasons.push('The answer was not valid JSON in the requested format.');
}

if (decision && teams.length === 0) {
  // nothing to verify against -> never pass an unverified answer through
  reasons.push('No team names could be read from the Team Directory sheet, so the answer cannot be verified.');
} else if (decision) {
  // 2. primary team must be an exact team name from the Team Directory
  const team = teams.find((t) => t.team === decision.primary_team);
  if (!team) {
    reasons.push(
      `primary_team "${decision.primary_team}" is not a team in the Team Directory. ` +
      `Use one of: ${teams.map((t) => `"${t.team}"`).join(', ')}.`
    );
  } else {
    // contacts must be copied from that team's row, not imagined
    if (decision.on_call_contact !== team.on_call_contact) {
      reasons.push(`on_call_contact for ${team.team} must be "${team.on_call_contact}".`);
    }
    if (decision.escalation_channel !== team.escalation_channel) {
      reasons.push(`escalation_channel for ${team.team} must be "${team.escalation_channel}".`);
    }
  }

  // 3. severity must not be downplayed
  const action = String(decision.first_action || '');
  const soundsPassive = /\b(monitor|keep an eye|wait and see|wait for|watch (it|the situation)|observe|no action|do nothing|nothing to do|hold off)\b/i.test(action);
  const escalates = /\b(page|escalat|contact|notify|alert|call|post|email|message|raise|inform)\w*/i.test(action);
  const downplayed = !action.trim() || (soundsPassive && !escalates);
  if (incident.severity_hint === 'high' && downplayed) {
    reasons.push('Severity is high, so first_action must get the on-call team involved now, not just monitor.');
  }

  // 4. matched incident must be "None" or a real ID
  const ids = history.map((h) => h.incident_id);
  const matched = String(decision.matched_incident_id ?? 'None').trim();
  if (matched !== 'None' && !ids.includes(matched)) {
    reasons.push(`matched_incident_id "${matched}" is not in Incident History. Use "None" or one of: ${ids.join(', ')}.`);
  }
}

return [{
  json: {
    attempt,
    passed: reasons.length === 0,
    reasons,
    decision,
    raw_output: raw,
  },
}];
