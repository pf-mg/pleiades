/**
 * Resolves the PleiadesClient the UI talks to.
 *
 * - In Electron, `window.pleiades` (the preload bridge) is present → use IPC.
 * - In browser preview (`npm run preview:web`), it is absent → run the mock backend
 *   in-process. Either way the UI sees the same typed PleiadesClient.
 */
import type { HarnessEvent, PleiadesClient } from '@pleiades/contracts';
import { createBackend } from '@shared/backend';
import type { PleiadesBridge } from '../preload/index';

declare global {
  interface Window {
    pleiades?: PleiadesBridge;
  }
}

function ipcClient(bridge: PleiadesBridge): PleiadesClient {
  const inv = bridge.invoke.bind(bridge);
  return {
    getSystemStatus: () => inv('getSystemStatus'),
    listModels: () => inv('listModels'),
    refreshModels: () => inv('refreshModels'),
    getSettings: () => inv('getSettings'),
    saveSettings: (patch) => inv('saveSettings', patch),
    listProjects: () => inv('listProjects'),
    createProject: (input) => inv('createProject', input),
    getGitState: (id) => inv('getGitState', id),
    listWorkspaceFiles: (id) => inv('listWorkspaceFiles', id),
    listSessions: () => inv('listSessions'),
    getSession: (id) => inv('getSession', id),
    createSession: (input) => inv('createSession', input),
    updateSession: (id, patch) => inv('updateSession', id, patch),
    deleteSession: (id) => inv('deleteSession', id),
    getMessages: (id) => inv('getMessages', id),
    sendMessage: (input) => inv('sendMessage', input),
    listSkillPackages: () => inv('listSkillPackages'),
    installSkillPackage: (source) => inv('installSkillPackage', source),
    setSkillPackageEnabled: (id, enabled) => inv('setSkillPackageEnabled', id, enabled),
    removeSkillPackage: (id) => inv('removeSkillPackage', id),
    listAuditEvents: () => inv('listAuditEvents'),
    resolvePermission: (rid, d, scope) => inv('resolvePermission', rid, d, scope),
    resolveDiff: (pid, decisions) => inv('resolveDiff', pid, decisions),
    onHarnessEvent: (cb: (e: HarnessEvent) => void) => bridge.onEvent(cb),
  };
}

let cached: PleiadesClient | null = null;

export function getClient(): PleiadesClient {
  if (cached) return cached;
  cached = window.pleiades ? ipcClient(window.pleiades) : createBackend();
  return cached;
}

export const isElectron = typeof window !== 'undefined' && !!window.pleiades;
