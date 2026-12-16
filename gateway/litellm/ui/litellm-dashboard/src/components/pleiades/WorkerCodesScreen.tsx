"use client";

import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { usePleiadesChange, type ChangeRequest } from "@/lib/pleiades/api";
import { toRegistrationTtl } from "@/lib/pleiades/logic";
import InstallWorkerCard from "./InstallWorkerCard";
import { ErrorNote, FIELD_CLASS, Field, Section, useDateFormat } from "./PleiadesShared";

interface IssuedCode {
  code: string;
  expires_at: string;
}

const LIFETIMES = [1, 24, 168] as const;

export default function WorkerCodesScreen() {
  const { t } = useTranslation();
  const date = useDateFormat();
  const change = usePleiadesChange<IssuedCode>();
  const [hours, setHours] = useState<number>(1);
  const [copied, setCopied] = useState(false);
  const issued = change.data;

  const generate = (event: FormEvent) => {
    event.preventDefault();
    setCopied(false);
    const request: ChangeRequest = {
      method: "POST",
      path: "/pleiades/admin/workers/registration-codes",
      body: { ttl_seconds: toRegistrationTtl(hours) },
    };
    change.mutate(request);
  };

  return (
    <>
      <InstallWorkerCard />
      <Section id="codes-new" title={t("pleiades.workers.generate")}>
        <p className="text-sm text-muted-foreground">{t("pleiades.workers.explain")}</p>
        <form
          aria-label={t("pleiades.workers.form")}
          className="flex flex-wrap items-end gap-3"
          onSubmit={generate}
        >
          <Field label={t("pleiades.workers.lifetime")} htmlFor="code-lifetime">
            <select id="code-lifetime" className={`${FIELD_CLASS} w-48`} value={hours} onChange={(event) => setHours(Number(event.target.value))}>
              {LIFETIMES.map((h) => (
                <option key={h} value={h}>
                  {t("pleiades.workers.hours", { count: h })}
                </option>
              ))}
            </select>
          </Field>
          <Button type="submit" disabled={change.isPending}>
            {t("pleiades.workers.generateAction")}
          </Button>
        </form>
        <ErrorNote error={change.error} />
      </Section>
      {issued && (
        <Section id="codes-issued" title={t("pleiades.workers.issued")}>
          <p className="text-sm text-muted-foreground">{t("pleiades.workers.showOnce")}</p>
          <div className="flex flex-wrap items-center gap-3">
            <code data-testid="registration-code" className="rounded-md border border-border bg-muted px-3 py-2 font-mono text-sm">
              {issued.code}
            </code>
            <Button
              variant="outline"
              onClick={() => {
                void navigator.clipboard?.writeText(issued.code).then(() => setCopied(true));
              }}
            >
              {copied ? t("pleiades.workers.copied") : t("pleiades.workers.copy")}
            </Button>
          </div>
          <p className="text-sm text-muted-foreground">{t("pleiades.workers.expires", { when: date(issued.expires_at) })}</p>
          <pre className="overflow-auto rounded-md border border-border bg-muted p-3 font-mono text-xs">
            pleiades-worker register --server {"<worker-port-url>"} --code {issued.code}
          </pre>
        </Section>
      )}
    </>
  );
}
