import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { runInNewContext } from 'node:vm'
import test from 'node:test'

const configSource = readFileSync(path.resolve('vite.config.ts'), 'utf8')
const helperStart = configSource.indexOf('const buildNasCodexCapabilities =')
const helperEnd = configSource.indexOf('\n\nconst capabilitiesFor', helperStart)
assert.ok(helperStart >= 0 && helperEnd > helperStart, 'NAS model contract helpers must remain a self-contained block')

const helpers = runInNewContext(
  `${configSource.slice(helperStart, helperEnd)}\n({ buildNasCodexCapabilities, isAllowedNasCodexPreference })`,
  {
    DESKTOP_MODEL_LABELS: {
      'gpt-5.6-sol': '5.6 Sol',
      'gpt-5.6-terra': '5.6 Terra',
      'gpt-5.2': '5.2',
    },
  },
)

const buildCapabilities = (explicitModelIds = []) => helpers.buildNasCodexCapabilities({
  configuredModel: 'gpt-5.6-sol',
  ollamaModel: 'qwen3:4b',
  defaultReasoning: 'ultra',
  aliases: { 'ai-hub': 'gpt-5.6-sol' },
  catalog: {
    'gpt-5.6-sol': { label: '5.6 Sol' },
    'gpt-5.6-terra': { label: '5.6 Terra' },
    'gpt-5.2': { label: '5.2' },
  },
  explicitModelIds,
})

test('CC Switch pricing catalog adds labels but does not authorize NAS models', () => {
  const capabilities = buildCapabilities()

  assert.deepEqual(JSON.parse(JSON.stringify(capabilities.models)), ['gpt-5.6-sol', 'qwen3:4b'])
  assert.equal(capabilities.modelDetails['gpt-5.6-sol'].label, '5.6 Sol')
  assert.equal(capabilities.models.includes('gpt-5.6-terra'), false)
  assert.equal(capabilities.models.includes('gpt-5.2'), false)
})

test('explicit NAS allowlist adds models and reasoning must match that model', () => {
  const capabilities = buildCapabilities(['gpt-5.2'])

  assert.equal(capabilities.models.includes('gpt-5.2'), true)
  assert.equal(helpers.isAllowedNasCodexPreference(capabilities, 'gpt-5.6-sol', 'ultra'), true)
  assert.equal(helpers.isAllowedNasCodexPreference(capabilities, 'qwen3:4b', 'high'), true)
  assert.equal(helpers.isAllowedNasCodexPreference(capabilities, 'qwen3:4b', 'ultra'), false)
  assert.equal(helpers.isAllowedNasCodexPreference(capabilities, 'gpt-5.6-terra', 'high'), false)
  assert.equal(helpers.isAllowedNasCodexPreference(capabilities, '', 'medium'), false)
})

test('invalid configured and allowlist model IDs are excluded', () => {
  const capabilities = helpers.buildNasCodexCapabilities({
    configuredModel: 'gpt;bad',
    ollamaModel: 'qwen3:4b',
    defaultReasoning: 'medium',
    aliases: { invalid: '../model;bad' },
    catalog: {},
    explicitModelIds: ['valid-model', 'also;invalid'],
  })

  assert.deepEqual(JSON.parse(JSON.stringify(capabilities.models)), ['valid-model', 'qwen3:4b'])
  assert.equal(helpers.isAllowedNasCodexPreference(capabilities, 'valid-model', 'medium'), true)
  assert.equal(helpers.isAllowedNasCodexPreference(capabilities, 'missing-model', 'medium'), false)
})
