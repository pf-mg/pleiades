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
    setOpenRouterKey: (key) => inv('setOpenRouterKey', key),
    setProviderKey: (providerId, key) => inv('setProviderKey', providerId, key),
    listProjects: () => inv('listProjects'),
    createProject: (input) => inv('createProject', input),
    updateProject: (id, patch) => inv('updateProject', id, patch),
    deleteProject: (id) => inv('deleteProject', id),
    getGitState: (id) => inv('getGitState', id),
    listWorkspaceFiles: (id) => inv('listWorkspaceFiles', id),
    listSessions: () => inv('listSessions'),
    getSession: (id) => inv('getSession', id),
    createSession: (input) => inv('createSession', input),
    updateSession: (id, patch) => inv('updateSession', id, patch),
    deleteSession: (id) => inv('deleteSession', id),
    getMessages: (id) => inv('getMessages', id),
    deleteMessagesFrom: (sessionId, messageId) => inv('deleteMessagesFrom', sessionId, messageId),
    sendMessage: (input) => inv('sendMessage', input),
    summarizeAndContinue: (id) => inv('summarizeAndContinue', id),
    listPersonas: () => inv('listPersonas'),
    savePersona: (input) => inv('savePersona', input),
    deletePersona: (id) => inv('deletePersona', id),
    listPromptTemplates: () => inv('listPromptTemplates'),
    savePromptTemplate: (input) => inv('savePromptTemplate', input),
    deletePromptTemplate: (id) => inv('deletePromptTemplate', id),
    markTemplateUsed: (id) => inv('markTemplateUsed', id),
    importPromptTemplates: (json) => inv('importPromptTemplates', json),
    listSkillPackages: () => inv('listSkillPackages'),
    installSkillPackage: (source) => inv('installSkillPackage', source),
    setSkillPackageEnabled: (id, enabled) => inv('setSkillPackageEnabled', id, enabled),
    removeSkillPackage: (id) => inv('removeSkillPackage', id),
    listImportableSkills: () => inv('listImportableSkills'),
    importSkill: (name) => inv('importSkill', name),
    listToolPackages: () => inv('listToolPackages'),
    installToolPackage: (source) => inv('installToolPackage', source),
    setToolPackageEnabled: (id, enabled) => inv('setToolPackageEnabled', id, enabled),
    removeToolPackage: (id) => inv('removeToolPackage', id),
    checkToolRequirements: (id) => inv('checkToolRequirements', id),
    listDataSources: (projectId) => inv('listDataSources', projectId),
    registerDataSource: (projectId, relativePath) => inv('registerDataSource', projectId, relativePath),
    removeDataSource: (sourceId) => inv('removeDataSource', sourceId),
    refreshDataSource: (sourceId) => inv('refreshDataSource', sourceId),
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
