export const providerForThread = (threadId, provider) => {
  if (provider === 'codex' || provider === 'claude') return provider
  return threadId.startsWith('nas-claude-') ? 'claude' : 'codex'
}

export const providerForSnapshotThread = (threadId, threadProvider, snapshotSource, requestedProvider) => {
  if (threadProvider === 'codex' || threadProvider === 'claude') return threadProvider
  if (snapshotSource === 'claude-nas') return 'claude'
  if (threadId.startsWith('nas-claude-')) return 'claude'
  if (requestedProvider === 'codex' || requestedProvider === 'claude') return requestedProvider
  return 'codex'
}
