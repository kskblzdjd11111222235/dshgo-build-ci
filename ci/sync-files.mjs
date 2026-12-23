// 从 ci/sync-urls.json 读「仓库路径 -> CDN 地址」，逐个下载写回仓库。
// 目的：长脚本/长 workflow 不在推送参数里手抄，避免内容被截断。
import { readFileSync, writeFileSync } from 'node:fs';
const map = JSON.parse(readFileSync('ci/sync-urls.json', 'utf8'));
for (const [path, url] of Object.entries(map)) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url} -> ${res.status}`);
  writeFileSync(path, await res.text());
  console.log('synced', path);
}
