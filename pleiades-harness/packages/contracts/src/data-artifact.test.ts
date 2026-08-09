import { describe, expect, it } from 'vitest';
import { parseDataArtifact } from './index';

describe('parseDataArtifact', () => {
  it('aceita artefatos F4 completos', () => {
    expect(parseDataArtifact({
      kind: 'chart',
      artifact_id: 'art_1',
      vega_lite_spec: { mark: 'bar' },
      sql: 'select 1',
    })).toMatchObject({ kind: 'chart', artifact_id: 'art_1' });
  });

  it('rejeita JSON genérico de ferramentas em vez de tratá-lo como gráfico', () => {
    expect(parseDataArtifact({
      engine: 'pleiades-cyberchef-compatible-subset',
      output: 'DSC7{flag}',
      recipe: [{ op: 'From Base64' }],
    })).toBeNull();
  });
});
