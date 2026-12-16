"use client";

import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { usePleiadesQuery } from "@/lib/pleiades/api";
import { QueryBoundary, Section } from "./PleiadesShared";

export interface BootstrapCommands {
  host: string;
  port: number;
  fingerprint: string;
  commands: { windows: string; linux: string };
}

export const BOOTSTRAP_PATH = "/pleiades/admin/workers/bootstrap-commands";

export function formatFingerprint(hex: string): string {
  return (hex.toUpperCase().match(/.{1,2}/g) ?? []).join(":");
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);
  return (
    <Button
      variant="outline"
      size="sm"
      aria-label={label}
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => setCopied(true));
      }}
    >
      {copied ? t("pleiades.workers.copied") : t("pleiades.workers.copy")}
    </Button>
  );
}

function CommandBlock({ id, title, command }: { id: string; title: string; command: string }) {
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-3">
        <h3 id={id} className="text-sm font-medium">
          {title}
        </h3>
        <CopyButton text={command} label={title} />
      </div>
      <pre aria-labelledby={id} className="overflow-auto whitespace-pre-wrap break-all rounded-md border border-border bg-muted p-3 font-mono text-xs">
        {command}
      </pre>
    </div>
  );
}

export default function InstallWorkerCard() {
  const { t } = useTranslation();
  const query = usePleiadesQuery<BootstrapCommands>(BOOTSTRAP_PATH);
  return (
    <Section id="install-worker" title={t("pleiades.workers.install.title")}>
      <p className="text-sm text-muted-foreground">{t("pleiades.workers.install.explain")}</p>
      <QueryBoundary query={query}>
        {(data) => (
          <>
            <CommandBlock id="install-windows" title={t("pleiades.workers.install.windows")} command={data.commands.windows} />
            <CommandBlock id="install-linux" title={t("pleiades.workers.install.linux")} command={data.commands.linux} />
            <div className="flex flex-col gap-1">
              <span className="text-sm font-medium">{t("pleiades.workers.install.fingerprint")}</span>
              <code data-testid="ca-fingerprint" className="break-all rounded-md border border-border bg-muted px-3 py-2 font-mono text-xs">
                {formatFingerprint(data.fingerprint)}
              </code>
              <p className="text-sm text-muted-foreground">{t("pleiades.workers.install.fingerprintHelp")}</p>
            </div>
          </>
        )}
      </QueryBoundary>
      <p className="text-sm text-muted-foreground">{t("pleiades.workers.install.codeNote")}</p>
    </Section>
  );
}
