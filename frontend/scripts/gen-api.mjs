// Regenerates src/api/schema.d.ts from the backend's OpenAPI document.
//
// The document is built by importing the FastAPI app, so neither the API nor
// the database has to be running. Needs `uv` and the backend dependencies.
import { execFileSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const backend = resolve(frontend, '..', 'backend')
const output = join(frontend, 'src', 'api', 'schema.d.ts')

const document = execFileSync(
  'uv',
  ['run', 'python', '-c', 'import json; from app.main import app; print(json.dumps(app.openapi()))'],
  { cwd: backend, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 },
)

const workdir = mkdtempSync(join(tmpdir(), 'fairtoy-openapi-'))
try {
  const input = join(workdir, 'openapi.json')
  writeFileSync(input, document)
  execFileSync(
    join(frontend, 'node_modules', '.bin', 'openapi-typescript'),
    [input, '--output', output],
    { cwd: frontend, stdio: 'inherit' },
  )
} finally {
  rmSync(workdir, { recursive: true, force: true })
}
