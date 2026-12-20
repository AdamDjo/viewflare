// Run the project's Python (from .venv) from an npm script, on Windows, macOS and Linux.
//   node scripts/python.mjs setup   create .venv and install the backend
//   node scripts/python.mjs api     start the API, restarting when backend code changes
import { spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const windows = process.platform === 'win32'
const python = `${root}.venv/${windows ? 'Scripts/python.exe' : 'bin/python'}`

function run(command, args) {
  const { status, error } = spawnSync(command, args, { cwd: root, stdio: 'inherit' })
  if (error) console.error(error.message)
  if (status !== 0) process.exit(status ?? 1)
}

if (process.argv[2] === 'setup') {
  if (!existsSync(python)) run(windows ? 'python' : 'python3', ['-m', 'venv', '.venv'])
  run(python, ['-m', 'pip', 'install', '-e', '.[dev]'])
} else {
  if (!existsSync(python)) {
    console.error('Python is not set up yet. Run: npm run setup')
    process.exit(1)
  }
  run(python, ['-m', 'viewflare', '--reload'])
}
