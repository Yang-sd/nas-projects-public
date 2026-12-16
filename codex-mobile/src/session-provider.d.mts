import type { SessionProvider } from './types'

export function providerForThread(threadId: string, provider?: SessionProvider): SessionProvider
export function providerForSnapshotThread(
  threadId: string,
  threadProvider: SessionProvider | undefined,
  snapshotSource: string | undefined,
  requestedProvider: SessionProvider | undefined,
): SessionProvider
