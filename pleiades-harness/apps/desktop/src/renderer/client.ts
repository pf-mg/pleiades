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
  /** Versão do app, injetada no build do renderer pelos dois configs do Vite (F18). */
  const __APP_VERSION__: string;
}

/**
 * `ipcRenderer.invoke` rejeita com `Error: Error invoking remote method '<canal>': <mensagem
 * original>` — o Electron sempre prefixa o erro do handler com esse texto de infraestrutura, que
 * não interessa ao usuário (ex.: mensagens de validação como "SQLite ainda não é suportado...").
 * Extrai só a mensagem original antes de propagar para a UI.
 */
function stripIpcErrorPrefix(message: string): string {
  return message.replace(/^Error invoking remote method '[^']*':\s*(Error:\s*)?/, '');
}

async function invClean<T>(bridge: PleiadesBridge, method: string, ...args: unknown[]): Promise<T> {
  try {
    return await bridge.invoke<T>(method, ...args);
  } catch (err) {
    throw new Error(stripIpcErrorPrefix((err as Error).message));
  }
}

function ipcClient(bridge: PleiadesBridge): PleiadesClient {
  const inv = <T>(method: string, ...args: unknown[]): Promise<T> => invClean<T>(bridge, method, ...args);
  return {
    getSystemStatus: () => inv('getSystemStatus'),
    listModels: () => inv('listModels'),
    refreshModels: () => inv('refreshModels'),
    checkPiUpdate: () => inv('checkPiUpdate'),
    applyPiUpdate: (version) => inv('applyPiUpdate', version),
    revertPiUpdate: () => inv('revertPiUpdate'),
    checkResourceUpdates: () => inv('checkResourceUpdates'),
    getSettings: () => inv('getSettings'),
    saveSettings: (patch) => inv('saveSettings', patch),
    setOpenRouterKey: (key) => inv('setOpenRouterKey', key),
    setProviderKey: (providerId, key) => inv('setProviderKey', providerId, key),
    saveServerConfig: (apiUrl, nodeToken, adminToken) => inv('saveServerConfig', apiUrl, nodeToken, adminToken),
    testServerConnection: (apiUrl) => inv('testServerConnection', apiUrl),
    reconnectServer: () => inv('reconnectServer'),
    /* F19 — Workspaces. O bridge é genérico, então cada método é uma linha. */
    listWorkspaces: (includeArchived) => inv('listWorkspaces', includeArchived),
    getActiveWorkspace: () => inv('getActiveWorkspace'),
    setActiveWorkspace: (id) => inv('setActiveWorkspace', id),
    createWorkspace: (input) => inv('createWorkspace', input),
    updateWorkspace: (id, patch) => inv('updateWorkspace', id, patch),
    setWorkspaceArchived: (id, archived) => inv('setWorkspaceArchived', id, archived),
    inspectWorkspaceDeletion: (id) => inv('inspectWorkspaceDeletion', id),
    deleteWorkspace: (id) => inv('deleteWorkspace', id),
    copySkillPackageToWorkspace: (packageId, target) => inv('copySkillPackageToWorkspace', packageId, target),
    copyToolPackageToWorkspace: (packageId, target) => inv('copyToolPackageToWorkspace', packageId, target),
    listPackagePresence: (packageId, kind) => inv('listPackagePresence', packageId, kind),
    listProviders: () => inv('listProviders'),
    saveProvider: (input, apiKey) => inv('saveProvider', input, apiKey),
    removeProvider: (providerId) => inv('removeProvider', providerId),
    testProvider: (input, apiKey) => inv('testProvider', input, apiKey),
    inspectProviderCertificate: (baseUrl) => inv('inspectProviderCertificate', baseUrl),
    resumeProvider: (providerId, pem, fp) => inv('resumeProvider', providerId, pem, fp),
    getGlobalInstructions: () => inv('getGlobalInstructions'),
    saveGlobalInstructions: (text) => inv('saveGlobalInstructions', text),
    getProjectInstructions: (projectId) => inv('getProjectInstructions', projectId),
    saveProjectInstructions: (projectId, text) => inv('saveProjectInstructions', projectId, text),
    listProjects: () => inv('listProjects'),
    createProject: (input) => inv('createProject', input),
    updateProject: (id, patch) => inv('updateProject', id, patch),
    deleteProject: (id) => inv('deleteProject', id),
    inspectProjectMove: (id, destPath) => inv('inspectProjectMove', id, destPath),
    moveProject: (id, destPath) => inv('moveProject', id, destPath),
    getGitState: (id) => inv('getGitState', id),
    gitInit: (id) => inv('gitInit', id),
    gitCommit: (id, message) => inv('gitCommit', id, message),
    generateMethodAnnex: (id, options) => inv('generateMethodAnnex', id, options),
    listWorkspaceFiles: (id) => inv('listWorkspaceFiles', id),
    searchWorkspaceFiles: (id, query) => inv('searchWorkspaceFiles', id, query),
    readWorkspaceFile: (projectId, relativePath) => inv('readWorkspaceFile', projectId, relativePath),
    listSessions: () => inv('listSessions'),
    getSession: (id) => inv('getSession', id),
    createSession: (input) => inv('createSession', input),
    updateSession: (id, patch) => inv('updateSession', id, patch),
    deleteSession: (id) => inv('deleteSession', id),
    getMessages: (id) => inv('getMessages', id),
    deleteMessagesFrom: (sessionId, messageId) => inv('deleteMessagesFrom', sessionId, messageId),
    sendMessage: (input) => inv('sendMessage', input),
    savePastedImage: (sessionId, bytesBase64, mimeType) => inv('savePastedImage', sessionId, bytesBase64, mimeType),
    discardPastedImage: (imageId, origin) => inv('discardPastedImage', imageId, origin),
    readPastedImage: (sessionId, relativePath) => inv('readPastedImage', sessionId, relativePath),
    importAttachedFiles: (sessionId, absolutePaths) => inv('importAttachedFiles', sessionId, absolutePaths),
    stopGeneration: (sessionId) => inv('stopGeneration', sessionId),
    summarizeAndContinue: (id) => inv('summarizeAndContinue', id),
    listPersonas: () => inv('listPersonas'),
    savePersona: (input) => inv('savePersona', input),
    deletePersona: (id) => inv('deletePersona', id),
    importPersonas: (json) => inv('importPersonas', json),
    listPromptTemplates: () => inv('listPromptTemplates'),
    savePromptTemplate: (input) => inv('savePromptTemplate', input),
    deletePromptTemplate: (id) => inv('deletePromptTemplate', id),
    markTemplateUsed: (id) => inv('markTemplateUsed', id),
    importPromptTemplates: (json) => inv('importPromptTemplates', json),
    exportResourceBundle: (selection, destPath, label) => inv('exportResourceBundle', selection, destPath, label),
    previewResourceBundle: (path) => inv('previewResourceBundle', path),
    importResourceBundle: (path, resolutions) => inv('importResourceBundle', path, resolutions),
    exportProjectBundle: (projectId, options, destPath) => inv('exportProjectBundle', projectId, options, destPath),
    previewProjectBundle: (path) => inv('previewProjectBundle', path),
    estimateProjectBundle: (projectId, options) => inv('estimateProjectBundle', projectId, options),
    importProjectBundle: (path, input) => inv('importProjectBundle', path, input),
    listSkillPackages: () => inv('listSkillPackages'),
    installSkillPackage: (source) => inv('installSkillPackage', source),
    updateSkillPackage: (id, source) => inv('updateSkillPackage', id, source),
    setSkillPackageEnabled: (id, enabled) => inv('setSkillPackageEnabled', id, enabled),
    removeSkillPackage: (id) => inv('removeSkillPackage', id),
    listImportableSkills: () => inv('listImportableSkills'),
    importSkill: (name) => inv('importSkill', name),
    listToolPackages: () => inv('listToolPackages'),
    installToolPackage: (source) => inv('installToolPackage', source),
    setToolPackageEnabled: (id, enabled) => inv('setToolPackageEnabled', id, enabled),
    removeToolPackage: (id) => inv('removeToolPackage', id),
    checkToolRequirements: (id) => inv('checkToolRequirements', id),
    getToolConfig: (id) => inv('getToolConfig', id),
    setToolConfig: (id, values, secrets) => inv('setToolConfig', id, values, secrets),
    listRoutines: () => inv('listRoutines'),
    saveRoutine: (input) => inv('saveRoutine', input),
    deleteRoutine: (id) => inv('deleteRoutine', id),
    previewBatchInput: (projectId, input) => inv('previewBatchInput', projectId, input),
    startBatchRun: (routineId, input, options) => inv('startBatchRun', routineId, input, options),
    listBatchRuns: () => inv('listBatchRuns'),
    getBatchRun: (runId) => inv('getBatchRun', runId),
    listBatchRunItems: (runId) => inv('listBatchRunItems', runId),
    stopBatchRun: (runId) => inv('stopBatchRun', runId),
    resumeBatchRun: (runId) => inv('resumeBatchRun', runId),
    describeDataFile: (projectId, relativePath) => inv('describeDataFile', projectId, relativePath),
    listKnowledgeBundles: (projectId) => inv('listKnowledgeBundles', projectId),
    listWorkspaceKnowledgeBundles: () => inv('listWorkspaceKnowledgeBundles'),
    readKnowledgeFile: (bundleId, relativePath) => inv('readKnowledgeFile', bundleId, relativePath),
    registerKnowledgeBundle: (input) => inv('registerKnowledgeBundle', input),
    removeKnowledgeBundle: (bundleId) => inv('removeKnowledgeBundle', bundleId),
    proposeKnowledgePageUpdate: (input) => inv('proposeKnowledgePageUpdate', input),
    saveKnowledgePageUpdate: (input) => inv('saveKnowledgePageUpdate', input),
    listApplets: (projectId) => inv('listApplets', projectId),
    openApplet: (projectId, appletId, sessionId) => inv('openApplet', projectId, appletId, sessionId ?? null),
    closeApplet: (sessionToken) => inv('closeApplet', sessionToken),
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
