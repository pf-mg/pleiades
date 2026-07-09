/**
 * F11 — miniaturas de imagens coladas (Composer + histórico).
 *
 * O renderer sandboxado não lê o disco: no momento do paste o Composer já tem o data URL
 * (do próprio clipboard) e o registra aqui; ao reabrir uma sessão, o histórico busca a
 * imagem de volta via `readPastedImage` (IPC) e alimenta o mesmo cache.
 */
import { useEffect, useState } from 'react';
import { ImageIcon, X } from 'lucide-react';
import type { ImageAttachment } from '@pleiades/contracts';
import { getClient } from './client';

const dataUrlByImageId = new Map<string, string>();

export function putImageDataUrl(imageId: string, dataUrl: string): void {
  dataUrlByImageId.set(imageId, dataUrl);
}

/** Data URL da miniatura: cache do paste desta sessão de app, ou leitura via IPC (reload). */
export function useImageDataUrl(sessionId: string | undefined, img: ImageAttachment): string | null {
  const [url, setUrl] = useState<string | null>(dataUrlByImageId.get(img.image_id) ?? null);
  useEffect(() => {
    if (url || !sessionId) return;
    let alive = true;
    void getClient()
      .readPastedImage(sessionId, img.relative_path)
      .then((dataUrl) => {
        if (!alive || !dataUrl) return;
        dataUrlByImageId.set(img.image_id, dataUrl);
        setUrl(dataUrl);
      });
    return () => {
      alive = false;
    };
  }, [sessionId, img.image_id, img.relative_path, url]);
  return url;
}

/**
 * Miniatura de imagem colada: quadradinho arredondado com "×" sobreposto (Composer) ou só
 * visual (histórico); clique abre o preview ampliado. Estilos em app.css (.image-thumb).
 */
export function ImageThumb({
  sessionId,
  img,
  onRemove,
}: {
  sessionId: string | undefined;
  img: ImageAttachment;
  onRemove?: () => void;
}): JSX.Element {
  const url = useImageDataUrl(sessionId, img);
  const [zoom, setZoom] = useState(false);
  const label = img.relative_path.split('/').pop() ?? img.relative_path;
  return (
    <span className="image-thumb" title={`${img.relative_path} · ${(img.size_bytes / 1024).toFixed(0)} KB`}>
      {url ? (
        <img src={url} alt={label} onClick={() => setZoom(true)} />
      ) : (
        <span className="thumb-placeholder" aria-label={label}>
          <ImageIcon size={16} />
        </span>
      )}
      {onRemove && (
        <button className="thumb-remove" onClick={onRemove} aria-label={`Remover ${label}`}>
          <X size={11} />
        </button>
      )}
      {zoom && url && (
        <div className="image-zoom" role="dialog" aria-label={label} onClick={() => setZoom(false)}>
          <img src={url} alt={label} />
        </div>
      )}
    </span>
  );
}
