import { readdir, mkdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';

const ignoredDirectories = new Set([
  '.github',
  '.cdn',
  'cloudflare',
  'repair-reports',
  'scripts',
  'third-party-licenses',
  'PolyTrack  0.6.3 Ranked'
]);
const extensionPriority = ['png', 'jpg', 'jpeg', 'webp', 'avif', 'gif', 'bmp', 'svg'];
const coverPattern = /^cover\.(png|jpe?g|avif|webp|gif|bmp|svg)$/i;
const covers = {};

const rootEntries = await readdir('.', { withFileTypes: true });
for (const entry of rootEntries) {
  if (!entry.isDirectory() || entry.name.startsWith('.') || ignoredDirectories.has(entry.name)) {
    continue;
  }

  let files;
  try {
    files = await readdir(join('.', entry.name), { withFileTypes: true });
  } catch (error) {
    console.warn(`Could not inspect "${entry.name}": ${error.message}`);
    continue;
  }

  const candidates = files
    .filter(file => file.isFile() && coverPattern.test(file.name))
    .sort((a, b) => {
      const extA = a.name.split('.').pop().toLowerCase();
      const extB = b.name.split('.').pop().toLowerCase();
      return extensionPriority.indexOf(extA) - extensionPriority.indexOf(extB) ||
        a.name.localeCompare(b.name);
    });

  if (candidates.length) covers[entry.name] = candidates[0].name;
}

await mkdir('.cdn', { recursive: true });
const manifest = {
  version: 1,
  generatedAt: new Date().toISOString(),
  complete: true,
  covers
};
await writeFile('.cdn/cover-manifest.json', JSON.stringify(manifest, null, 2) + '\n');
console.log(`Wrote exact cover paths for ${Object.keys(covers).length} game folders.`);
