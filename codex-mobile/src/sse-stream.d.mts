export function readSseEvents(
  reader: ReadableStreamDefaultReader<Uint8Array>,
  consumeEvent: (event: string) => void,
  getTerminalError?: () => Error | undefined,
): Promise<void>
