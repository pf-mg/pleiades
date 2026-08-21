import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { effectiveToolConfig, missingToolConfig, parseToolManifest, toolSecretEnvName } from './index';

const SEND_EMAIL_MANIFEST = join(__dirname, '..', '..', '..', 'docs', 'examples', 'tools', 'send_email', 'tool.json');

describe('configuração de ferramentas (F7)', () => {
  it('parseia o tool.json real da send_email com a seção config', () => {
    const manifest = parseToolManifest(readFileSync(SEND_EMAIL_MANIFEST, 'utf8'));
    expect(manifest.config.smtp_password).toMatchObject({ secret: true, required: true });
    expect(manifest.config.smtp_host).toMatchObject({ default: 'smtp.gmail.com', required: true });
    expect(manifest.config.smtp_port?.type).toBe('integer');
  });

  it('manifesto sem seção config continua válido (default {})', () => {
    const manifest = parseToolManifest(
      JSON.stringify({
        name: 'simples',
        title: 'Simples',
        description: 'x',
        parameters: { type: 'object' },
        execution: { kind: 'subprocess', command: ['true'] },
      }),
    );
    expect(manifest.config).toEqual({});
  });

  it('effectiveToolConfig aplica defaults, respeita valores gravados e exclui secrets', () => {
    const manifest = parseToolManifest(readFileSync(SEND_EMAIL_MANIFEST, 'utf8'));
    const effective = effectiveToolConfig(manifest.config, { smtp_user: 'eu@example.com', smtp_port: 465 });
    expect(effective).toMatchObject({
      smtp_host: 'smtp.gmail.com',
      smtp_port: 465,
      smtp_user: 'eu@example.com',
      from_name: 'Pleiades Desktop',
    });
    expect('smtp_password' in effective).toBe(false);
  });

  it('missingToolConfig aponta required faltantes, contando secrets via secretsSet', () => {
    const manifest = parseToolManifest(readFileSync(SEND_EMAIL_MANIFEST, 'utf8'));
    const semNada = effectiveToolConfig(manifest.config, {});
    expect(missingToolConfig(manifest.config, semNada, {})).toEqual(['smtp_user', 'smtp_password']);

    const completo = effectiveToolConfig(manifest.config, { smtp_user: 'eu@example.com' });
    expect(missingToolConfig(manifest.config, completo, { smtp_password: true })).toEqual([]);
  });

  it('toolSecretEnvName normaliza nome e campo', () => {
    expect(toolSecretEnvName('send_email', 'smtp_password')).toBe('PLEIADES_TOOL_SEND_EMAIL_SMTP_PASSWORD');
    expect(toolSecretEnvName('minha-tool', 'api key')).toBe('PLEIADES_TOOL_MINHA_TOOL_API_KEY');
  });
});
