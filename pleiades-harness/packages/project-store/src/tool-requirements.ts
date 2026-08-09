/**
 * Diagnóstico de pré-requisitos de ferramentas (F7, RF-020): verifica binários no PATH
 * e pacotes Python com mensagens acionáveis. Nunca lança — o pior caso é `ok: false`
 * com issues explicando o que instalar.
 */
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import type { ToolManifest, ToolRequirementsResult } from '@pleiades/contracts';

const WIN_EXTS = ['.exe', '.cmd', '.bat', '.com'];

/** Dicas de instalação para binários comuns do domínio pericial. */
const INSTALL_HINTS: Record<string, string> = {
  python3: 'instale via https://python.org ou "brew install python3"',
  tesseract: 'instale via "brew install tesseract" (macOS) ou "apt install tesseract-ocr"',
  libreoffice: 'instale via https://libreoffice.org ou "brew install --cask libreoffice"',
  git: 'instale via https://git-scm.com ou "brew install git"',
};

function findInPath(binary: string, pathEnv: string): string | null {
  const dirs = pathEnv.split(path.delimiter).filter(Boolean);
  const names = process.platform === 'win32' ? [binary, ...WIN_EXTS.map((ext) => binary + ext)] : [binary];
  for (const dir of dirs) {
    for (const name of names) {
      const candidate = path.join(dir, name);
      try {
        fs.accessSync(candidate, fs.constants.X_OK);
        try {
          if (fs.statSync(candidate).isFile()) return candidate;
        } catch {
          // App Execution Aliases da Microsoft Store (WindowsApps) são reparse
          // points APPEXECLINK: stat() falha com EACCES, mas são executáveis.
          if (fs.lstatSync(candidate).isSymbolicLink()) return candidate;
        }
      } catch {
        /* não é este */
      }
    }
  }
  return null;
}

export function checkToolRequirements(
  manifest: ToolManifest,
  pathEnv: string,
  resolveManaged: (dependencyId: string, executable: string) => string | null = () => null,
): ToolRequirementsResult {
  const issues: string[] = [];
  try {
    const found = new Map<string, string | null>();
    for (const binary of manifest.requirements.binaries) {
      const resolved = findInPath(binary, pathEnv);
      found.set(binary, resolved);
      if (!resolved) {
        const hint = INSTALL_HINTS[binary] ?? 'instale-o e garanta que esteja no PATH';
        issues.push(`✗ ${binary} não encontrado no PATH — ${hint}`);
      }
    }

    for (const dependency of manifest.requirements.managed_dependencies ?? []) {
      if (!resolveManaged(dependency.id, dependency.executable)) {
        issues.push(
          `✗ dependência gerenciada "${dependency.id}.${dependency.executable}" não está ativa neste Workspace — reimporte o pack que fornece essa ferramenta`,
        );
      }
    }

    if (manifest.requirements.python_packages.length > 0) {
      const python = found.get('python3') ?? findInPath('python3', pathEnv);
      if (!python) {
        if (!manifest.requirements.binaries.includes('python3')) {
          issues.push(`✗ python3 não encontrado no PATH — ${INSTALL_HINTS.python3}`);
        }
        // Sem python3 não há como testar os imports (RF-020: nada de crash).
      } else {
        for (const pkg of manifest.requirements.python_packages) {
          try {
            execFileSync(python, ['-c', `import ${pkg}`], { stdio: 'pipe', timeout: 10_000 });
          } catch {
            issues.push(`✗ pacote Python "${pkg}" ausente — "pip3 install ${pkg}"`);
          }
        }
      }
    }
  } catch (err) {
    issues.push(`Falha ao verificar requisitos: ${(err as Error).message}`);
  }
  return { ok: issues.length === 0, issues };
}
