import { accessSync, constants, realpathSync, readdirSync } from 'node:fs'
import path from 'node:path'

export const listReadableDirectories = (value, filesystem = {}) => {
  const realpath = filesystem.realpath ?? realpathSync
  const readdir = filesystem.readdir ?? readdirSync
  const access = filesystem.access ?? ((directory) => accessSync(directory, constants.R_OK | constants.X_OK))
  const canWrite = filesystem.canWrite ?? ((directory) => accessSync(directory, constants.W_OK | constants.X_OK))
  const currentPath = realpath(value)
  access(currentPath)
  let writable = false
  try { writable = canWrite(currentPath) !== false } catch { /* A readable directory may still be read-only. */ }
  const entries = readdir(currentPath, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .flatMap((entry) => {
      const directoryPath = path.posix.join(currentPath, entry.name)
      try {
        access(directoryPath)
        let entryWritable = false
        try { entryWritable = canWrite(directoryPath) !== false } catch { /* Read-only entries remain browsable. */ }
        return [{ name: entry.name, path: directoryPath, type: 'directory', writable: entryWritable }]
      } catch {
        return []
      }
    })
    .sort((left, right) => left.name.localeCompare(right.name, undefined, { numeric: true, sensitivity: 'base' }))
    .slice(0, 1000)
  const parentPath = path.posix.dirname(currentPath)
  return { path: currentPath, parentPath: parentPath === currentPath ? null : parentPath, writable, entries }
}
