/**
 * Cliente genérico para servidores com API compatível com OpenAI (F16 — node-only).
 *
 * Generaliza `lmstudio.ts`, que já falava o protocolo (`/v1/models`,
 * `/v1/chat/completions` em SSE, `Authorization: Bearer`) mas estava preso a três decisões:
 * allowlist de loopback, só `node:http` e configuração singleton. Aqui as três caem, sob
 * regras explícitas:
 *
 * - **Zona `machine` exige loopback** (F16 §6.2, invariante 1). É a única zona VERIFICADA;
 *   é ela que sustenta o perfil `local_strict`, então a checagem é estrutural e roda tanto
 *   na configuração quanto na construção do cliente (defesa em profundidade).
 * - **TLS de certificado interno usa PINAGEM, nunca `rejectUnauthorized: false`**
 *   (F16 §6.3). O certificado fixado entra como CA própria e a identidade é conferida pelo
 *   fingerprint — o que faz a conexão abortar durante o handshake, antes de qualquer byte
 *   de conteúdo do usuário ser escrito.
 * - **O proxy de ambiente nunca é consultado**: `node:http`/`node:https` diretos não honram
 *   HTTP(S)_PROXY, mantendo a paridade com `ollama.ts` e com `httpx(trust_env=False)` do nó
 *   Python. Para destinos de intranet isso é desejável, não acidental.
 *
 * Importado apenas pelo processo main do Electron — nunca pelo bundle do renderer.
 */
import http from 'node:http';
import https from 'node:https';
import tls from 'node:tls';
import { URL } from 'node:url';
import type { ModelEndpoint, TrustZone } from '@pleiades/contracts';

/** Hosts que caracterizam loopback — a única evidência estrutural de custódia `machine`. */
const LOOPBACK_HOSTS = new Set(['127.0.0.1', '::1', 'localhost', '0:0:0:0:0:0:0:1']);

/**
 * `URL.hostname` devolve IPv6 entre colchetes (`[::1]`) — sem tirá-los, um servidor em
 * loopback IPv6 seria classificado como remoto e o usuário não conseguiria declarar a zona
 * `machine` para ele.
 */
function hostOf(baseUrl: string): string {
  const host = new URL(baseUrl).hostname.toLowerCase();
  return host.startsWith('[') && host.endsWith(']') ? host.slice(1, -1) : host;
}

/**
 * Arma um prazo REAL para a requisição.
 *
 * `req.setTimeout()` sozinho não serve: ele configura o ocioso do socket e só passa a valer
 * depois que a conexão TCP se estabelece. Num destino que não responde ao connect — servidor
 * de intranet desligado, porta barrada por firewall, IP inexistente — a requisição fica
 * pendurada até o timeout do sistema operacional (~75 s no macOS). Como o §7 exige que um
 * provedor fora do ar não trave o inventário dos demais, o prazo tem de ser independente.
 */
function armDeadline(req: http.ClientRequest, timeoutMs: number, onTimeout: () => void): () => void {
  const timer = setTimeout(() => {
    req.destroy(new Error(`timeout após ${timeoutMs}ms`));
    onTimeout();
  }, timeoutMs);
  timer.unref?.();
  return () => clearTimeout(timer);
}

/** Separador do id namespaced (F16 §5.4). Dois-pontos duplos não ocorrem em ids de modelo. */
export const MODEL_ID_SEPARATOR = '::';

export interface OpenAiCompatConfig {
  id: string;
  label: string;
  baseUrl: string;
  trustZone: TrustZone;
  apiKey?: string | null;
  /** Certificado fixado (PEM) para servidores de intranet com CA própria/self-signed. */
  tlsCertPem?: string | null;
  /** Fingerprint SHA-256 do certificado fixado, no formato `AA:BB:…` — conferido no handshake. */
  tlsFingerprint?: string | null;
  runtime?: ModelEndpoint['runtime'];
}

export interface OpenAiCompatSecurity {
  provider_id: string;
  base_url: string;
  trust_zone: TrustZone;
  /** Se a URL é de loopback (fato de rede, não declaração). */
  is_loopback: boolean;
  /** Se a declaração de zona é coerente com a URL. Só `machine` pode ser inválida. */
  zone_valid: boolean;
  uses_tls: boolean;
  /** Se há certificado fixado — obrigatório para TLS com CA própria. */
  cert_pinned: boolean;
  models_endpoint_valid: boolean;
  auth_required: boolean;
  safe_to_use: boolean;
  warnings: string[];
}

export interface ChatTurn {
  role: 'user' | 'assistant' | 'system';
  content: string;
}

interface RemoteModel {
  id: string;
  type?: string;
  state?: string;
  max_context_length?: number;
  loaded_context_length?: number;
  capabilities?: string[];
}

/** Erro de pinagem — distinto dos erros de rede para a UI poder suspender o provedor. */
export class CertificatePinMismatchError extends Error {
  constructor(
    readonly expected: string,
    readonly actual: string,
  ) {
    super(
      `Certificado do servidor não confere com o fixado (esperado ${expected}, recebido ${actual}). ` +
        'O provedor foi suspenso: a máquina do outro lado pode não ser a que você declarou.',
    );
    this.name = 'CertificatePinMismatchError';
  }
}

/** Zona `machine` só é válida em loopback — a checagem que protege `local_strict`. */
export function isLoopbackUrl(baseUrl: string): boolean {
  try {
    return LOOPBACK_HOSTS.has(hostOf(baseUrl));
  } catch {
    return false;
  }
}

/**
 * Valida a declaração de zona contra a URL. Devolve o motivo da recusa ou `null` se válida.
 * Só `machine` pode ser recusada: `institutional` e `external` são declarações de custódia
 * que a rede não pode contestar (uma VPS sob controle do usuário tem IP público).
 */
export function validateZoneDeclaration(baseUrl: string, zone: TrustZone): string | null {
  if (zone !== 'machine') return null;
  if (isLoopbackUrl(baseUrl)) return null;
  return 'A zona "Só esta máquina" exige um endereço de loopback (127.0.0.1, ::1 ou localhost). Para uma máquina remota, declare "Institucional interno" ou "Externo".';
}

/** Rota de mecanismo de um provedor: loopback continua em `local_only` (F16 §5.3). */
export function pathForProvider(baseUrl: string): 'local_only' | 'openai_compat' {
  return isLoopbackUrl(baseUrl) ? 'local_only' : 'openai_compat';
}

/** Id namespaced (F16 §5.4) — impede que dois servidores com o mesmo modelo se confundam. */
export function namespacedModelId(providerId: string, remoteId: string): string {
  return `${providerId}${MODEL_ID_SEPARATOR}${remoteId}`;
}

/** Desfaz o namespace. Id sem separador é pré-F16 e volta como `providerId: null`. */
export function parseModelId(modelId: string): { providerId: string | null; remoteId: string } {
  const at = modelId.indexOf(MODEL_ID_SEPARATOR);
  if (at < 0) return { providerId: null, remoteId: modelId };
  return {
    providerId: modelId.slice(0, at),
    remoteId: modelId.slice(at + MODEL_ID_SEPARATOR.length),
  };
}

/** Campos de DN podem vir repetidos (array) em certificados; a UI mostra um texto só. */
function flatten(value: string | string[] | undefined): string {
  if (Array.isArray(value)) return value.join(', ');
  return value ?? '';
}

/** Normaliza um fingerprint para comparação (maiúsculas, sem separadores). */
function normalizeFingerprint(fp: string): string {
  return fp.replace(/[^a-fA-F0-9]/g, '').toUpperCase();
}

function toPem(raw: Buffer): string {
  return `-----BEGIN CERTIFICATE-----\n${raw
    .toString('base64')
    .replace(/(.{64})/g, '$1\n')
    .trim()}\n-----END CERTIFICATE-----\n`;
}

/**
 * Serializa a CADEIA apresentada, da folha para a raiz, não só a folha.
 *
 * Só a folha não basta quando o servidor manda cadeia: o OpenSSL monta o caminho de
 * confiança usando os certificados que o servidor enviou e vai parar na raiz interna, que
 * não está em nenhum armazenamento confiável — o handshake morre em
 * `SELF_SIGNED_CERT_IN_CHAIN` mesmo com a folha correta em `ca`. É o caso do ingress do
 * OpenShift e de qualquer CA institucional. Fixar a cadeia toda torna aquela raiz confiável
 * PARA ESTA CONEXÃO apenas; a identidade continua presa ao fingerprint da folha, então
 * trocar o servidor por outro emitido pela mesma CA continua sendo detectado.
 */
function chainToPem(leaf: tls.DetailedPeerCertificate): string {
  const pems: string[] = [];
  const seen = new Set<string>();
  let node: tls.DetailedPeerCertificate | undefined = leaf;
  // A raiz autoassinada aponta para si mesma como emissora; sem o `seen`, laço infinito.
  while (node?.raw && !seen.has(node.fingerprint256)) {
    seen.add(node.fingerprint256);
    pems.push(toPem(node.raw));
    node = node.issuerCertificate;
  }
  return pems.join('');
}

/**
 * Lê o certificado apresentado por um servidor TLS, para o usuário conferir o fingerprint
 * fora de banda antes de fixá-lo (fluxo TOFU do §6.3).
 *
 * Deliberadamente NÃO faz requisição HTTP: só o handshake TLS. Nenhum token e nenhum
 * conteúdo do usuário trafegam aqui, então aceitar um certificado ainda não validado neste
 * ponto específico não expõe nada — é exatamente o que se está pedindo ao usuário para
 * autorizar.
 */
export function probeCertificate(
  baseUrl: string,
  timeoutMs = 6000,
): Promise<{ fingerprint: string; pem: string; subject: string; issuer: string; validTo: string }> {
  const url = new URL(baseUrl);
  return new Promise((resolve, reject) => {
    const socket = tls.connect(
      {
        host: url.hostname,
        port: Number(url.port) || 443,
        servername: url.hostname,
        rejectUnauthorized: false, // ver docstring: só handshake, nenhum dado trafega
      },
      () => {
        const cert = socket.getPeerCertificate(true);
        socket.destroy();
        if (!cert || !cert.raw) {
          reject(new Error('servidor não apresentou certificado'));
          return;
        }
        resolve({
          // O fingerprint é o da FOLHA — é ele que a UI mostra para conferência fora de banda
          // e que o `checkServerIdentity` compara. O PEM leva a cadeia inteira (ver
          // `chainToPem`), porque é o que permite o handshake fechar com CA interna.
          fingerprint: cert.fingerprint256 ?? '',
          pem: chainToPem(cert),
          subject: flatten(cert.subject?.CN),
          issuer: flatten(cert.issuer?.CN),
          validTo: cert.valid_to ?? '',
        });
      },
    );
    socket.setTimeout(timeoutMs, () => {
      socket.destroy();
      reject(new Error('timeout no handshake TLS'));
    });
    socket.on('error', reject);
  });
}

export class OpenAiCompatClient {
  private config: OpenAiCompatConfig;

  constructor(config: OpenAiCompatConfig) {
    const invalid = validateZoneDeclaration(config.baseUrl, config.trustZone);
    if (invalid) throw new Error(`Provedor "${config.label}": ${invalid}`);
    this.config = config;
  }

  get id(): string {
    return this.config.id;
  }

  get label(): string {
    return this.config.label;
  }

  url(): string {
    return this.config.baseUrl;
  }

  zone(): TrustZone {
    return this.config.trustZone;
  }

  private get isTls(): boolean {
    return new URL(this.config.baseUrl).protocol === 'https:';
  }

  private authHeaders(): Record<string, string> {
    const key = this.config.apiKey?.trim();
    return key ? { Authorization: `Bearer ${key}` } : {};
  }

  /**
   * Opções de TLS. Com certificado fixado, ele entra como CA e a identidade é conferida
   * pelo fingerprint — `rejectUnauthorized` continua `true`, então um certificado trocado
   * derruba a conexão no handshake. Sem pino, vale a cadeia pública normal.
   */
  private tlsOptions(): https.RequestOptions {
    const { tlsCertPem, tlsFingerprint } = this.config;
    if (!tlsCertPem || !tlsFingerprint) return {};
    const expected = normalizeFingerprint(tlsFingerprint);
    return {
      ca: [tlsCertPem],
      rejectUnauthorized: true,
      // Sem pool: o agente global do Node (keepAlive ligado desde a v19) reaproveita socket
      // por host/porta/`ca`, e o pino NÃO entra nessa chave. Um provedor repinado para outro
      // fingerprint sob a mesma CA pegaria carona numa conexão já aberta e o
      // `checkServerIdentity` abaixo nunca rodaria — o handshake é o único ponto onde a
      // pinagem é conferida, então ele precisa acontecer em toda requisição.
      agent: false,
      // Servidor de intranet costuma não ter SAN casando com o IP; o pino substitui a
      // conferência de nome, que é o que o usuário efetivamente autorizou.
      checkServerIdentity: (_host: string, cert: tls.PeerCertificate): Error | undefined => {
        const actual = normalizeFingerprint(cert.fingerprint256 ?? '');
        if (actual !== expected) {
          return new CertificatePinMismatchError(tlsFingerprint, cert.fingerprint256 ?? '(nenhum)');
        }
        return undefined;
      },
    };
  }

  private request(
    path: string,
    options: http.RequestOptions,
    onResponse: (res: http.IncomingMessage) => void,
  ): http.ClientRequest {
    const url = new URL(path, this.config.baseUrl);
    const merged: http.RequestOptions = { ...options, ...(this.isTls ? this.tlsOptions() : {}) };
    return this.isTls
      ? https.request(url, merged, onResponse)
      : http.request(url, merged, onResponse);
  }

  /** Posture de segurança do provedor — alimenta o painel de status e o botão "Testar". */
  async validateSecurity(timeoutMs = 5000): Promise<OpenAiCompatSecurity> {
    const warnings: string[] = [];
    const is_loopback = isLoopbackUrl(this.config.baseUrl);
    const zone_valid = validateZoneDeclaration(this.config.baseUrl, this.config.trustZone) === null;
    const uses_tls = this.isTls;
    const cert_pinned = !!(this.config.tlsCertPem && this.config.tlsFingerprint);

    if (!zone_valid) warnings.push('zone_declaration_invalid');
    // Corroboração, não portão (§6.5): destino remoto sem TLS trafega conteúdo em claro.
    if (!is_loopback && !uses_tls) warnings.push('remote_without_tls');

    let models_endpoint_valid = false;
    let auth_required = false;
    try {
      const body = await this.getJson<{ data?: unknown[] }>('/v1/models', timeoutMs);
      models_endpoint_valid = Array.isArray(body.data);
    } catch (err) {
      const msg = (err as Error).message;
      if (err instanceof CertificatePinMismatchError) warnings.push('cert_pin_mismatch');
      else if (msg.includes('401') || msg.includes('403')) {
        auth_required = true;
        warnings.push('auth_required');
      } else warnings.push(`models_check_failed:${msg}`);
    }

    return {
      provider_id: this.config.id,
      base_url: this.config.baseUrl,
      trust_zone: this.config.trustZone,
      is_loopback,
      zone_valid,
      uses_tls,
      cert_pinned,
      models_endpoint_valid,
      auth_required,
      safe_to_use: zone_valid && models_endpoint_valid,
      warnings,
    };
  }

  /**
   * Inventário do provedor. Tenta a REST nativa do LM Studio (`/api/v0/models`, metadados
   * mais ricos) e cai para a rota OpenAI-compat, que é o denominador comum de vLLM,
   * llama.cpp e afins.
   */
  async listModels(timeoutMs = 6000): Promise<ModelEndpoint[]> {
    // `timeoutMs` é o orçamento TOTAL do provedor, não de cada requisição: como há duas
    // tentativas em cadeia, dar o prazo cheio a cada uma faria um servidor pendurado custar
    // o dobro do teto — e o §7 promete que um provedor doente não atrase o inventário.
    const started = Date.now();
    const remaining = (): number => Math.max(500, timeoutMs - (Date.now() - started));
    try {
      const body = await this.getJson<{ data?: RemoteModel[] }>('/api/v0/models', remaining());
      if (Array.isArray(body.data)) {
        return body.data.filter((m) => m.type !== 'embeddings').map((m) => this.toEndpoint(m));
      }
    } catch {
      /* servidor sem a REST nativa — segue para a rota padrão */
    }
    const body = await this.getJson<{ data?: { id: string }[] }>('/v1/models', remaining());
    return (body.data ?? []).map((m) => this.toEndpoint({ id: m.id }));
  }

  /** Stream de `/v1/chat/completions` (SSE). Chama `onToken` a cada delta. */
  async chatStream(
    remoteModelId: string,
    messages: ChatTurn[],
    onToken: (delta: string) => void,
    signal?: AbortSignal,
    connectTimeoutMs = 15_000,
  ): Promise<string> {
    const payload = JSON.stringify({ model: remoteModelId, messages, stream: true });
    return new Promise<string>((resolve, reject) => {
      // Prazo só até a resposta COMEÇAR: gerar tokens pode legitimamente levar minutos, mas
      // conectar não. Sem isto, um servidor inalcançável pendura o turno indefinidamente.
      let cancel = (): void => {};
      const req = this.request(
        '/v1/chat/completions',
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Content-Length': Buffer.byteLength(payload),
            ...this.authHeaders(),
          },
        },
        (res) => {
          cancel();
          if (res.statusCode && res.statusCode >= 400) {
            res.resume();
            reject(new Error(this.describeStatus(res.statusCode, '/v1/chat/completions')));
            return;
          }
          let full = '';
          let buffer = '';
          res.setEncoding('utf8');
          res.on('data', (chunk: string) => {
            buffer += chunk;
            let nl: number;
            while ((nl = buffer.indexOf('\n')) >= 0) {
              const line = buffer.slice(0, nl).trim();
              buffer = buffer.slice(nl + 1);
              if (!line.startsWith('data:')) continue;
              const data = line.slice(5).trim();
              if (!data || data === '[DONE]') continue;
              try {
                const obj = JSON.parse(data) as {
                  choices?: { delta?: { content?: string } }[];
                  error?: { message?: string } | string;
                };
                if (obj.error) {
                  reject(
                    new Error(typeof obj.error === 'string' ? obj.error : obj.error.message ?? 'erro do provedor'),
                  );
                  return;
                }
                const delta = obj.choices?.[0]?.delta?.content ?? '';
                if (delta) {
                  full += delta;
                  onToken(delta);
                }
              } catch {
                /* linha parcial ou não-JSON */
              }
            }
          });
          res.on('end', () => resolve(full));
          res.on('error', reject);
        },
      );
      cancel = armDeadline(req, connectTimeoutMs, () =>
        reject(new Error(`${this.config.label}: sem resposta em ${connectTimeoutMs}ms`)),
      );
      req.on('error', (err) => {
        cancel();
        reject(err);
      });
      if (signal) {
        if (signal.aborted) req.destroy(new Error('aborted'));
        signal.addEventListener(
          'abort',
          () => {
            cancel();
            req.destroy(new Error('aborted'));
          },
          { once: true },
        );
      }
      req.write(payload);
      req.end();
    });
  }

  /**
   * Encaminhamento cru de `/v1/chat/completions`: manda o corpo como veio e devolve status,
   * content-type e corpo como vieram. Existe para a ponte local que o Pi consome (F16 + F6):
   * o Pi fala com 127.0.0.1 usando uma chave fictícia e QUEM chama o servidor de verdade é
   * este cliente — com o certificado fixado e a chave do cofre. Fosse o Pi a chamar direto,
   * as duas garantias da F16 (§6.3 pinning, §9.4 custódia do segredo) morreriam no caminho.
   *
   * Cru de propósito: `chatStream` só entende texto e descartaria `tools`/`tool_calls` do
   * corpo. Aqui o que o Pi mandou chega inteiro ao servidor, e a resposta volta inteira.
   */
  chatCompletionRaw(payload: string, timeoutMs = 300_000): Promise<{ status: number; contentType: string; body: string }> {
    return new Promise((resolve, reject) => {
      let cancel = (): void => {};
      const req = this.request(
        '/v1/chat/completions',
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Content-Length': Buffer.byteLength(payload),
            ...this.authHeaders(),
          },
        },
        (res) => {
          cancel();
          let data = '';
          res.setEncoding('utf8');
          res.on('data', (c) => (data += c));
          res.on('end', () =>
            resolve({
              status: res.statusCode ?? 502,
              contentType: res.headers['content-type'] ?? 'application/json',
              body: data,
            }),
          );
          res.on('error', reject);
        },
      );
      cancel = armDeadline(req, timeoutMs, () =>
        reject(new Error(`${this.config.label}: sem resposta em ${timeoutMs}ms`)),
      );
      req.on('error', (err) => {
        cancel();
        reject(err);
      });
      req.write(payload);
      req.end();
    });
  }

  private describeStatus(status: number, path: string): string {
    if (status === 401 || status === 403) {
      return `${this.config.label} ${path} ${status} — token de API exigido ou inválido`;
    }
    return `${this.config.label} ${path} ${status}`;
  }

  private getJson<T>(path: string, timeoutMs: number): Promise<T> {
    return new Promise<T>((resolve, reject) => {
      let cancel = (): void => {};
      const req = this.request(path, { method: 'GET', headers: this.authHeaders() }, (res) => {
        if (res.statusCode && res.statusCode >= 400) {
          cancel();
          res.resume();
          reject(new Error(this.describeStatus(res.statusCode, path)));
          return;
        }
        let data = '';
        res.setEncoding('utf8');
        res.on('data', (c) => (data += c));
        res.on('end', () => {
          cancel();
          try {
            resolve(JSON.parse(data) as T);
          } catch (err) {
            reject(err as Error);
          }
        });
      });
      cancel = armDeadline(req, timeoutMs, () => reject(new Error(`timeout após ${timeoutMs}ms`)));
      req.on('error', (err) => {
        cancel();
        reject(err);
      });
      req.end();
    });
  }

  private toEndpoint(m: RemoteModel): ModelEndpoint {
    const caps = m.capabilities && m.capabilities.length > 0 ? m.capabilities : ['chat'];
    const loopback = isLoopbackUrl(this.config.baseUrl);
    return {
      model_id: namespacedModelId(this.config.id, m.id),
      display_name: `${m.id} · ${this.config.label}`,
      // Em loopback o provedor é indistinguível de um runtime local (é o caso do LM Studio
      // de hoje); remoto ganha o provedor próprio para a UI poder agrupar e rotular.
      provider: loopback ? 'local' : 'openai_compatible',
      runtime: this.config.runtime ?? 'vllm',
      inference_path: pathForProvider(this.config.baseUrl),
      trust_zone: this.config.trustZone,
      provider_id: this.config.id,
      supports_streaming: true,
      available: true,
      shared_locally: loopback,
      approved_centrally: false,
      blocked_reason: null,
      context_window: m.loaded_context_length ?? m.max_context_length ?? null,
      capabilities: caps.includes('chat') ? caps : [...caps, 'chat'],
      ...(m.state === 'loaded' ? { size_label: 'carregado' } : {}),
    };
  }
}
