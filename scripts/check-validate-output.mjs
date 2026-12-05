// Gate on the plugin validator's output: it exits 0 on warnings, so CI reads its output. A check line
// starts with a status glyph: ✓ pass, ✗ fail, ⚠ warn (◆/◇ are informational notes such as the isolation mode).
// Anything but ✓/◆/◇, or a missing "Validation passed.", fails the build.
//
// One warning is accepted on purpose: "private core imports". This plugin needs core's token-auth seam
// (`register_token_route`) and `kanban_db`; neither has a public ctx.* surface, and the bundled drain plugin does the
// same. tests/py/test_smoke.py is the guard that re-checks those shapes after a Hermes update. Any OTHER warning fails.
import { readFileSync } from 'node:fs'

const ACCEPTED = /^\s*⚠\s*private core imports/
const text = readFileSync(process.argv[2] ?? 0, 'utf8')
const lines = text.split(/\r?\n/)
const bad = lines.filter(line => /^\s*(✗|⚠|×|!|✘)/.test(line) && !ACCEPTED.test(line))
const passed = lines.some(line => line.trim() === 'Validation passed.')
if (bad.length || !passed) {
  for (const line of bad) console.error(`validate: ${line.trim()}`)
  if (!passed) console.error('validate: "Validation passed." not found')
  process.exit(1)
}
console.log('validate: zero failures, zero unaccepted warnings')
