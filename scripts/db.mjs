// Start the development database (compose.dev.yaml) and wait until it accepts connections.
//   node scripts/db.mjs
// Does nothing when VIEWFLARE_DATABASE_URL names another database, here or in .env.
import { spawnSync } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const env = `${root}.env`
const set = /^[ \t]*(export[ \t]+)?VIEWFLARE_DATABASE_URL[ \t]*=[ \t]*['"]?[^\s'"#]/m

if (process.env.VIEWFLARE_DATABASE_URL?.trim() || (existsSync(env) && set.test(readFileSync(env, 'utf8')))) {
  process.exit(0)
}

function docker(args, stdio) {
  return spawnSync('docker', args, { cwd: root, stdio }).status === 0
}

if (!docker(['info'], 'ignore')) {
  console.error('The development database needs Docker: start Docker, then run this again.')
  process.exit(1)
}
if (!docker(['compose', '-f', 'compose.dev.yaml', 'up', '-d', '--wait'], 'inherit')) process.exit(1)
