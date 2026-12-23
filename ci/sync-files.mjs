import { writeFileSync } from 'node:fs';
const FILES = [
  ['.github/workflows/build-apk.yml', 'https://aka.doubaocdn.com/s/fCSFqOnc3b'],
  ['ci/inject-rootfs.py', 'https://aka.doubaocdn.com/s/TflVDWzqDA'],
];
for (const [path, url] of FILES) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url} -> ${res.status}`);
  writeFileSync(path, await res.text());
  console.log('synced', path);
}
