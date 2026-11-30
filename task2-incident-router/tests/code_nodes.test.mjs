import { test } from 'node:test';
import assert from 'node:assert/strict';
import { runNode, TEAMS, HISTORY } from './harness.mjs';

// ---------- redaction ----------

test('masks emails, phones, card numbers and tokens', () => {
  const [out] = runNode('01_redact.js', {
    input: {
      error_summary: 'Customer priya.k@gmail.com (+91 98765 43210) says card 4111 1111 1111 1111 was charged twice',
      specific_error: 'Error: invalid key sk-live_9f8a7b6c5d4e3f2a1b0c, ref 9876543210',
      users_affected: '40',
      minutes_since_start: 20,
    },
  });
  const all = out.error_summary + ' ' + out.specific_error;
  for (const secret of ['priya.k@gmail.com', '98765 43210', '4111 1111 1111 1111', 'sk-live_9f8a7b6c5d4e3f2a1b0c', '9876543210']) {
    assert.ok(!all.includes(secret), `leaked ${secret}: ${all}`);
  }
  assert.match(out.error_summary, /\[EMAIL REDACTED\]/);
  assert.match(out.error_summary, /\[NUMBER REDACTED\]/);
  assert.match(out.specific_error, /\[TOKEN REDACTED\]/);
  assert.ok(out.redactions.count >= 5);
});

test('leaves normal text alone', () => {
  const [out] = runNode('01_redact.js', {
    input: { error_summary: 'Checkout shows error 502 on 3 pages since 10:15', specific_error: '', users_affected: '200', minutes_since_start: 5 },
  });
  assert.equal(out.error_summary, 'Checkout shows error 502 on 3 pages since 10:15');
  assert.equal(out.redactions.count, 0);
});

// ---------- enrichment ----------

const enrich = (summary, users, minutes) =>
  runNode('02_enrich.js', { input: { error_summary: summary, specific_error: '', users_affected: users, minutes_since_start: minutes } })[0];

test('severity from users affected + money at risk', () => {
  assert.equal(enrich('search shows nothing', '300', 5).severity_hint, 'high');
  assert.equal(enrich('search shows nothing', 'about 40', 5).severity_hint, 'medium');
  assert.equal(enrich('one product image missing', '2', 5).severity_hint, 'low');
  assert.equal(enrich('checkout fails at payment step', 'about 40', 5).severity_hint, 'high'); // bumped
  assert.equal(enrich('card declined', '1', 5).severity_hint, 'medium'); // money bump from low
  assert.equal(enrich('site is broken', 'everyone', 5).severity_hint, 'high');
  assert.equal(enrich('search slow', '2k', 5).users_affected_estimate, 2000);
});

test('scope', () => {
  assert.equal(enrich('x', '1', 5).scope, 'single customer');
  assert.equal(enrich('x', '30', 5).scope, 'several customers');
  assert.equal(enrich('x', 'everyone', 5).scope, 'widespread');
});

test('single-customer prompt tells the agent to check whether history even applies', () => {
  const one = runNode('03_build_prompt.js', { nodes: { 'Enrich Context': enrich('card declined by bank', '1', 5) } })[0];
  const many = runNode('03_build_prompt.js', { nodes: { 'Enrich Context': enrich('checkout broken', '200', 5) } })[0];
  assert.match(one.prompt, /Only ONE customer/);
  assert.doesNotMatch(many.prompt, /Only ONE customer/);
});

test('urgency thresholds', () => {
  assert.equal(enrich('x', '5', 10).urgency, 'new');
  assert.equal(enrich('x', '5', 45).urgency, 'ongoing');
  assert.equal(enrich('x', '5', 90).urgency, 'prolonged');
  assert.equal(enrich('one image missing', '2', 90).severity_hint, 'medium'); // prolonged bumps low
});

test('prompt is built from Enrich Context, not from the sheet rows coming in', () => {
  const incident = enrich('checkout fails at payment step', '150', 20);
  const [out] = runNode('03_build_prompt.js', { input: [{ incident_id: 'INC-101' }], nodes: { 'Enrich Context': incident } });
  assert.match(out.prompt, /checkout fails at payment step/);
  assert.match(out.prompt, /severity_hint: high/);
  assert.match(out.prompt, /urgency: ongoing/);
  assert.equal(out.incident_id, undefined);
});

// ---------- output checks ----------

const PROMPT_NODE = { severity_hint: 'high', urgency: 'new', error_summary: 'checkout broken', minutes_since_start: 5 };
const GOOD = {
  primary_team: 'Payments backend',
  on_call_contact: 'payments-oncall@shopnow.example',
  escalation_channel: '#payments-oncall',
  matched_incident_id: 'INC-101',
  matched_incident_team: 'Payments backend',
  history_checked: true,
  first_action: 'Post in #payments-oncall now and email payments-oncall@shopnow.example.',
  customer_message: "We're aware some payments are failing and we're looking into it.",
  reasoning: 'Matches INC-101.',
};
const check = (decision, runIndex = 0, prompt = PROMPT_NODE) =>
  runNode('04_output_checks.js', {
    input: { output: typeof decision === 'string' ? decision : '```json\n' + JSON.stringify(decision) + '\n```' },
    nodes: { 'Read Team Directory': TEAMS, 'Read Incident History': HISTORY, 'Build Agent Prompt': prompt },
    runIndex,
  })[0];

test('a correct answer passes (even wrapped in a code fence)', () => {
  const r = check(GOOD);
  assert.equal(r.passed, true, r.reasons.join('\n'));
  assert.equal(r.attempt, 1);
});

test('made-up team fails', () => {
  const r = check({ ...GOOD, primary_team: 'Payments Team' });
  assert.equal(r.passed, false);
  assert.match(r.reasons[0], /not a team in the Team Directory/);
});

test('made-up contact fails', () => {
  assert.equal(check({ ...GOOD, on_call_contact: 'john@shopnow.example' }).passed, false);
});

test('"just monitor" on a high severity incident fails', () => {
  const r = check({ ...GOOD, first_action: 'Just monitor the situation for now.' });
  assert.equal(r.passed, false);
  assert.match(r.reasons.join(' '), /not just monitor/);
});

test('monitor is fine for low severity', () => {
  const r = check({ ...GOOD, first_action: 'Monitor and log it.' }, 0, { ...PROMPT_NODE, severity_hint: 'low' });
  assert.equal(r.passed, true);
});

test('invented incident id fails, "None" passes', () => {
  assert.equal(check({ ...GOOD, matched_incident_id: 'INC-999' }).passed, false);
  assert.equal(check({ ...GOOD, matched_incident_id: 'None', matched_incident_team: 'None' }).passed, true);
});

test('if the directory cannot be read, nothing passes (and the reason says why)', () => {
  const r = runNode('04_output_checks.js', {
    input: { output: JSON.stringify(GOOD) },
    nodes: { 'Read Team Directory': [{}], 'Read Incident History': HISTORY, 'Build Agent Prompt': PROMPT_NODE },
  })[0];
  assert.equal(r.passed, false);
  assert.match(r.reasons[0], /No team names could be read/);
});

test('non-JSON answer fails and attempt comes from $runIndex', () => {
  const r = check('I think the payments team should handle it.', 2);
  assert.equal(r.passed, false);
  assert.equal(r.attempt, 3);
});

// ---------- retry + manual routing ----------

test('retry prompt contains the reasons and the previous answer', () => {
  const [out] = runNode('05_retry_feedback.js', {
    input: { attempt: 1, reasons: ['primary_team "X" is not a team'], raw_output: '{"primary_team":"X"}' },
    nodes: { 'Build Agent Prompt': { ...PROMPT_NODE, prompt: 'BASE PROMPT' } },
  });
  assert.match(out.prompt, /^BASE PROMPT/);
  assert.match(out.prompt, /retry 1 of 2/);
  assert.match(out.prompt, /primary_team "X" is not a team/);
});

test('manual routing message after the last attempt', () => {
  const [out] = runNode('06_manual_routing.js', {
    input: { attempt: 3, reasons: ['bad team'] },
    nodes: { 'Build Agent Prompt': PROMPT_NODE },
  });
  assert.equal(out.status, 'manual_routing_needed');
  assert.match(out.summary, /NEEDS MANUAL ROUTING/);
  assert.match(out.summary, /after 3 attempts/);
});

// ---------- validation + summary ----------

const validate = (decision, prompt) =>
  runNode('07_decision_validation.js', {
    input: { attempt: 1, decision },
    nodes: { 'Build Agent Prompt': prompt },
  })[0];

test('validation passes a well-matched answer', () => {
  const v = validate(GOOD, PROMPT_NODE);
  assert.equal(v.validation_ok, true, JSON.stringify(v.validation));
});

test('contacting the on-call channel counts as urgent for high severity', () => {
  const v = validate({ ...GOOD, first_action: 'post in the #payments-oncall channel and email payments-oncall@shopnow.example' }, PROMPT_NODE);
  assert.equal(v.validation.find((r) => r.check === 'Action fits severity').ok, true);
  const weak = validate({ ...GOOD, first_action: 'Send an email to the team when you get a chance.' }, PROMPT_NODE);
  assert.equal(weak.validation.find((r) => r.check === 'Action fits severity').ok, false);
});

test('validation warns: prolonged incident without apology, low severity paging', () => {
  const v1 = validate({ ...GOOD, customer_message: 'We are looking into it.' }, { ...PROMPT_NODE, urgency: 'prolonged' });
  assert.equal(v1.validation.find((r) => r.check === 'Tone fits urgency').ok, false);
  const v2 = validate({ ...GOOD, first_action: 'Page the on-call engineer now.' }, { ...PROMPT_NODE, severity_hint: 'low' });
  assert.equal(v2.validation.find((r) => r.check === 'Action fits severity').ok, false);
  const v3 = validate({ ...GOOD, customer_message: "It'll be fixed within 10 minutes." }, PROMPT_NODE);
  assert.equal(v3.validation.find((r) => r.check === 'No promised fix time').ok, false);
});

test('final summary is plain text with team, contacts and history', () => {
  const v = validate(GOOD, PROMPT_NODE);
  const [out] = runNode('08_final_summary.js', {
    input: v,
    nodes: { 'Build Agent Prompt': { ...PROMPT_NODE, redactions: { count: 2, types: ['EMAIL', 'PHONE'] } } },
  });
  assert.match(out.summary, /ROUTE TO: Payments backend/);
  assert.match(out.summary, /#payments-oncall/);
  assert.match(out.summary, /INC-101/);
  assert.match(out.summary, /2 personal\/secret detail/);
  assert.ok(!out.summary.trim().startsWith('{'));
});
