import type { SessionBucket, SessionProvider, Thread } from './types'

export function bucketForThread(thread: Thread): SessionBucket
export function findThreadForBucket(
  threads: Thread[],
  scope: { deviceId: string; provider: SessionProvider; bucket: SessionBucket },
): Thread | undefined
