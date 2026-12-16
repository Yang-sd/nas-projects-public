export const isGatewayWriteAcknowledged = (payload) => payload === undefined
  || (typeof payload === 'object' && payload !== null && !Array.isArray(payload) && payload.ok === true)

export const gatewayWriteErrorMessage = (payload) => {
  if (typeof payload !== 'object' || payload === null || Array.isArray(payload)) return undefined
  return typeof payload.error === 'string' && payload.error.trim() ? payload.error : undefined
}
