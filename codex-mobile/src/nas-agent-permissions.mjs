import { realpathSync } from 'node:fs'
import path from 'node:path'

export const normalizeNasProjectRoots = (roots) => roots
  .map((root) => path.posix.normalize(String(root).trim()))
  .filter((root) => root.startsWith('/'))

export const isWithinNasProjectRoots = (value, roots) => {
  if (typeof value !== 'string' || !value.trim() || value.includes('\0')) return false
  const normalized = path.posix.normalize(value.trim())
  if (!normalized.startsWith('/')) return false
  return normalizeNasProjectRoots(roots).some((root) => root === '/'
    ? normalized.startsWith('/')
    : normalized === root || normalized.startsWith(`${root}/`))
}

export const resolveWithinNasProjectRoots = (value, roots, resolvePath = realpathSync) => {
  if (!isWithinNasProjectRoots(value, roots)) return undefined
  try {
    const resolved = resolvePath(path.posix.normalize(value.trim()))
    const realRoots = normalizeNasProjectRoots(roots).flatMap((root) => {
      try { return [resolvePath(root)] } catch { return [] }
    })
    return realRoots.some((root) => root === path.parse(root).root
      ? resolved.startsWith(root)
      : resolved === root || resolved.startsWith(`${root}${path.sep}`))
      ? resolved
      : undefined
  } catch {
    return undefined
  }
}

export const codexNasPermissionArgs = (cwd, resumed = false) => [
  ...(resumed ? ['-c', 'sandbox_mode="danger-full-access"'] : ['--sandbox', 'danger-full-access', '-C', cwd]),
  '-c', 'approval_policy="never"',
]

export const claudeNasPermissionArgs = () => [
  '--permission-mode', 'bypassPermissions',
  '--permission-prompts', 'none',
]
