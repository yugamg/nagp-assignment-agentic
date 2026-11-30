// Runs a Code-node script outside n8n with fake $input / $() / $runIndex.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const CODE_DIR = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'code');

const wrap = (json) => ({ json });

export function runNode(file, { input = {}, nodes = {}, runIndex = 0 } = {}) {
  const source = readFileSync(path.join(CODE_DIR, file), 'utf8');
  const items = (Array.isArray(input) ? input : [input]).map(wrap);
  const $input = { first: () => items[0], all: () => items };
  const $ = (name) => {
    if (!(name in nodes)) throw new Error(`test didn't provide node "${name}"`);
    const out = (Array.isArray(nodes[name]) ? nodes[name] : [nodes[name]]).map(wrap);
    return { first: () => out[0], all: () => out };
  };
  const fn = new Function('$input', '$', '$runIndex', source);
  return fn($input, $, runIndex).map((i) => i.json);
}

export const TEAMS = [
  { team: 'Payments backend', on_call_contact: 'payments-oncall@shopnow.example', escalation_channel: '#payments-oncall' },
  { team: 'Catalog and search', on_call_contact: 'catalog-oncall@shopnow.example', escalation_channel: '#catalog-search' },
];
export const HISTORY = ['INC-101', 'INC-087', 'INC-093', 'INC-078'].map((incident_id) => ({ incident_id }));
