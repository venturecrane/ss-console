/**
 * The seat-config caller table (operator/contracts/seat-config-callers.json) and
 * the sprawl census find readers by two separate instruments: the table follows
 * customer.yaml's path through every module and shell script
 * (operator/bin/lib/seat_callers/provenance.py), the census reads one Python
 * file at a time (scripts/sprawl/customer-yaml-reads.ts). This holds each to the
 * other: every file the census counts has a row, so a reader the table's rule
 * loses is named here.
 *
 * The table holds more, by its rule and not by a list: a reader handed the path by
 * another module, a program inside a shell script, and a file whose sites all call
 * the shared reader (seat_config / broker_socket, stamped by gen-skill-shared),
 * which is no longer a hand parser. A Python socket client the census does not
 * count must be that last kind. The readers' own sources are counted by the census
 * and are not sites. The behaviour golden itself is operator/bin/tests/
 * test_seat_config_callers.py.
 */
import { readFileSync } from 'node:fs'
import { expect, it } from 'vitest'
import { parse as parseYaml } from 'yaml'
import { conceptCensus } from '../scripts/sprawl/concepts'
import { readSources, trackedFiles } from '../scripts/sprawl/sources'

/** A row's key is its site's name, `<file>::<function>`; `calls` are the texts of its reads. */
type Rows = Record<string, { calls: string[] }>
type Table = { concepts: Record<string, { census: string; rows: Rows }> }

const table = JSON.parse(
  readFileSync('operator/contracts/seat-config-callers.json', 'utf8')
) as Table

/** The shared readers: their module names, and each one's source file. */
const READERS = ['seat_config', 'broker_socket']
const manifest = parseYaml(
  readFileSync('operator/contracts/skill-shared-modules.yaml', 'utf8')
) as {
  modules: Record<string, { source?: string }>
}
const readerSources = new Set(READERS.map((m) => manifest.modules[m]?.source).filter(Boolean))

const fileOf = (name: string): string => name.split('::')[0]

/** A call in the table that goes through a shared reader. */
const throughReader = (call: string): boolean => READERS.some((m) => call.startsWith(`${m}.`))

it('names both shared readers and their sources', () => {
  expect(readerSources.size).toBe(READERS.length)
})

// The census reads the whole tree; on a loaded machine that alone passes the 5 s default.
it('has a row for every file the census counts, and no other client that opens its own socket', () => {
  const census = Object.fromEntries(
    conceptCensus(readSources(trackedFiles())).map((r) => [r.id, r.instances])
  )
  for (const concept of ['customer-yaml', 'broker-socket']) {
    const body = table.concepts[concept]
    expect(body.census in census, `${body.census} is a census concept`).toBe(true)
    const inTable = new Set(Object.keys(body.rows).map(fileOf))
    expect(
      census[body.census].filter((f) => !inTable.has(f) && !readerSources.has(f)),
      `${concept}: counted by the census, absent from the table`
    ).toEqual([])
  }
  // A client that classifies its own connect failure still calls connect() on the reader's socket.
  const clients = table.concepts['broker-socket']
  const counted = new Set<string>(census[clients.census])
  const byHand = Object.entries(clients.rows).filter(
    ([name, row]) =>
      fileOf(name).endsWith('.py') && !counted.has(fileOf(name)) && !row.calls.some(throughReader)
  )
  expect(byHand.map(([name]) => name)).toEqual([])
}, 60_000)
