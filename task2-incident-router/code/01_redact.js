// Redact Sensitive Text
// Front desk agents paste customer messages straight in, so mask anything personal
// or secret before the text goes anywhere near the LLM. We keep a count of what was
// masked (never the values) so the summary can mention it.

const RULES = [
  { label: 'EMAIL', re: /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g },
  // API keys / tokens: sk-..., pk_..., "Bearer xyz", or long random-looking strings
  // that mix letters and digits (24+ chars).
  {
    label: 'TOKEN',
    re: /\b(?:sk|pk|rk|tok|key|api)[-_][A-Za-z0-9_-]{8,}|\bBearer\s+[A-Za-z0-9._-]{10,}|\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{24,}\b/g,
  },
  // card numbers and other long digit runs: 13+ digits, spaces/dashes allowed
  { label: 'NUMBER', re: /\b(?:\d[ -]?){12,}\d\b/g },
  // phone numbers: +91 98765 43210, (555) 123-4567, 9876543210 ...
  {
    label: 'PHONE',
    re: /(?:\+\d{1,3}[\s-]?)?(?:\(\d{2,4}\)[\s-]?)?\d{2,5}(?:[\s-]\d{2,5}){1,3}\b|\+?\b\d{10,12}\b/g,
    // only count it as a phone if it has enough digits (so "error 502 on 3 pages" survives)
    keep: (m) => m.replace(/\D/g, '').length < 8,
  },
];

const found = {};

function redact(text) {
  if (text === undefined || text === null) return '';
  let out = String(text);
  for (const rule of RULES) {
    out = out.replace(rule.re, (match) => {
      if (rule.keep && rule.keep(match)) return match;
      found[rule.label] = (found[rule.label] || 0) + 1;
      return `[${rule.label} REDACTED]`;
    });
  }
  return out;
}

const input = $input.first().json;

return [{
  json: {
    error_summary: redact(input.error_summary),
    specific_error: redact(input.specific_error),
    users_affected: String(input.users_affected ?? '').trim(),
    minutes_since_start: input.minutes_since_start,
    redactions: {
      count: Object.values(found).reduce((a, b) => a + b, 0),
      types: Object.keys(found),
    },
  },
}];
