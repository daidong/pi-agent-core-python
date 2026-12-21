// node reference/provider-1.10-probe.mjs /path/to/node_modules/@earendil-works/pi-ai
// Observe only the selected request fields; never send the payload.
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const pkg = resolve(process.argv[2]);
const {name, version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
if (name !== '@earendil-works/pi-ai' || version !== '1.10.0') throw Error('Unexpected reference package');

function collectSchemas(value, path, fields) {
  if (!value || typeof value !== 'object') return;
  for (const [key, child] of Object.entries(value)) {
    if (key === 'input_schema') {
      for (const field of ['additionalProperties', '$schema']) {
        if (Object.hasOwn(child, field)) fields[`${path}/${key}/${field}`] = child[field];
      }
    } else collectSchemas(child, `${path}/${key}`, fields);
  }
}

const requests = {};
for (const file of [
  'anthropic-request-replay.json', 'anthropic-request-tools-image.json',
  'session-anthropic-collapse-budget.json', 'session-anthropic-native-tools.json',
  'session-anthropic-oauth-effort.json', 'session-anthropic-redefinition.json',
  'session-anthropic-thinking-off.json', 'codex-request-tools-image.json',
  'completions-format-baseten.json', 'completions-format-string-thinking.json',
  'completions-midconvo-tools.json', 'completions-openrouter.json', 'completions-request-replay.json',
]) {
  const f = JSON.parse(readFileSync(new URL(`../compat/provider-fixtures/${file}`, import.meta.url)));
  const api = f.provider === 'anthropic' ? 'anthropic-messages' :
    f.provider === 'openai-completions' ? f.provider : 'openai-codex-responses';
  const model = {id:'test-model', name:'Test', api, provider:f.provider, reasoning:true,
    input:['text','image'], maxTokens:4096, contextWindow:100000,
    cost:{input:0, output:0, cacheRead:0, cacheWrite:0}, ...f.model, baseUrl:f.base_url ?? 'https://fixture.test'};
  const mod = await import(pathToFileURL(resolve(pkg, `dist/api/${api}.js`)));
  const stream = f.entry === 'simple' ? mod.streamSimple : mod.stream;
  let body;
  const result = await stream(model, f.context, {
    apiKey:f.api_key ?? (f.oauth ? 'sk-ant-oat-fixture' : 'fixture'), ...f.options,
    maxRetries:0, transport:'sse', fetch:async()=>{throw Error('Unexpected fetch')},
    onPayload(params){body=params; throw Error('Captured')},
  }).result();
  if (!body) throw Error(`${file}: ${result.errorMessage}`);
  const fields = {};
  if (f.provider === 'anthropic') collectSchemas(body, '/request/body', fields);
  else if (api === 'openai-completions') {
    body.messages.forEach(({role}, i) => {
      if (role === 'system' || role === 'developer') fields[`/request/body/messages/${i}/role`] = role;
    });
  }
  else if (body.max_output_tokens !== undefined) fields['/request/body/max_output_tokens'] = body.max_output_tokens;
  if (!Object.keys(fields).length) throw Error(`Missing fields: ${file}`);
  requests[file] = fields;
}
console.log(JSON.stringify({source:`${name}@${version}`, requests}, null, 2));
