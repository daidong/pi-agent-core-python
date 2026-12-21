// Offline protocol capture. No credentials or remote services are used.
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const pkg = resolve(process.argv[2]);
const read = path => JSON.parse(readFileSync(path, 'utf8'));
const {name, version} = read(resolve(pkg, 'package.json'));
if (name !== '@earendil-works/pi-ai' || version !== '1.10.0') throw Error('Unexpected reference package');
const api = id => import(pathToFileURL(resolve(pkg, `dist/api/${id}.js`)));
const model = (provider, api, id) => read(resolve(pkg, `dist/providers/data/${provider}.json`))[api][`chat:${id}`];
const fixture = read(new URL('../compat/websocket-fixtures/codex-continuation-tool-loop.json', import.meta.url));
const sent = [];
let connections = 0;
globalThis.fetch = async () => {throw Error('Unexpected fetch')};
globalThis.WebSocket = class extends EventTarget {
  static OPEN = 1;
  readyState = 1;
  id = ++connections;
  constructor() {super(); queueMicrotask(() => this.dispatchEvent(new Event('open')))}
  send(data) {
    sent.push({connection:this.id, body:JSON.parse(data)});
    const events = fixture.responses[sent.length-1] ?? fixture.responses.at(-1);
    queueMicrotask(() => {
      for (const event of events) this.dispatchEvent(new MessageEvent('message',{data:JSON.stringify(event)}));
    });
  }
  close() {this.readyState=3;}
};
const codex = await api('openai-codex-responses');
const m = model('openai-codex', 'openai-codex-responses', 'gpt-6.1-terra');
const settings = [
  {maxTokens:512, reasoning:'high'}, {maxTokens:256, reasoning:'high'},
  {maxTokens:256, reasoning:'low'}, {maxTokens:512, reasoning:'off', temperature:0.1},
];
const extra = [{role:'user', content:'replay', timestamp:8}];
const messages = [];
const stops = [];
try {
  for (const [i, options] of settings.entries()) {
    messages.push(...(fixture.turns[i] ?? extra));
    const result = await codex.streamSimple({...m,baseUrl:'https://fixture.test'}, {messages}, {
      ...options, apiKey:fixture.api_key, sessionId:fixture.options.sessionId, transport:'websocket-cached', maxRetries:0,
    }).result();
    if (result.stopReason==='error') throw Error(result.errorMessage);
    stops.push(result.stopReason==='toolUse'?'tool_use':result.stopReason);
    messages.push(result);
  }
} finally {codex.closeOpenAICodexWebSocketSessions()}

const responses = await api('openai-responses');
const affinity = {};
for (const host of ['api.openai.com','openrouter.ai']) {
  const m = {...model('openai','openai-responses','gpt-5.4'),baseUrl:`https://${host}/v1`};
  await responses.stream(m,{messages:extra},{apiKey:'sk-fixture', sessionId:'id',maxRetries:0,
    fetch:async (url, init) => {
      const headers = new Headers(init?.headers ?? url.headers);
      affinity[host] = Object.fromEntries([...headers].filter(([k])=>['session-id','x-client-request-id','x-session-id'].includes(k)));
      return new Response('data: [DONE]\n\n',{headers:{'content-type':'text/event-stream'}});
    },
  }).result();
  if (!Object.keys(affinity[host] ?? {}).length) throw Error(`No affinity headers: ${host}`);
}
const anthropic = await api('anthropic-messages');
const names = {};
for (const flag of [true,false]) {
  const toolsAdded = [{name:'bash',description:'shell',parameters:{type:'object',properties:{}}}];
  const context = {messages:[{role:'system',content:'policy',timestamp:0,toolsAdded}, ...extra]};
  const result = await anthropic.stream(model('anthropic','anthropic-messages','claude-opus-5-5'), context, {
    apiKey:'sk-ant-oat-fixture',claudeCodeToolNames:flag,maxRetries:0,
    onPayload(body){names[String(flag)]=body.tools[0].name;throw Error('Captured')},
  }).result();
  if (!names[String(flag)]) throw Error(`No OAuth declaration: ${result.errorMessage}`);
}
console.log(JSON.stringify({source:`${name}@${version}`,model:m.id, settings, extra, websocket:{sent,stops}, affinity, names},null,2));
