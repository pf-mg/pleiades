"use client";

import { Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { usePleiadesChange, type ChangeRequest } from "@/lib/pleiades/api";
import { toRegistrationTtl } from "@/lib/pleiades/logic";
import InstallWorkerCard from "./InstallWorkerCard";
import { ErrorNote, FIELD_CLASS, Field, Section, useDateFormat } from "./PleiadesShared";

interface IssuedCode {
  code: string;
  expires_at: string;
}

const LIFETIMES = [1, 24, 168] as const;

export function AddWorkerContent() {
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

export function AddWorkerDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const { t } = useTranslation();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] gap-4 overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{t("pleiades.workers.addTitle")}</DialogTitle>
          <DialogDescription>{t("pleiades.workers.addDescription")}</DialogDescription>
        </DialogHeader>
        <AddWorkerContent />
      </DialogContent>
    </Dialog>
  );
}

export default function AddWorkerButton({ variant = "default" }: { variant?: "default" | "outline" }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant={variant} onClick={() => setOpen(true)}>
        <Plus aria-hidden="true" />
        {t("pleiades.workers.addAction")}
      </Button>
      <AddWorkerDialog open={open} onOpenChange={setOpen} />
    </>
  );
}