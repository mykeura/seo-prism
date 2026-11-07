// SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
// SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

/// <reference types="node" />
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { en } from './en'
import { es } from './es'

function backendIssueTypes(): string[] {
  const modules = join(__dirname, '..', '..', '..', 'backend', 'modules')
  if (!existsSync(modules)) return []
  const found = new Set<string>()
  for (const file of readdirSync(modules)) {
    if (!file.endsWith('.py') || /translations|report_generator/.test(file)) continue
    const source = readFileSync(join(modules, file), 'utf8')
    for (const m of source.matchAll(/'issue_type':\s*'([a-z0-9_]+)'/g)) found.add(m[1])
    for (const m of source.matchAll(/issue_type='([a-z0-9_]+)'/g)) found.add(m[1])
  }
  return [...found]
}

describe('every backend issue type has a label in both languages', () => {
  const types = [...new Set(['canonical_unreachable', 'spa_detected', ...backendIssueTypes()])].sort()

  it.each(types)('%s is translated in en and es', (type) => {
    expect(en.issueTypes[type], `missing en.issueTypes.${type}`).toBeDefined()
    expect(es.issueTypes[type], `missing es.issueTypes.${type}`).toBeDefined()
  })
})
