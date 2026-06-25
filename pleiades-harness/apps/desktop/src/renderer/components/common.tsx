import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import type { InferencePath, SecrecyProfile, ServiceStatus } from '@pleiades/contracts';
import { PATH_IMPLICATION, PATH_LABEL, pathClass } from '../util';

export function PathPill({ path, xs }: { path: InferencePath; xs?: boolean }): JSX.Element {
  return (
    <span className={`pill ${xs ? 'xs' : ''} ${pathClass(path)}`} title={PATH_IMPLICATION[path]}>
      <span className="dot" />
      {PATH_LABEL[path]}
    </span>
  );
}

const SECRECY_HUE: Record<SecrecyProfile, string> = {
  local_strict: 'var(--green)',
  institutional_internal: 'var(--blue)',
  pi_subscriptions_allowed: 'var(--terracotta)',
  mixed_controlled: 'var(--amber)',
};

export function SecrecyDot({ profile }: { profile: SecrecyProfile }): JSX.Element {
  return <span className="secrecy-dot" style={{ background: SECRECY_HUE[profile] }} />;
}

const STATE_CLASS: Record<ServiceStatus, string> = {
  active: 's-active',
  degraded: 's-degraded',
  registering: 's-degraded',
  disconnected: 's-disconnected',
  unavailable: 's-unavailable',
  unconfigured: 's-unavailable',
  blocked: 's-blocked',
};

export function StatusDot({ state }: { state: ServiceStatus }): JSX.Element {
  return <span className={`sdot ${STATE_CLASS[state]}`} />;
}

export function Spinner(): JSX.Element {
  return <span className="spinner" aria-hidden />;
}

export function Md({ children }: { children: string }): JSX.Element {
  return (
    <Markdown
      remarkPlugins={[remarkGfm]}
      components={{
        a: ({ children: c }) => <span>{c}</span>,
      }}
    >
      {children}
    </Markdown>
  );
}
