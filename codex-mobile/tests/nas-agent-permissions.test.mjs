import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, realpathSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'
import {
  claudeNasPermissionArgs,
  codexNasPermissionArgs,
  isWithinNasProjectRoots,
  normalizeNasProjectRoots,
  resolveWithinNasProjectRoots,
} from '../src/nas-agent-permissions.mjs'
import { listReadableDirectories } from '../src/nas-directory-browser.mjs'

const roots = ['/var/services/homes/appuser/project', '/volume1/homes/appuser/project']

test('NAS project paths accept nested folders and reject home escape paths', () => {
  assert.deepEqual(normalizeNasProjectRoots(roots), roots)
  assert.equal(isWithinNasProjectRoots('/volume1/homes/appuser/project/app/src', roots), true)
  assert.equal(isWithinNasProjectRoots('/volume1/homes/appuser/project/../.claude', roots), false)
  assert.equal(isWithinNasProjectRoots('/volume1/homes/appuser/.codex', roots), false)
})

test('NAS workspace can start anywhere under the filesystem root', () => {
  const nasRoots = ['/']
  assert.equal(isWithinNasProjectRoots('/volume1/docker/app', nasRoots), true)
  assert.equal(isWithinNasProjectRoots('/var/services/homes/appuser/.claude', nasRoots), true)
  assert.equal(isWithinNasProjectRoots('/tmp', nasRoots), true)
  assert.equal(isWithinNasProjectRoots('/etc', nasRoots), true)
  assert.equal(isWithinNasProjectRoots('/volume10/shared', nasRoots), true)
  assert.equal(isWithinNasProjectRoots('relative/path', nasRoots), false)
})

test('NAS project paths reject symlinks that resolve outside the project root', () => {
  const base = mkdtempSync(path.join(os.tmpdir(), 'nas-project-scope-'))
  const project = path.join(base, 'project')
  const outside = path.join(base, 'outside')
  try {
    mkdirSync(project)
    mkdirSync(outside)
    symlinkSync(outside, path.join(project, 'external'))
    const localRoots = [project]
    assert.equal(resolveWithinNasProjectRoots(path.join(project, 'external'), localRoots), undefined)
    assert.equal(resolveWithinNasProjectRoots(project, localRoots), realpathSync(project))
  } finally {
    rmSync(base, { recursive: true, force: true })
  }
})

test('NAS directory browser returns only readable directories in stable order', () => {
  const base = mkdtempSync(path.join(os.tmpdir(), 'nas-directory-browser-'))
  try {
    mkdirSync(path.join(base, 'zeta'))
    mkdirSync(path.join(base, 'alpha'))
    writeFileSync(path.join(base, 'file.txt'), 'file')
    const listing = listReadableDirectories(base, {
      access: (directory) => {
        if (directory.endsWith('/zeta')) throw new Error('permission denied')
      },
    })
    assert.equal(listing.path, realpathSync(base))
    assert.equal(listing.parentPath, path.dirname(realpathSync(base)))
    assert.deepEqual(listing.entries.map((entry) => entry.name), ['alpha'])
  } finally {
    rmSync(base, { recursive: true, force: true })
  }
})

test('NAS directory browser reports write access separately from browse access', () => {
  const base = mkdtempSync(path.join(os.tmpdir(), 'nas-directory-permissions-'))
  try {
    mkdirSync(path.join(base, 'writable'))
    mkdirSync(path.join(base, 'read-only'))
    const listing = listReadableDirectories(base, {
      canWrite: (directory) => {
        if (directory.endsWith('/read-only')) throw new Error('read only')
      },
    })
    assert.equal(listing.writable, true)
    assert.deepEqual(listing.entries.map(({ name, writable }) => [name, writable]), [
      ['read-only', false],
      ['writable', true],
    ])
  } finally {
    rmSync(base, { recursive: true, force: true })
  }
})

test('Codex and Claude bridge arguments enable non-interactive project work', () => {
  const codexArgs = codexNasPermissionArgs('/volume1/homes/appuser/project/app')
  assert.ok(codexArgs.includes('danger-full-access'))
  assert.ok(codexArgs.includes('approval_policy="never"'))
  assert.ok(!codexArgs.includes('workspace-write'))
  const resumedCodexArgs = codexNasPermissionArgs('/volume1/homes/appuser/project/app', true)
  assert.ok(resumedCodexArgs.includes('sandbox_mode="danger-full-access"'))
  assert.ok(!resumedCodexArgs.includes('--sandbox'))
  assert.ok(!resumedCodexArgs.includes('-C'))

  const claudeArgs = claudeNasPermissionArgs()
  assert.deepEqual(claudeArgs, ['--permission-mode', 'bypassPermissions', '--permission-prompts', 'none'])
})
