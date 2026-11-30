// Builds workflow/shopnow_incident_router.json from the Code-node files in code/.
// I keep the JavaScript in separate files so I can unit-test it (tests/) and so the
// diff is readable. Run:  node scripts/build_workflow.mjs [sheet-url]
//
// Built against n8n 2.49 (AI Agent 3.1, Google Sheets 4.7, IF 2.4, Set 3.5, Code 2).

import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const code = (f) => readFileSync(path.join(ROOT, 'code', f), 'utf8');
const SHEET_URL = process.argv[2] || 'https://docs.google.com/spreadsheets/d/PASTE_YOUR_SHEET_ID_HERE/edit';

const sheetDoc = { __rl: true, mode: 'url', value: SHEET_URL };
const tab = (name) => ({ __rl: true, mode: 'name', value: name });

const nodes = [];
const at = (x, y) => [x * 220, y * 200];
function node(name, type, typeVersion, position, parameters = {}, extra = {}) {
  nodes.push({ id: randomUUID(), name, type, typeVersion, position, parameters, ...extra });
}
const codeNode = (name, file, position, notes) =>
  node(name, 'n8n-nodes-base.code', 2, position, { jsCode: code(file) }, notes ? { notes, notesInFlow: true } : {});

// ---------- 1. input ----------
node('When clicking ‘Execute workflow’', 'n8n-nodes-base.manualTrigger', 1, at(0, 1));
node('Incident Input', 'n8n-nodes-base.set', 3.5, at(1, 1), {
  assignments: {
    assignments: [
      ['error_summary', 'string', 'Lots of customers calling to say checkout fails when they try to pay. One of them, Rahul (rahul.verma@gmail.com, +91 98765 43210), said his card 4111 1111 1111 1111 was declined twice.'],
      ['specific_error', 'string', 'Something went wrong. Please try again later.'],
      ['users_affected', 'string', 'around 150 so far'],
      ['minutes_since_start', 'number', 25],
    ].map(([name, type, value]) => ({ id: randomUUID(), name, type, value })),
  },
  options: {},
}, { notes: 'Edit these four fields for each test. See README for more scenarios.', notesInFlow: true });

// ---------- 2-3. guardrail + enrichment ----------
codeNode('Redact Sensitive Text', '01_redact.js', at(2, 1), 'Masks emails, phones, card numbers, tokens');
codeNode('Enrich Context', '02_enrich.js', at(3, 1), 'severity_hint + urgency');

// read the sheet once up front; the checks after the agent compare against these rows
node('Read Team Directory', 'n8n-nodes-base.googleSheets', 4.7, at(4, 1),
  { documentId: sheetDoc, sheetName: tab('Team Directory'), options: {} },
  { executeOnce: true, alwaysOutputData: true, notes: 'Source of truth for the checks', notesInFlow: true });
node('Read Incident History', 'n8n-nodes-base.googleSheets', 4.7, at(5, 1),
  { documentId: sheetDoc, sheetName: tab('Incident History'), options: {} },
  { executeOnce: true, alwaysOutputData: true });
codeNode('Build Agent Prompt', '03_build_prompt.js', at(6, 1));

// ---------- 4. agent ----------
node('Incident Routing Agent', '@n8n/n8n-nodes-langchain.agent', 3.1, at(7.5, 1), {
  promptType: 'define',
  text: '={{ $json.prompt }}',
  options: { systemMessage: code('agent_system_prompt.md').trim(), maxIterations: 6 },
});
node('OpenAI Chat Model', '@n8n/n8n-nodes-langchain.lmChatOpenAi', 1.3, at(7, 2.2), {
  model: { __rl: true, mode: 'list', value: 'gpt-4o-mini', cachedResultName: 'gpt-4o-mini' },
  options: { temperature: 0 },
});
node('team_directory', 'n8n-nodes-base.googleSheetsTool', 4.7, at(7.8, 2.2), {
  descriptionType: 'manual',
  toolDescription:
    'Team Directory: the list of ShopNow engineering teams. Each row has the team name, what it owns, ' +
    'the symptoms customers typically report for its problems, its on-call email and its escalation channel. ' +
    'Use it to choose which team owns an incident and to get that team\'s exact contact details.',
  documentId: sheetDoc, sheetName: tab('Team Directory'), options: {},
});
node('incident_history', 'n8n-nodes-base.googleSheetsTool', 4.7, at(8.6, 2.2), {
  descriptionType: 'manual',
  toolDescription:
    'Incident History: past production incidents. Each row has an incident_id, the symptoms that were ' +
    'reported, the team that resolved it, the root cause and the resolution. Use it to check whether ' +
    'something like the current incident has happened before and which team fixed it.',
  documentId: sheetDoc, sheetName: tab('Incident History'), options: {},
});

// ---------- 5. checks + bounded retry ----------
codeNode('Output Checks', '04_output_checks.js', at(9, 1), 'Team, contacts, severity, incident ID');
const cond = (left, operator, right = '') => ({
  conditions: {
    options: { caseSensitive: true, leftValue: '', typeValidation: 'strict', version: 2 },
    conditions: [{ id: randomUUID(), leftValue: left, rightValue: right, operator }],
    combinator: 'and',
  },
  options: {},
});
node('Checks passed?', 'n8n-nodes-base.if', 2.4, at(10, 1),
  cond('={{ $json.passed }}', { type: 'boolean', operation: 'true', singleValue: true }));
node('Retries left?', 'n8n-nodes-base.if', 2.4, at(11, 2),
  cond('={{ $json.attempt }}', { type: 'number', operation: 'lt' }, 3),
  { notes: '1 try + max 2 retries', notesInFlow: true });
codeNode('Retry With Feedback', '05_retry_feedback.js', at(12, 2.6));
codeNode('Needs Manual Routing', '06_manual_routing.js', at(12, 1.6));

// ---------- 6-7. validation + output ----------
codeNode('Decision Validation', '07_decision_validation.js', at(11, 0.6), 'Action vs severity, tone vs urgency');
codeNode('Final Summary', '08_final_summary.js', at(12, 0.6));

// ---------- wiring ----------
const main = (to, index = 0) => ({ node: to, type: 'main', index });
const connections = {
  'When clicking ‘Execute workflow’': { main: [[main('Incident Input')]] },
  'Incident Input': { main: [[main('Redact Sensitive Text')]] },
  'Redact Sensitive Text': { main: [[main('Enrich Context')]] },
  'Enrich Context': { main: [[main('Read Team Directory')]] },
  'Read Team Directory': { main: [[main('Read Incident History')]] },
  'Read Incident History': { main: [[main('Build Agent Prompt')]] },
  'Build Agent Prompt': { main: [[main('Incident Routing Agent')]] },
  'Incident Routing Agent': { main: [[main('Output Checks')]] },
  'Output Checks': { main: [[main('Checks passed?')]] },
  'Checks passed?': { main: [[main('Decision Validation')], [main('Retries left?')]] },
  'Retries left?': { main: [[main('Retry With Feedback')], [main('Needs Manual Routing')]] },
  'Retry With Feedback': { main: [[main('Incident Routing Agent')]] },
  'Decision Validation': { main: [[main('Final Summary')]] },
  'OpenAI Chat Model': { ai_languageModel: [[{ node: 'Incident Routing Agent', type: 'ai_languageModel', index: 0 }]] },
  team_directory: { ai_tool: [[{ node: 'Incident Routing Agent', type: 'ai_tool', index: 0 }]] },
  incident_history: { ai_tool: [[{ node: 'Incident Routing Agent', type: 'ai_tool', index: 0 }]] },
};

const workflow = {
  name: 'ShopNow - Smart Incident Response Agent',
  nodes,
  connections,
  settings: { executionOrder: 'v1' },
  pinData: {},
  meta: { templateCredsSetupCompleted: false },
};

mkdirSync(path.join(ROOT, 'workflow'), { recursive: true });
const out = path.join(ROOT, 'workflow', 'shopnow_incident_router.json');
writeFileSync(out, JSON.stringify(workflow, null, 2));
console.log(`wrote ${out} (${nodes.length} nodes, sheet: ${SHEET_URL})`);
