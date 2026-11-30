// Push edited Code-node files (and the agent system prompt) into the workflow that's
// already in n8n, keeping everything set up in the UI (credentials, positions...).
//
//   docker exec n8n-shopnow n8n export:workflow --id=<id> --output=/tmp/wf.json
//   docker cp n8n-shopnow:/tmp/wf.json workflow/_live.json
//   node scripts/sync_code_to_n8n.mjs workflow/_live.json
//   docker exec n8n-shopnow n8n import:workflow --input=/import/_live.json
//
// It also refreshes workflow/shopnow_incident_router.json (the deliverable) from the live
// copy, so the export has credential *references* (names/ids, never secrets).

import { readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const file = process.argv[2];
if (!file) throw new Error('usage: node scripts/sync_code_to_n8n.mjs <exported workflow json>');

const CODE_FILES = {
  'Redact Sensitive Text': '01_redact.js',
  'Enrich Context': '02_enrich.js',
  'Build Agent Prompt': '03_build_prompt.js',
  'Output Checks': '04_output_checks.js',
  'Retry With Feedback': '05_retry_feedback.js',
  'Needs Manual Routing': '06_manual_routing.js',
  'Decision Validation': '07_decision_validation.js',
  'Final Summary': '08_final_summary.js',
};
const read = (f) => readFileSync(path.join(ROOT, 'code', f), 'utf8');

let data = JSON.parse(readFileSync(file, 'utf8'));
const wf = Array.isArray(data) ? data[0] : data;
const TOOL_DESC = JSON.parse(read('tool_descriptions.json'));
let changed = 0;
for (const node of wf.nodes) {
  if (TOOL_DESC[node.name] && node.parameters.toolDescription !== TOOL_DESC[node.name]) {
    node.parameters.toolDescription = TOOL_DESC[node.name];
    changed++;
  }
  if (CODE_FILES[node.name] && node.parameters.jsCode !== read(CODE_FILES[node.name])) {
    node.parameters.jsCode = read(CODE_FILES[node.name]);
    changed++;
  }
  if (node.name === 'Incident Routing Agent') {
    const prompt = read('agent_system_prompt.md').trim();
    if (node.parameters.options?.systemMessage !== prompt) {
      node.parameters.options = { ...node.parameters.options, systemMessage: prompt };
      changed++;
    }
  }
}
writeFileSync(file, JSON.stringify(data, null, 2));
// deliverable: same workflow, without instance-specific bits
const clean = { ...wf };
for (const key of ['shared', 'activeVersion', 'versionId', 'triggerCount', 'createdAt', 'updatedAt']) delete clean[key];
writeFileSync(path.join(ROOT, 'workflow', 'shopnow_incident_router.json'), JSON.stringify(clean, null, 2));
console.log(`updated ${changed} node(s) in ${file}`);
