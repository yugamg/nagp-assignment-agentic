// Retry With Feedback: send the agent its own answer plus what was wrong with it.
// The base prompt comes from Build Agent Prompt, which only ran once.

const check = $input.first().json;
const base = $('Build Agent Prompt').first().json;

const prompt = `${base.prompt}

IMPORTANT - this is retry ${check.attempt} of 2. Your previous answer failed these automatic checks:
${check.reasons.map((r) => `- ${r}`).join('\n')}

Your previous answer was:
${check.raw_output}

Use the tools again if you need to, fix the problems above, and reply with the corrected JSON only.`;

return [{ json: { ...base, prompt } }];
