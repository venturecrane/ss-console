/**
 * The workspace image's /opt/ops/bin, as its Dockerfile makes it: the scripts of operator/ops-machine/bin, and beside
 * them a link for each old name on operator/ops-machine/old-names, made by the Dockerfile's own loop. The links are in
 * no checkout, so a test of what an old name does asks for this folder.
 */
import { execFileSync } from 'node:child_process'
import { cpSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const OPS = join(fileURLToPath(new URL('../..', import.meta.url)), 'operator', 'ops-machine')

/** `[old, new]` for each script that kept its old name. */
export const oldNames = (): [string, string][] =>
  readFileSync(join(OPS, 'old-names'), 'utf8')
    .trim()
    .split('\n')
    .map((line) => line.split(' ') as [string, string])

/** Makes `<root>/bin` and returns it. */
export function imageBin(root: string): string {
  const loop = /while read -r old new; do .*? done < \S+/.exec(
    readFileSync(join(OPS, 'Dockerfile'), 'utf8')
  )
  if (!loop) throw new Error('the Dockerfile makes no old-name links')
  cpSync(join(OPS, 'bin'), join(root, 'bin'), { recursive: true })
  cpSync(join(OPS, 'old-names'), join(root, 'old-names'))
  execFileSync('bash', ['-euc', loop[0].replaceAll('/opt/ops', root)])
  return join(root, 'bin')
}
