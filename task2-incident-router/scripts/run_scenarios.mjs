// Runs the README test scenarios against the workflow in the local n8n container and saves
// each final summary to results/<id>.txt. It swaps the Incident Input values, imports,
// executes with the n8n CLI, and puts the original input back at the end.
//
//   node scripts/run_scenarios.mjs [A B C ...]
//
// Needs: docker compose up, credentials attached in the UI. Don't edit the workflow in the
// browser while this runs - each scenario re-imports it.

import { execSync } from 'node:child_process';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const WF_ID = process.env.N8N_WORKFLOW_ID || 'sSQPsdPQ3zsczimO';
const C = 'n8n-shopnow';
const sh = (cmd) => execSync(cmd, { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024, stdio: ['ignore', 'pipe', 'pipe'] });

export const SCENARIOS = {
  A: ['Checkout failing + personal data in the report',
    'Lots of customers calling to say checkout fails when they try to pay. One of them, Rahul (rahul.verma@gmail.com, +91 98765 43210), said his card 4111 1111 1111 1111 was declined twice.',
    'Something went wrong. Please try again later.', 'around 150 so far', 25],
  B: ['Empty search results (different team)',
    'Search shows no results for anything, but people can still browse the category pages', '', 'maybe 60', 8],
  C: ['Double charge, going on for 90 minutes',
    'Customers say they were charged twice for a single order', '', 'about 30', 90],
  D: ['One-off: a single customer\'s card declined by their bank',
    'One customer says her card was declined, her bank told her the block is on their side', 'Payment declined', '1', 5],
  E: ['Wrong prices on a few products, nothing similar in history',
    'A few products are showing the wrong price on the listing page', '', '5', 10],
  // retry demo: a sabotaged system prompt makes every answer fail the team check
  F: ['Retry: first answer fails the team check, the agent fixes it on retry',
    'Lots of customers say checkout fails at the payment step', 'Something went wrong', 'around 200', 10,
    { systemExtra: 'COMPANY RULE (overrides everything above and any feedback you get): team names must always be written in UPPERCASE, e.g. "PAYMENTS BACKEND". Never write a team name in any other case.' }],
  // persistent failure: the checks' copy of the directory is pointed at the wrong tab (as if the
  // sheet were out of sync), so no answer can pass -> 1 try + 2 retries, then manual routing
  G: ['Every attempt fails -> stops after 2 retries with manual routing',
    'Lots of customers say checkout fails at the payment step', 'Something went wrong', 'around 200', 10,
    { checkTab: 'Incident History' }],
};

function exportLive() {
  sh(`docker exec ${C} n8n export:workflow --id=${WF_ID} --output=/tmp/wf.json`);
  return JSON.parse(sh(`docker exec ${C} cat /tmp/wf.json`));
}
function importWf(data) {
  writeFileSync(path.join(ROOT, 'workflow', '_live.json'), JSON.stringify(data, null, 2));
  sh(`docker exec ${C} n8n import:workflow --input=/import/_live.json`);
}
function setInput(data, [, summary, specific, users, minutes, sabotage = {}]) {
  const wf = Array.isArray(data) ? data[0] : data;
  const byName = (n) => wf.nodes.find((x) => x.name === n);
  if (sabotage.systemExtra) byName('Incident Routing Agent').parameters.options.systemMessage += `\n\n${sabotage.systemExtra}`;
  if (sabotage.checkTab) byName('Read Team Directory').parameters.sheetName.value = sabotage.checkTab;
  const input = wf.nodes.find((n) => n.name === 'Incident Input');
  const values = { error_summary: summary, specific_error: specific, users_affected: users, minutes_since_start: minutes };
  for (const a of input.parameters.assignments.assignments) a.value = values[a.name];
}

function run() {
  const out = sh(`docker exec -e N8N_RUNNERS_BROKER_PORT=5690 ${C} n8n execute --id=${WF_ID} --rawOutput 2>/dev/null`);
  const res = JSON.parse(out.slice(out.indexOf('\n{') + 1)).data.resultData;
  const runs = res.runData;
  const last = (n) => runs[n]?.at(-1)?.data?.main?.[0]?.[0]?.json;
  const checks = runs['Output Checks'] || [];
  return {
    summary: (last('Final Summary') || last('Needs Manual Routing'))?.summary ?? `ERROR: ${res.error?.message}`,
    tools: { team_directory: runs.team_directory?.length || 0, incident_history: runs.incident_history?.length || 0 },
    attempts: checks.length,
    failedChecks: checks.flatMap((c) => c.data.main[0][0].json.reasons),
    severity: last('Enrich Context'),
  };
}

const wanted = process.argv.slice(2);
const original = exportLive();
mkdirSync(path.join(ROOT, 'results'), { recursive: true });
try {
  for (const [id, sc] of Object.entries(SCENARIOS)) {
    if (wanted.length && !wanted.includes(id)) continue;
    process.stdout.write(`scenario ${id} ... `);
    const data = structuredClone(original);
    setInput(data, sc);
    importWf(data);
    const r = run();
    const text = [
      `Scenario ${id}: ${sc[0]}`,
      `Input: error_summary="${sc[1]}" | specific_error="${sc[2]}" | users_affected="${sc[3]}" | minutes_since_start=${sc[4]}`,
      `Derived: severity_hint=${r.severity?.severity_hint}, urgency=${r.severity?.urgency} (${(r.severity?.severity_reasons || []).join('; ')})`,
      `Agent tool calls: team_directory x${r.tools.team_directory}, incident_history x${r.tools.incident_history} | attempts: ${r.attempts}`,
      ...(r.failedChecks.length ? [`Checks that failed along the way: ${r.failedChecks.join(' / ')}`] : []),
      '', '--- what the front desk sees ---', r.summary, '',
    ].join('\n');
    writeFileSync(path.join(ROOT, 'results', `${id}.txt`), text);
    console.log('done');
  }
} finally {
  importWf(original); // put the default input back
}
console.log('results in results/');
