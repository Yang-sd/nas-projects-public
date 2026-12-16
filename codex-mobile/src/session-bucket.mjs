export const bucketForThread = (thread) => thread.bucket === 'trash'
  ? 'trash'
  : thread.archived || thread.bucket === 'archived' ? 'archived' : 'active'

export const findThreadForBucket = (threads, { deviceId, provider, bucket }) => threads
  .filter((thread) => thread.deviceId === deviceId && (thread.provider ?? 'codex') === provider)
  .filter((thread) => bucketForThread(thread) === bucket)
  .sort((left, right) => right.updatedAt.localeCompare(left.updatedAt))[0]
