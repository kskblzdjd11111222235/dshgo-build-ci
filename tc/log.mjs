// 工具台的运行日志。
//
// 目的：插件/工具在手机里跑的时候出了什么事，能直接看到，不用连电脑。
// 位置：$DSH_HOME/tool-console/logs/tool-console.log（DSH_HOME 默认 /root/.dsh）
//
// 写日志永远不能让主流程失败，所以这里所有磁盘操作都吞掉异常。
import { appendFileSync, existsSync, mkdirSync, readFileSync, renameSync, statSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const HOME = process.env.DSH_HOME || '/root/.dsh';

export const LOG_DIR = join(HOME, 'tool-console', 'logs');
export const LOG_FILE = join(LOG_DIR, 'tool-console.log');

const MAX_BYTES = 2 * 1024 * 1024; // 超过 2MB 轮转成 .1，避免把手机塞满
const KEEP_LINES = 400;

function rotateIfNeeded() {
  try {
    if (existsSync(LOG_FILE) && statSync(LOG_FILE).size > MAX_BYTES) {
      renameSync(LOG_FILE, `${LOG_FILE}.1`);
    }
  } catch {
    // 轮转失败不影响继续写
  }
}

/** 记一行。kind 用短标签区分来源：console / mcp / call / error。 */
export function record(kind, text) {
  const stamp = new Date().toISOString().replace('T', ' ').slice(0, 19);
  const line = `${stamp} [${kind}] ${text}`;
  try {
    mkdirSync(LOG_DIR, { recursive: true });
    rotateIfNeeded();
    appendFileSync(LOG_FILE, `${line}\n`);
  } catch {
    // 磁盘满 / 没权限也不该让调用失败
  }
  try {
    process.stderr.write(`${line}\n`);
  } catch {
    // 忽略
  }
}

/** 读最后 n 行。 */
export function tail(n = KEEP_LINES) {
  const want = Number.isFinite(n) && n > 0 ? Math.floor(n) : KEEP_LINES;
  try {
    const text = readFileSync(LOG_FILE, 'utf8');
    const lines = text.split('\n').filter(line => line.trim() !== '');
    if (lines.length === 0) return '(日志文件存在，但还没有内容)';
    const shown = lines.slice(-want);
    const head = lines.length > shown.length ? `（共 ${lines.length} 行，显示最后 ${shown.length} 行）\n` : '';
    return head + shown.join('\n');
  } catch {
    return '(还没有日志文件：这个会话里还没发生过任何工具调用)';
  }
}

export function clear() {
  try {
    mkdirSync(LOG_DIR, { recursive: true });
    writeFileSync(LOG_FILE, '');
    return true;
  } catch {
    return false;
  }
}
