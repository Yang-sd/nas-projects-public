/** Read SSE frames while preserving a terminal application error if the
 * transport resets before the response body closes cleanly. */
export const readSseEvents = async (reader, consumeEvent, getTerminalError = () => undefined) => {
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    while (true) {
      const { value, done } = await reader.read()
      buffer += decoder.decode(value ?? new Uint8Array(), { stream: !done })
      const events = buffer.split(/\r?\n\r?\n/)
      buffer = events.pop() ?? ''
      events.forEach(consumeEvent)
      if (done) break
    }
  } catch (transportError) {
    buffer += decoder.decode()
    if (buffer.trim()) {
      try {
        consumeEvent(buffer)
      } catch {
        // A reset can leave an incomplete final frame; retain the transport
        // error unless a complete application error was already parsed.
      }
    }
    throw getTerminalError() ?? transportError
  }
  if (buffer.trim()) consumeEvent(buffer)
  const terminalError = getTerminalError()
  if (terminalError) throw terminalError
}
