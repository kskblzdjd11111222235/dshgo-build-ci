#!/usr/bin/env node
// tool-console：一个"假大脑" ACP 代理。
//
// 它不连任何模型、不发任何网络请求。它做的事只有一件：
// 把你在输入框里打的命令，翻成对插件工具的 MCP 调用，把原始结果原样贴回来。
//
// 用法（在聊天框里直接发）：
//   /help                     看帮助
//   /tools                    列出所有可用工具（含插件带来的）
//   /tool <工具名>            看这个工具的参数说明
//   /call <工具名> {json}     调它；参数省略就是 {}
//   /raw <工具名> {json}      同上，但输出不截断
//   /log [行数]               看最近运行日志
//   /log clear                清空日志
//   /log path                 日志文件路径
//
// 帧格式：stdio 上按行分隔的 JSON（NDJSON），和 ACP / MCP 一致。
import { McpClient } from './mcp.mjs';
import { record, tail as tailLog, clear as clearLog, LOG_FILE } from './log.mjs';

const PROTOCOL_VERSION = 1;
const MAX_OUTPUT = 8000;
const CHUNK = 1800;

const sessions = new Map(); // sessionId -> { cwd, servers: McpClient[], tools: [{server, tool}] }
const pendingServers = []; // initialize 里提前带过来的 MCP 服务
let buffer = '';
let nextSession = 1;

function send(message) {
  process.stdout.write(`${JSON.stringify(message)}\n`);
}

function reply(id, result) {
  send({ jsonrpc: '2.0', id, result });
}

function replyError(id, message, code = -32000) {
  send({ jsonrpc: '2.0', id, error: { code, message } });
}

function note(method, params) {
  send({ jsonrpc: '2.0', method, params });
}

// 一次回合里分多条 agent_message_chunk 发，绕过单条消息体积限制。
function say(sessionId, text) {
  const value = String(text ?? '');
  for (let i = 0; i < value.length; i += CHUNK) {
    note('session/update', {
      sessionId,
      update: { sessionUpdate: 'agent_message_chunk', content: { type: 'text', text: value.slice(i, i + CHUNK) } },
    });
  }
}

function log(line, kind = 'console') {
  record(kind, line);
}

async function openServers(specs, session) {
  const list = [];
  for (const spec of specs ?? []) {
    if (!spec?.name || !spec?.command) continue;
    if (session.servers.some(client => client.name === spec.name)) continue;
    try {
      const client = await new McpClient(spec, { logger: line => log(line, 'mcp') }).start();
      await client.listTools();
      session.servers.push(client);
      log(`服务 ${spec.name} 就绪：${client.tools.length} 个工具（${client.tools.map(t => t.name).join(',')}）`, 'mcp');
      list.push(`${client.name}（${client.tools.length} 个工具）`);
    } catch (error) {
      log(`MCP 服务 ${spec.name} 起不来：${error?.message ?? error}`, 'error');
      list.push(`${spec.name}（失败：${error?.message ?? error}）`);
    }
  }
  return list;
}

function indexTools(session) {
  const rows = [];
  for (const client of session.servers) {
    for (const tool of client.tools) rows.push({ server: client.name, tool });
  }
  session.tools = rows;
  return rows;
}

function findTool(session, name) {
  const rows = indexTools(session);
  const exact = rows.filter(row => row.tool.name === name);
  if (exact.length === 1) return exact[0];
  if (exact.length > 1) return { error: `有多个工具叫 ${name}，请写成 <服务名>.<工具名>：${exact.map(row => `${row.server}.${row.tool.name}`).join('、')}` };
  const dot = name.indexOf('.');
  if (dot > 0) {
    const server = name.slice(0, dot);
    const tool = name.slice(dot + 1);
    const hit = rows.find(row => row.server === server && row.tool.name === tool);
    if (hit) return hit;
  }
  const fuzzy = rows.filter(row => row.tool.name.endsWith(name) || row.tool.name.includes(name));
  if (fuzzy.length === 1) return fuzzy[0];
  return { error: `没找到工具：${name}。发 /tools 看全部。` };
}

function schemaHint(tool) {
  const schema = tool.inputSchema ?? {};
  const properties = schema.properties ?? {};
  const required = new Set(schema.required ?? []);
  const keys = Object.keys(properties);
  if (keys.length === 0) return '（无参数）';
  return keys
    .map(key => {
      const property = properties[key] ?? {};
      const type = property.type ?? (Array.isArray(property.anyOf) ? property.anyOf.map(p => p.type).join('|') : 'any');
      const mark = required.has(key) ? '必填' : '可选';
      const desc = typeof property.description === 'string' ? property.description.slice(0, 60) : '';
      return `  · ${key}: ${type}（${mark}）${desc}`;
    })
    .join('\n');
}

function parseArgs(text) {
  const trimmed = text.trim();
  if (!trimmed) return {};
  let value;
  try {
    value = JSON.parse(trimmed);
  } catch (error) {
    return { error: `参数不是合法 JSON：${error.message}` };
  }
  if (value === null || typeof value !== 'object' || Array.isArray(value)) {
    return { error: '参数必须是一个 JSON 对象，例如 {"text":"在吗"}' };
  }
  return { value };
}

const HELP = [
  '工具台（无模型）· 你发命令，我调工具，结果原样回你',
  '',
  '/tools                 列出全部工具',
  '/tool <工具名>         看参数说明',
  '/call <工具名> {json}  调用，例：/call jj_send_message {"text":"在吗"}',
  '/raw <工具名> {json}   调用并不截断输出',
  '/status                看当前接上的 MCP 服务和 session',
  '/log [行数]            看最近的运行日志（默认 80 行）',
  '/log clear             清空日志',
  '/log path              日志文件在哪',
  '',
  '普通文字不会有任何反应，这里没有模型。',
].join('\n');

async function handlePrompt(id, { sessionId, prompt }) {
  const session = sessions.get(sessionId);
  if (!session) return replyError(id, `未知会话：${sessionId}`);
  const text = (prompt ?? [])
    .filter(part => part?.type === 'text' && typeof part.text === 'string')
    .map(part => part.text)
    .join('\n')
    .trim();

  if (!text) {
    say(sessionId, HELP);
    return reply(id, { stopReason: 'end_turn' });
  }

  const [command, ...rest] = text.split(/\s+/);
  const tail = text.slice(command.length).trim();

  try {
    if (command === '/help' || command === '/?') {
      say(sessionId, HELP);
    } else if (command === '/status') {
      const rows = indexTools(session);
      say(sessionId, [
        `session: ${sessionId}`,
        `cwd: ${session.cwd ?? '(未提供)'}`,
        `MCP 服务: ${session.servers.length ? session.servers.map(c => `${c.name}(${c.tools.length})`).join('、') : '（没有）'}`,
        `工具合计: ${rows.length}`,
      ].join('\n'));
    } else if (command === '/log') {
      const arg = tail.trim().toLowerCase();
      if (arg === 'clear') {
        say(sessionId, clearLog() ? '日志已清空。' : '清空失败：日志文件写不进去。');
      } else if (arg === 'path') {
        say(sessionId, `日志文件：\n${LOG_FILE}\n\n（也能在 App 的诊断里找 stderr 那份）`);
      } else {
        const n = Number.parseInt(arg, 10);
        say(sessionId, tailLog(Number.isFinite(n) ? n : 80));
      }
    } else if (command === '/tools') {
      const rows = indexTools(session);
      if (rows.length === 0) {
        say(sessionId, '当前没有可用工具。先确认插件已经装上并且启用了。');
      } else {
        const lines = rows.map(row => `· ${row.tool.name}  [${row.server}]  ${(row.tool.description ?? '').split('\n')[0].slice(0, 70)}`);
        say(sessionId, `共 ${rows.length} 个工具：\n${lines.join('\n')}`);
      }
    } else if (command === '/tool') {
      const target = findTool(session, tail);
      if (target.error) say(sessionId, target.error);
      else say(sessionId, `${target.tool.name}  [${target.server}]\n${target.tool.description ?? ''}\n参数：\n${schemaHint(target.tool)}`);
    } else if (command === '/call' || command === '/raw') {
      const match = tail.match(/^(\S+)\s*([\s\S]*)$/);
      if (!match) {
        say(sessionId, '用法：/call <工具名> {json}');
      } else {
        const [, name, argText] = match;
        const target = findTool(session, name);
        if (target.error) {
          say(sessionId, target.error);
        } else {
          const parsed = parseArgs(argText);
          if (parsed.error) {
            say(sessionId, parsed.error);
          } else {
            const started = Date.now();
            log(`调用 ${target.server}.${target.tool.name} 参数=${JSON.stringify(parsed.value).slice(0, 300)}`, 'call');
            const result = await session.servers.find(client => client.name === target.server).callTool(target.tool.name, parsed.value);
            const elapsed = Date.now() - started;
            log(`返回 ${target.server}.${target.tool.name} ${elapsed}ms isError=${result?.isError === true} 长度=${JSON.stringify(result ?? null).length}`, 'call');
            const body = JSON.stringify(result, null, 2) ?? 'null';
            const shown = command === '/raw' || body.length <= MAX_OUTPUT ? body : `${body.slice(0, MAX_OUTPUT)}\n…（已截断，共 ${body.length} 字，用 /raw 看全文）`;
            say(sessionId, `调用 ${target.tool.name} · ${elapsed}ms\n${shown}`);
          }
        }
      }
    } else {
      say(sessionId, `不认识这条命令：${command}\n\n${HELP}`);
    }
  } catch (error) {
    log(`命令 ${command} 失败：${error?.message ?? error}`, 'error');
    say(sessionId, `调用失败：${error?.message ?? error}\n（细节已写进日志，发 /log 看）`);
  }

  return reply(id, { stopReason: 'end_turn' });
}

async function handle(message) {
  const { id, method, params } = message;
  if (method === undefined) return;

  if (method === 'initialize') {
    const carried = Array.isArray(params?.mcpServers) ? params.mcpServers : [];
    if (carried.length) pendingServers.push(...carried);
    return reply(id, {
      protocolVersion: PROTOCOL_VERSION,
      agentCapabilities: { loadSession: false, promptCapabilities: { image: false, audio: false, embeddedContext: false } },
      authMethods: [],
    });
  }

  if (method === 'authenticate') return reply(id, {});

  if (method === 'session/new') {
    const sessionId = `console-${nextSession++}`;
    const session = { cwd: params?.cwd, servers: [], tools: [] };
    sessions.set(sessionId, session);
    const specs = [...pendingServers.splice(0, pendingServers.length), ...(Array.isArray(params?.mcpServers) ? params.mcpServers : [])];
    const lines = await openServers(specs, session);
    const rows = indexTools(session);
    log(`会话 ${sessionId} 打开：${rows.length} 个工具，MCP 服务 ${session.servers.length} 个`);
    reply(id, { sessionId, modes: null });
    say(sessionId, [
      `工具台就绪：${rows.length} 个工具，来自 ${session.servers.length} 个 MCP 服务。`,
      lines.length ? `接入：${lines.join('、')}` : '（没有拿到任何 MCP 服务）',
      '发 /help 看用法，发 /log 看运行日志。',
    ].join('\n'));
    return;
  }

  if (method === 'session/prompt') return handlePrompt(id, params ?? {});

  if (method === 'session/cancel') {
    if (id !== undefined) reply(id, {});
    return;
  }

  if (method === 'session/load' || method === 'session/resume') {
    return replyError(id, `不支持 ${method}：这个代理不保存历史，每次都是新会话`);
  }

  if (id !== undefined) replyError(id, `未实现的方法：${method}`, -32601);
}

log(`工具台启动 · node ${process.version} · DSH_HOME=${process.env.DSH_HOME || '(未设置)'} · 日志=${LOG_FILE}`);

process.stdin.setEncoding('utf8');
process.stdin.on('data', chunk => {
  buffer += chunk;
  let index;
  while ((index = buffer.indexOf('\n')) >= 0) {
    const line = buffer.slice(0, index).trim();
    buffer = buffer.slice(index + 1);
    if (!line) continue;
    let message;
    try {
      message = JSON.parse(line);
    } catch {
      log(`忽略无法解析的行：${line.slice(0, 200)}`, 'error');
      continue;
    }
    handle(message).catch(error => {
      log(`处理 ${message?.method} 失败：${error?.stack ?? error}`, 'error');
      if (message?.id !== undefined) replyError(message.id, String(error?.message ?? error));
    });
  }
});

process.stdin.on('end', () => {
  for (const session of sessions.values()) for (const client of session.servers) client.close();
  process.exit(0);
});

for (const signal of ['SIGTERM', 'SIGINT']) {
  process.on(signal, () => {
    for (const session of sessions.values()) for (const client of session.servers) client.close();
    process.exit(0);
  });
}
