// Fails if the committed web/dist is not what a fresh build produces (ADR 0031, decision 3).
// Fix by running `npm run build` and committing web/dist.
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readdirSync, readFileSync, rmSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, relative, resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const committed = join(root, 'dist');

function files(dir) {
  if (!existsSync(dir)) return new Map();
  const out = new Map();
  const walk = (d) => {
    for (const entry of readdirSync(d, { withFileTypes: true })) {
      const full = join(d, entry.name);
      if (entry.isDirectory()) walk(full);
      else out.set(relative(dir, full).split('\\').join('/'), readFileSync(full));
    }
  };
  walk(dir);
  return out;
}

const scratch = mkdtempSync(join(tmpdir(), 'cvtailor-dist-'));
try {
  execFileSync(process.execPath, [join(root, 'node_modules', 'vite', 'bin', 'vite.js'), 'build', '--outDir', scratch, '--emptyOutDir', '--logLevel', 'error'], { cwd: root, stdio: 'inherit' });
  const fresh = files(scratch);
  const have = files(committed);
  const problems = [];
  for (const [name, bytes] of fresh) {
    if (!have.has(name)) problems.push(`missing from web/dist: ${name}`);
    else if (!have.get(name).equals(bytes)) problems.push(`out of date: ${name}`);
  }
  for (const name of have.keys()) if (!fresh.has(name)) problems.push(`stale file in web/dist: ${name}`);
  if (problems.length) {
    console.error('web/dist is not current:\n  ' + problems.join('\n  ') + '\nRun `npm run build` in web/ and commit web/dist.');
    process.exitCode = 1;
  } else {
    console.log(`web/dist is current (${fresh.size} files).`);
  }
} finally {
  rmSync(scratch, { recursive: true, force: true });
}
