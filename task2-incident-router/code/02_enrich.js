// Enrich Context: work out severity_hint and urgency from what the front desk typed.
//
// Thresholds (my choice, explained in the README):
//   users affected   <10 -> low,  10-99 -> medium,  100+ -> high   ("everyone"/"all" = high)
//   money at risk    checkout / payment / charged / refund words bump severity one level,
//                    because every minute there is lost orders or wrongly charged customers
//   urgency          <15 min -> new,  15-60 min -> ongoing,  >60 min -> prolonged
//   prolonged + low  -> medium, a problem that hasn't gone away in an hour needs an owner

const LEVELS = ['low', 'medium', 'high'];
const input = $input.first().json;
const text = `${input.error_summary} ${input.specific_error}`.toLowerCase();
const reasons = [];

function parseUsers(raw) {
  const s = String(raw || '').toLowerCase().replace(/,/g, '');
  if (/\b(all|everyone|every customer|every user|nobody can|no one can|whole site)\b/.test(s)) {
    return { count: null, everyone: true };
  }
  const m = s.match(/(\d+(?:\.\d+)?)\s*(k|thousand)?/);
  if (!m) return { count: null, everyone: false };
  let n = parseFloat(m[1]);
  if (m[2]) n *= 1000;
  return { count: Math.round(n), everyone: false };
}

const users = parseUsers(input.users_affected);
let level;
if (users.everyone) {
  level = 2;
  reasons.push('reported as affecting everyone');
} else if (users.count === null) {
  level = 1;
  reasons.push('number of affected customers unknown, assuming medium');
} else if (users.count >= 100) {
  level = 2;
  reasons.push(`${users.count} customers affected (100+)`);
} else if (users.count >= 10) {
  level = 1;
  reasons.push(`${users.count} customers affected (10-99)`);
} else {
  level = 0;
  reasons.push(`${users.count} customer(s) affected (under 10)`);
}

const moneyWords = /(checkout|payment|pay |paying|charged|charge|card|refund|order stuck|can't buy|cannot buy)/;
if (moneyWords.test(text) && level < 2) {
  level += 1;
  reasons.push('money at risk (checkout/payment problem)');
}

const minutes = Number(input.minutes_since_start) || 0;
let urgency;
if (minutes < 15) urgency = 'new';
else if (minutes <= 60) urgency = 'ongoing';
else urgency = 'prolonged';

if (urgency === 'prolonged' && level === 0) {
  level = 1;
  reasons.push('still happening after an hour');
}

// scope: helps the agent tell a one-off customer problem from a system incident
const scope = users.everyone || (users.count ?? 10) >= 100 ? 'widespread'
  : users.count === 1 ? 'single customer' : 'several customers';

return [{
  json: {
    ...input,
    scope,
    users_affected_estimate: users.everyone ? 'everyone' : users.count,
    minutes_since_start: minutes,
    severity_hint: LEVELS[level],
    urgency,
    severity_reasons: reasons,
  },
}];
