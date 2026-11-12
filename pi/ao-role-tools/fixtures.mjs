import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

/** A references.json with `count` complete references and their screenshots in `folder`; `patch` spoils each one. */
export function research(folder, count = 3, patch = {}) {
  mkdirSync(join(folder, 'shots'), { recursive: true });
  const references = Array.from({ length: count }, (_, i) => {
    writeFileSync(join(folder, 'shots', `${i}.png`), 'png');
    return { url: `https://example${i}.com/`, screenshot: `shots/${i}.png`, takeaway: 'One clear promise above the fold', avoid: 'Stock photos of headsets', ...patch };
  });
  writeFileSync(join(folder, 'references.json'), JSON.stringify({ topic: 'landing', references }));
  return join(folder, 'references.json');
}

