// Decision Validation: a second, softer look at an answer that already passed the hard checks.
//   - does the first action fit the severity?  (not too little, not too much)
//   - does the customer message fit the urgency?
// These are warnings shown to the front desk, not blockers. The hard rules were in Output Checks.
// Plain keyword rules rather than a second LLM: same result every run, easy to explain.

const check = $input.first().json;
const d = check.decision;
const i = $('Build Agent Prompt').first().json;

const action = String(d.first_action || '').toLowerCase();
const message = String(d.customer_message || '').toLowerCase();

const URGENT_WORDS = /\b(page|paging|now|immediately|right away|urgent|asap)\b/;
const CONTACT_WORDS = /\b(contact|post|email|message|notify|inform|escalat\w*|raise|ping|call)\b/;
const LOG_WORDS = /\b(log|ticket|record|note|reply|respond)\b/;

const results = [];
function rule(name, ok, why) {
  results.push({ check: name, ok, why });
}

// first action vs severity
if (i.severity_hint === 'high') {
  // going to the on-call channel/email is the urgent route in itself
  const urgent = URGENT_WORDS.test(action) || /on-?call/.test(action);
  rule('Action fits severity', CONTACT_WORDS.test(action) && urgent,
    'High severity: the on-call team should be contacted right away.');
} else if (i.severity_hint === 'medium') {
  rule('Action fits severity', CONTACT_WORDS.test(action),
    'Medium severity: the owning team should be contacted with the details.');
} else {
  rule('Action fits severity', !/\b(page|paging|wake)\b/.test(action) && (LOG_WORDS.test(action) || CONTACT_WORDS.test(action)),
    'Low severity: log it for the team and reply to the customer; no need to page anyone.');
}

// customer message vs urgency
const apologises = /\b(sorry|apologi[sz]e|apologies)\b/.test(message);
const promisesUpdate = /\b(update|keep you posted|let you know|get back|hear from us)\b/.test(message);
const alarming = /\b(critical|disaster|catastroph|major outage|emergency|panic)\b/.test(message);
const promisesFixTime = /\b(fixed|resolved|working again) (in|within|by)\b/.test(message);

if (i.urgency === 'new') {
  rule('Tone fits urgency', !alarming, 'New incident: keep the customer message calm.');
} else if (i.urgency === 'ongoing') {
  rule('Tone fits urgency', promisesUpdate, 'Ongoing incident: tell customers an update is coming.');
} else {
  rule('Tone fits urgency', apologises && promisesUpdate,
    'Prolonged incident: apologise for the delay and say when they will hear from us.');
}
rule('No promised fix time', !promisesFixTime, "Don't promise customers a fix time we don't control.");

return [{ json: { ...check, validation: results, validation_ok: results.every((r) => r.ok) } }];
