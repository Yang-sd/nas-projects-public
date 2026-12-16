export function textFromCodexEvent(event: unknown): string
export function deltaFromCodexEvent(event: unknown): string
export function codexItemKey(event: unknown): string
export function codexTextDelta(event: unknown, snapshots: Map<string, string>): string
export function codexProgressLabel(event: unknown): string
export function codexThreadIdFromEvent(event: unknown, isUuid: (value: unknown) => boolean): string
export function isCodexTaskComplete(event: unknown): boolean
export function codexErrorMessage(event: unknown): string
export function sanitizeRunDiagnostic(value: unknown): string
export function formatRunDiagnostic(value: unknown, limit?: number): string
