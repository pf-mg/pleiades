/**
 * Pack v2 — dependências portáteis, verificadas e ativadas por Workspace.
 *
 * O bundle só declara origem e hash. O preview nunca baixa; o import (já confirmado na
 * UI) baixa para staging, confere SHA-256, extrai com proteção contra zip-slip e então
 * move atomicamente para um cache por conteúdo. A ativação é um arquivo pequeno dentro
 * do Workspace, portanto versões diferentes podem coexistir sem tocar no PATH global.
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { createHash } from 'node:crypto';
import { gunzipSync } from 'node:zlib';
import {
  MANAGED_PACK_MANIFEST_FILE,
  ManagedPackManifest,
  type ManagedDependencyInstallResult,
  type ManagedPackArtifact,
  type ManagedPackDependency,
  type ManagedPackPreview,
} from '@pleiades/contracts';
import { extractZip, normalizeZipPath, readZip } from './zip';

const REGISTRY_VERSION = 1;
const MAX_ARTIFACT_BYTES = 512 * 1024 * 1024;
const MAX_EXPANDED_BYTES = 1024 * 1024 * 1024;

interface ActivePackRecord {
  package_version: string;
  activated_at: string;
  manifest: ManagedPackManifest;
}

interface ActivePackRegistry {
  version: 1;
  packs: Record<string, ActivePackRecord>;
}

export type ManagedFetch = typeof fetch;

export function managedPlatformKey(platform = process.platform, arch = process.arch): string {
  return `${platform}-${arch}`;
}

function selectArtifact(
  dependency: ManagedPackDependency,
  platformKey: string,
): ManagedPackArtifact | null {
  return dependency.artifacts[platformKey] ?? dependency.artifacts.any ?? null;
}

function executableMap(dependency: ManagedPackDependency, artifact: ManagedPackArtifact): Record<string, string> {
  return artifact.executables ?? dependency.executables;
}

function readJson(file: string): unknown {
  return JSON.parse(fs.readFileSync(file, 'utf8')) as unknown;
}

function atomicWriteJson(file: string, value: unknown): void {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const temp = `${file}.${process.pid}.${Date.now()}.tmp`;
  fs.writeFileSync(temp, `${JSON.stringify(value, null, 2)}\n`, { encoding: 'utf8', mode: 0o600 });
  fs.renameSync(temp, file);
}

function safeRelative(rel: string, label: string): string {
  const normalized = normalizeZipPath(rel);
  if (normalized.endsWith('/')) throw new Error(`${label} aponta para uma pasta, não um arquivo.`);
  return normalized;
}

/** Extrator TAR deliberadamente pequeno: arquivos/diretórios, sem links ou devices. */
function extractTarGz(bytes: Buffer, destDir: string): void {
  const tar = gunzipSync(bytes, { maxOutputLength: MAX_EXPANDED_BYTES });
  let offset = 0;
  while (offset + 512 <= tar.length) {
    const header = tar.subarray(offset, offset + 512);
    if (header.every((byte) => byte === 0)) break;
    const text = (start: number, length: number): string =>
      header.subarray(start, start + length).toString('utf8').replace(/\0.*$/, '');
    const prefix = text(345, 155);
    const name = [prefix, text(0, 100)].filter(Boolean).join('/');
    const sizeText = text(124, 12).trim();
    const size = Number.parseInt(sizeText || '0', 8);
    if (!Number.isSafeInteger(size) || size < 0) throw new Error(`entrada TAR inválida: ${name}`);
    const expectedChecksum = Number.parseInt(text(148, 8).trim().replace(/\0/g, '') || '0', 8);
    const checksumHeader = Buffer.from(header);
    checksumHeader.fill(0x20, 148, 156);
    const actualChecksum = checksumHeader.reduce((sum, byte) => sum + byte, 0);
    if (expectedChecksum !== actualChecksum) throw new Error(`checksum TAR inválido: ${name}`);
    if (offset + 512 + size > tar.length) throw new Error(`conteúdo TAR truncado: ${name}`);
    const type = String.fromCharCode(header[156] ?? 0);
    const rel = safeRelative(type === '5' ? name.replace(/\/+$/, '') : name, 'entrada TAR');
    const target = path.join(destDir, rel);
    if (type === '0' || type === '\0') {
      fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.writeFileSync(target, tar.subarray(offset + 512, offset + 512 + size));
    } else if (type === '5') {
      fs.mkdirSync(target, { recursive: true });
    } else if (type !== 'x' && type !== 'g') {
      throw new Error(`tipo TAR não suportado (${JSON.stringify(type)}) em ${name}`);
    }
    offset += 512 + Math.ceil(size / 512) * 512;
  }
}

export class ManagedDependencyManager {
  private readonly cacheRoot: string;

  constructor(
    private readonly dataRoot: string,
    private readonly fetchImpl: ManagedFetch = fetch,
    private readonly platformKey = managedPlatformKey(),
  ) {
    this.cacheRoot = path.join(dataRoot, 'managed-artifacts');
  }

  readManifest(bundleRoot: string): ManagedPackManifest | null {
    const file = path.join(bundleRoot, MANAGED_PACK_MANIFEST_FILE);
    if (!fs.existsSync(file)) return null;
    try {
      return ManagedPackManifest.parse(readJson(file));
    } catch (err) {
      throw new Error(`pack.json inválido: ${(err as Error).message}`);
    }
  }

  preview(bundleRoot: string): ManagedPackPreview | null {
    const manifest = this.readManifest(bundleRoot);
    if (!manifest) return null;
    return {
      manifest,
      platform_key: this.platformKey,
      dependencies: manifest.dependencies.map((dependency) => {
        const artifact = selectArtifact(dependency, this.platformKey);
        const installed = artifact ? this.cacheIsUsable(dependency, artifact) : false;
        return {
          id: dependency.id,
          title: dependency.title,
          version: dependency.version,
          license: dependency.license,
          required: dependency.required,
          state: installed ? 'installed' as const : artifact ? 'download_required' as const : 'unsupported' as const,
          size_bytes: artifact?.size_bytes ?? null,
        };
      }),
    };
  }

  async installAndActivate(bundleRoot: string, workspaceId: string): Promise<ManagedDependencyInstallResult[]> {
    const manifest = this.readManifest(bundleRoot);
    if (!manifest) return [];
    const registry = this.readRegistry(workspaceId, true);

    const unsupported = manifest.dependencies.filter(
      (dependency) => dependency.required && !selectArtifact(dependency, this.platformKey),
    );
    if (unsupported.length > 0) {
      throw new Error(
        `Este pack não oferece ${unsupported.map((d) => d.title).join(', ')} para ${this.platformKey}. Nada foi instalado.`,
      );
    }

    const results: ManagedDependencyInstallResult[] = [];
    for (const dependency of manifest.dependencies) {
      const artifact = selectArtifact(dependency, this.platformKey);
      if (!artifact) {
        results.push({ id: dependency.id, title: dependency.title, version: dependency.version, status: 'skipped' });
        continue;
      }
      if (this.cacheIsUsable(dependency, artifact)) {
        results.push({ id: dependency.id, title: dependency.title, version: dependency.version, status: 'reused' });
        continue;
      }
      await this.installArtifact(dependency, artifact);
      results.push({ id: dependency.id, title: dependency.title, version: dependency.version, status: 'installed' });
    }

    registry.packs[manifest.id] = {
      package_version: manifest.package_version,
      activated_at: new Date().toISOString(),
      manifest,
    };
    atomicWriteJson(this.registryFile(workspaceId), registry);
    return results;
  }

  /** Resolve uma dependência ativa no Workspace sem consultar PATH nem rede. */
  resolveExecutable(workspaceId: string, dependencyId: string, executable: string): string | null {
    const registry = this.readRegistry(workspaceId);
    for (const record of this.activeRecords(registry)) {
      const dependency = record.manifest.dependencies.find((candidate) => candidate.id === dependencyId);
      if (!dependency) continue;
      const artifact = selectArtifact(dependency, this.platformKey);
      if (!artifact) return null;
      const rel = executableMap(dependency, artifact)[executable];
      if (!rel) return null;
      const resolved = path.join(this.artifactPayloadDir(artifact), safeRelative(rel, `${dependencyId}.${executable}`));
      return fs.existsSync(resolved) && fs.statSync(resolved).isFile() ? resolved : null;
    }
    return null;
  }

  /** Raiz verificada do artefato ativo, usada pelo host sandboxed de applets. */
  resolveDependencyRoot(workspaceId: string, dependencyId: string): string | null {
    const registry = this.readRegistry(workspaceId);
    for (const record of this.activeRecords(registry)) {
      const dependency = record.manifest.dependencies.find((candidate) => candidate.id === dependencyId);
      if (!dependency) continue;
      const artifact = selectArtifact(dependency, this.platformKey);
      if (!artifact || !this.cacheIsUsable(dependency, artifact)) return null;
      return this.artifactPayloadDir(artifact);
    }
    return null;
  }

  private registryFile(workspaceId: string): string {
    return path.join(this.dataRoot, 'workspaces', workspaceId, 'managed', 'active-packs.json');
  }

  /** Dependência de id repetido: a ativação mais recente vence de modo determinístico. */
  private activeRecords(registry: ActivePackRegistry): ActivePackRecord[] {
    return Object.values(registry.packs).sort(
      (a, b) => Date.parse(b.activated_at) - Date.parse(a.activated_at),
    );
  }

  private readRegistry(workspaceId: string, strict = false): ActivePackRegistry {
    const file = this.registryFile(workspaceId);
    try {
      const value = readJson(file) as Partial<ActivePackRegistry>;
      if (value.version === REGISTRY_VERSION && value.packs && typeof value.packs === 'object') {
        return { version: 1, packs: value.packs };
      }
      if (strict) throw new Error('formato inesperado');
    } catch (err) {
      if (strict && fs.existsSync(file)) {
        throw new Error(`Registro de dependências gerenciadas inválido; preserve e repare ${file}: ${(err as Error).message}`);
      }
      // Primeiro uso ou registro danificado: não impede o boot; o próximo import recria.
    }
    return { version: 1, packs: {} };
  }

  private artifactDir(artifact: ManagedPackArtifact): string {
    return path.join(this.cacheRoot, artifact.sha256.toLowerCase());
  }

  private artifactPayloadDir(artifact: ManagedPackArtifact): string {
    return path.join(this.artifactDir(artifact), 'payload');
  }

  private cacheIsUsable(dependency: ManagedPackDependency, artifact: ManagedPackArtifact): boolean {
    const dir = this.artifactDir(artifact);
    if (!fs.existsSync(path.join(dir, 'verified.json'))) return false;
    return Object.entries(executableMap(dependency, artifact)).every(([name, rel]) => {
      try {
        const file = path.join(dir, 'payload', safeRelative(rel, `${dependency.id}.${name}`));
        return fs.statSync(file).isFile();
      } catch {
        return false;
      }
    });
  }

  private async installArtifact(dependency: ManagedPackDependency, artifact: ManagedPackArtifact): Promise<void> {
    const url = new URL(artifact.url);
    if (url.protocol !== 'https:') {
      throw new Error(`${dependency.title}: apenas downloads HTTPS são aceitos.`);
    }
    fs.mkdirSync(this.cacheRoot, { recursive: true });
    const staging = fs.mkdtempSync(path.join(this.cacheRoot, '.staging-'));
    try {
      const response = await this.fetchImpl(artifact.url, { redirect: 'follow' });
      if (!response.ok) throw new Error(`download respondeu HTTP ${response.status}`);
      const declaredLength = Number(response.headers.get('content-length') ?? 0);
      if (declaredLength > MAX_ARTIFACT_BYTES) throw new Error('artefato excede o limite de 512 MB');
      const bytes = Buffer.from(await response.arrayBuffer());
      if (bytes.length > MAX_ARTIFACT_BYTES) throw new Error('artefato excede o limite de 512 MB');
      if (artifact.size_bytes != null && bytes.length !== artifact.size_bytes) {
        throw new Error(`tamanho inesperado: esperado ${artifact.size_bytes}, recebido ${bytes.length}`);
      }
      const actual = createHash('sha256').update(bytes).digest('hex');
      if (actual !== artifact.sha256.toLowerCase()) {
        throw new Error(`SHA-256 divergente: esperado ${artifact.sha256.toLowerCase()}, recebido ${actual}`);
      }

      const payload = path.join(staging, 'payload');
      fs.mkdirSync(payload, { recursive: true });
      if (artifact.format === 'zip') {
        extractZip(readZip(bytes, { maxEntries: 100_000, maxUncompressedBytes: MAX_EXPANDED_BYTES }), payload);
      } else if (artifact.format === 'tar_gz') {
        extractTarGz(bytes, payload);
      } else {
        const filename = safeRelative(artifact.filename ?? dependency.id, `${dependency.id}.filename`);
        const target = path.join(payload, filename);
        fs.mkdirSync(path.dirname(target), { recursive: true });
        fs.writeFileSync(target, bytes);
      }

      for (const [name, rel] of Object.entries(executableMap(dependency, artifact))) {
        const file = path.join(payload, safeRelative(rel, `${dependency.id}.${name}`));
        if (!fs.existsSync(file) || !fs.statSync(file).isFile()) {
          throw new Error(`executável declarado não existe no artefato: ${name} → ${rel}`);
        }
        if (process.platform !== 'win32') fs.chmodSync(file, 0o755);
      }
      fs.writeFileSync(
        path.join(staging, 'verified.json'),
        `${JSON.stringify({ sha256: artifact.sha256.toLowerCase(), source: artifact.url, verified_at: new Date().toISOString() }, null, 2)}\n`,
        { encoding: 'utf8', mode: 0o600 },
      );

      const target = this.artifactDir(artifact);
      try {
        fs.renameSync(staging, target);
      } catch (err) {
        // Outro import concorrente pode ter concluído o mesmo hash primeiro.
        if (!this.cacheIsUsable(dependency, artifact)) throw err;
      }
    } catch (err) {
      throw new Error(`${dependency.title}: ${(err as Error).message}`);
    } finally {
      fs.rmSync(staging, { recursive: true, force: true });
    }
  }
}
