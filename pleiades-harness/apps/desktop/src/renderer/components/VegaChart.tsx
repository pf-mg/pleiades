import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { Check, Download, Image as ImageIcon } from 'lucide-react';

export interface VegaChartHandle {
  exportPng: () => Promise<void>;
  copyImage: () => Promise<void>;
}

/**
 * Renderiza uma spec Vega-Lite como gráfico (canvas), CSP-safe. Expõe `exportPng`/`copyImage`
 * via ref para que o cabeçalho do painel (ChartCard) possa acioná-los, além de exibir seus
 * próprios botões de hover quando `showActions` não é desativado (uso em blocos
 * ```vega-lite``` soltos na resposta em markdown).
 *
 * A CSP do app bloqueia `unsafe-eval`; o Vega compila expressões via `new Function()`. Por
 * isso usamos `ast: true` + `expressionInterpreter` (interpretador de AST) — sem isso o
 * gráfico quebra também no Electron empacotado.
 */
export const VegaChart = forwardRef<VegaChartHandle, { spec: Record<string, unknown>; showActions?: boolean }>(
  function VegaChart({ spec, showActions = true }, forwardedRef): JSX.Element {
    const ref = useRef<HTMLDivElement | null>(null);
    const viewRef = useRef<{ toImageURL: (t: string) => Promise<string>; finalize: () => void } | null>(null);
    const [failed, setFailed] = useState(false);
    const [copied, setCopied] = useState(false);

    useEffect(() => {
      let cancelled = false;
      void (async () => {
        if (!ref.current) return;
        try {
          const [{ default: embed }, { expressionInterpreter }] = await Promise.all([
            import('vega-embed'),
            import('vega-interpreter'),
          ]);
          if (cancelled || !ref.current) return;
          const result = await embed(ref.current, spec, {
            actions: false,
            renderer: 'canvas',
            ast: true,
            expr: expressionInterpreter,
          });
          viewRef.current = result.view as unknown as typeof viewRef.current;
        } catch {
          if (!cancelled) setFailed(true);
        }
      })();
      return () => {
        cancelled = true;
        viewRef.current?.finalize?.();
        viewRef.current = null;
      };
    }, [spec]);

    const exportPng = async (): Promise<void> => {
      if (!viewRef.current) return;
      const url = await viewRef.current.toImageURL('png');
      const a = document.createElement('a');
      a.href = url;
      a.download = 'grafico.png';
      a.click();
    };

    const copyImage = async (): Promise<void> => {
      try {
        const canvas = ref.current?.querySelector('canvas');
        if (!canvas) return;
        const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob((b) => resolve(b), 'image/png'));
        if (!blob) return;
        const ClipItem = (window as unknown as { ClipboardItem?: typeof ClipboardItem }).ClipboardItem;
        if (!ClipItem || !navigator.clipboard?.write) return;
        await navigator.clipboard.write([new ClipItem({ 'image/png': blob })]);
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1500);
      } catch {
        /* área de transferência indisponível — o PNG continua como alternativa */
      }
    };

    useImperativeHandle(forwardedRef, () => ({ exportPng, copyImage }));

    if (failed) {
      // Fallback: spec inválida → mostra os dados embutidos como tabela simples, se houver.
      const values = (spec as { data?: { values?: Record<string, unknown>[] } })?.data?.values ?? [];
      const cols = values[0] ? Object.keys(values[0]) : [];
      if (cols.length === 0) {
        return <div className="chart-fallback">Não foi possível renderizar o gráfico (spec Vega-Lite inválida).</div>;
      }
      return (
        <div className="data-table-scroll">
          <table className="data-table">
            <thead>
              <tr>{cols.map((c) => <th key={c}>{c}</th>)}</tr>
            </thead>
            <tbody>
              {values.slice(0, 200).map((row, i) => (
                <tr key={i}>
                  {cols.map((c) => {
                    const v = row[c];
                    return (
                      <td key={c} className={typeof v === 'number' ? 'num' : undefined}>
                        {v == null ? '' : String(v)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    }

    return (
      <div className="chart-figure">
        {showActions && (
          <div className="chart-actions">
            <button
              className={`msg-action${copied ? ' copied' : ''}`}
              onClick={(e) => {
                e.currentTarget.blur();
                void copyImage();
              }}
              title={copied ? 'Imagem copiada' : 'Copiar imagem'}
              aria-label={copied ? 'Imagem copiada' : 'Copiar imagem'}
            >
              {copied ? <Check size={14} /> : <ImageIcon size={14} />}
              <span>{copied ? 'Copiada' : 'Copiar imagem'}</span>
            </button>
            <button
              className="msg-action"
              onClick={(e) => {
                e.currentTarget.blur();
                void exportPng();
              }}
              title="Baixar PNG"
              aria-label="Baixar PNG"
            >
              <Download size={14} />
              <span>PNG</span>
            </button>
          </div>
        )}
        <div ref={ref} className="chart-embed" />
      </div>
    );
  },
);
