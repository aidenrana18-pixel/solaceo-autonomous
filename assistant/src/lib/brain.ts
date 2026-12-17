import * as bridge from './bridge'
import type { AskHandlers, Msg } from './anthropic'
import type { ApprovalPackage, Blade, BrainTelemetry, Panel } from '../store'

export type { AskHandlers, Msg }
export type {
  ConnectionState,
  InspectMemoryParams,
  InspectMemoryResult,
  MemoryScope,
} from './bridge'

/** Solaceo conversations always use the local, loopback-only Claude bridge. */
export const usingBridge = true

export async function ask(
  prompt: string,
  _history: Msg[],
  handlers: AskHandlers,
): Promise<{ text: string; tools: string[] }> {
  return bridge.ask(prompt, handlers)
}

export async function warm(): Promise<void> {
  await bridge.warmBridge()
}

export function watchServers(fn: (servers: string[]) => void): void {
  bridge.watchServers(fn)
}

export function watchPanels(fn: (panel: Panel) => void): void {
  bridge.watchPanels(fn)
}

export function watchBlades(fn: (blade: Blade) => void): void {
  bridge.watchBlades(fn)
}

export function watchUi(fn: (op: string, args: any) => void): void {
  bridge.watchUi(fn)
}

export function watchApprovals(fn: (packages: ApprovalPackage[]) => void): void {
  bridge.watchApprovals(fn)
}

export function watchTelemetry(fn: (telemetry: BrainTelemetry) => void): void {
  bridge.watchTelemetry(fn)
}

export function fetchTelemetry(): Promise<BrainTelemetry | null> {
  return bridge.fetchTelemetry()
}

export function fetchApprovals(): Promise<ApprovalPackage[]> {
  return bridge.fetchApprovals()
}

export function approvePackage(packageId: string, approveSha256: string) {
  return bridge.approvePackage(packageId, approveSha256)
}

export function rejectPackage(packageId: string, reason?: string) {
  return bridge.rejectPackage(packageId, reason)
}

export function cancelTask(taskId: string) {
  return bridge.cancelTask(taskId)
}

export function pauseTask(taskId: string) {
  return bridge.pauseTask(taskId)
}

export function resumeTask(taskId: string) {
  return bridge.resumeTask(taskId)
}

export function inspectMemory(params?: bridge.InspectMemoryParams) {
  return bridge.inspectMemory(params)
}

export function correctMemory(params: {
  memoryId: string
  scope?: bridge.MemoryScope
  claim: string
  provenance: string
}) {
  return bridge.correctMemory(params)
}

export function forgetMemory(params: {
  memoryId: string
  scope?: bridge.MemoryScope
}) {
  return bridge.forgetMemory(params)
}

export function watchCapture(
  fn: (req: bridge.CaptureRequest) => Promise<bridge.CaptureResult>,
): void {
  bridge.watchCapture(fn)
}

export function cancel(): void {
  bridge.cancel()
}

export function interrupt(): void {
  cancel()
}

export function isConnected(): boolean {
  return bridge.isConnected()
}

export function watchConnection(fn: (state: bridge.ConnectionState) => void): void {
  bridge.watchConnection(fn)
}

export function connectedLabels(): string[] {
  return bridge.bridgeServers()
}
