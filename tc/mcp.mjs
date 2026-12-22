// 极简 MCP stdio 客户端：够用就好（initialize / tools/list / tools/call）。
// 协议帧和 ACP 一样都是按行分隔的 JSON（NDJSON），一次一行，不打包 Content-Length。
import { spawn } from 'node:child_process';
import { EventEmitter } from 'node:events';

const PROTOCOL_VERSION = '2024-11-05';
const DEFAULT_TIMEOUT_MS = 120_000;

export class McpClient extends EventEmitter {
  #child;
  #buffer = '';
  #nextId = 1;
  #pending = new Map();
  #closed = false;
  #server;
  tools = [];

  constructor(server, { timeoutMs = DEFAULT_TIMEOUT_MS, logger } = {}) {
    super();
    this.#server = server;
    this.timeoutMs = timeoutMs;
    this.logger = logger ?? (() => {});
  }

  get name() {
    return this.#server.name;
  }

  async start() {
    const { command, args = [], env } = this.#server;
    this.#child = spawn(command, args, {
      stdio: ['pipe', 'pipe', 'pipe'],
      env: env === undefined ? process.env : { ...process.env, ...env },
    });
    this.#child.on('error', error => this.#failAll(error));
    this.#child.on('exit', code => {
      this.#closed = true;
      this.#failAll(new Error(`MCP 服务 ${this.name} 退出，code=${code}`));
    });
    this.#child.stdout.setEncoding('utf8');
    this.#child.stdout.on('data', chunk => this.#onData(chunk));
    this.#child.stderr.setEncoding('utf8');
    this.#child.stderr.on('data', chunk => this.logger(`[${this.name} stderr] ${chunk.trimEnd()}`));

    await this.#request('initialize', {
      protocolVersion: PROTOCOL_VERSION,
      capabilities: {},
      clientInfo: { name: 'tool-console', version: '1.1.0' },
    });
    this.#notify('notifications/initialized', {});
    return this;
  }

  async listTools() {
    const result = await this.#request('tools/list', {});
    this.tools = Array.isArray(result?.tools) ? result.tools : [];
    return this.tools;
  }

  async callTool(name, args) {
    const result = await this.#request('tools/call', { name, arguments: args ?? {} });
    return result;
  }

  close() {
    if (this.#closed) return;
    this.#closed = true;
    try {
      this.#child?.kill('SIGTERM');
    } catch {
      // 进程可能早已退出，忽略
    }
  }

  #onData(chunk) {
    this.#buffer += chunk;
    let index;
    while ((index = this.#buffer.indexOf('\n')) >= 0) {
      const line = this.#buffer.slice(0, index).trim();
      this.#buffer = this.#buffer.slice(index + 1);
      if (!line) continue;
      let message;
      try {
        message = JSON.parse(line);
      } catch {
        this.logger(`[${this.name} 无法解析的行] ${line.slice(0, 200)}`);
        continue;
      }
      this.#dispatch(message);
    }
  }

  #dispatch(message) {
    if (message.id === undefined || message.id === null) {
      if (message.method) this.emit('notification', message);
      return;
    }
    const waiter = this.#pending.get(message.id);
    if (!waiter) return;
    this.#pending.delete(message.id);
    clearTimeout(waiter.timer);
    if (message.error) waiter.reject(new Error(message.error.message ?? 'MCP 调用失败'));
    else waiter.resolve(message.result);
  }

  #failAll(error) {
    for (const [id, waiter] of this.#pending) {
      clearTimeout(waiter.timer);
      waiter.reject(error);
      this.#pending.delete(id);
    }
  }

  #write(message) {
    this.#child?.stdin.write(`${JSON.stringify(message)}\n`);
  }

  #notify(method, params) {
    this.#write({ jsonrpc: '2.0', method, params });
  }

  #request(method, params) {
    const id = this.#nextId++;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.#pending.delete(id);
        reject(new Error(`MCP ${this.name}.${method} 超时（${this.timeoutMs}ms）`));
      }, this.timeoutMs);
      this.#pending.set(id, { resolve, reject, timer });
      this.#write({ jsonrpc: '2.0', id, method, params });
    });
  }
}
