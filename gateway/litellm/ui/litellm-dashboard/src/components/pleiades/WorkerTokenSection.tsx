"use client";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { usePleiadesChange } from "@/lib/pleiades/api";
import type { DetailWorker, RotateResult } from "@/lib/pleiades/types";
import { rotatePath, rotatePayload, rotateValid, rotationTimes } from "@/lib/pleiades/workerControlLogic";
import { FIELD_CLASS, Field } from "./PleiadesShared";
import { usePanelFormats } from "./usePanelFormats";
import WorkerErrorNote from "./WorkerErrorNote";

export default function WorkerTokenSection({ worker }: { worker: DetailWorker }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const change = usePleiadesChange<RotateResult>();
  const [form, setForm] = useState({ overlapHours: "", expiresInHours: "" });
  const [confirming, setConfirming] = useState(false);
  const done = change.data ? rotationTimes(change.data) : null;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-muted-foreground">{t("pleiades.workerAdmin.token.help")}</p>
      <div className="flex flex-wrap items-end gap-3">
        <Field label={t("pleiades.workerAdmin.token.overlapHours")} htmlFor="rotate-overlap">
          <input id="rotate-overlap" inputMode="decimal" className={FIELD_CLASS} value={form.overlapHours} onChange={(event) => setForm({ ...form, overlapHours: event.target.value })} />
        </Field>
        <Field label={t("pleiades.workerAdmin.token.expiresInHours")} htmlFor="rotate-expires">
          <input id="rotate-expires" inputMode="decimal" className={FIELD_CLASS} value={form.expiresInHours} onChange={(event) => setForm({ ...form, expiresInHours: event.target.value })} />
        </Field>
        <Button variant="outline" disabled={!rotateValid(form) || change.isPending} onClick={() => setConfirming(true)}>
          {t("pleiades.workerAdmin.token.rotate")}
        </Button>
      </div>
      {!rotateValid(form) && <p role="alert" className="text-sm text-destructive">{t("pleiades.workerAdmin.token.hoursInvalid")}</p>}
      {done && (
        <p className="text-sm" data-testid="rotation-done">
          {t("pleiades.workerAdmin.token.done", { when: formats.exact(done.overlapEndsAt) })}{" "}
          {done.expiresAt ? t("pleiades.workerAdmin.token.expiresAt", { when: formats.exact(done.expiresAt) }) : null}
        </p>
      )}
      <WorkerErrorNote error={change.error} />
      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("pleiades.workerAdmin.token.confirmTitle", { worker: worker.name })}</AlertDialogTitle>
            <AlertDialogDescription>{t("pleiades.workerAdmin.token.confirmText")}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("pleiades.common.cancel")}</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                const body = rotatePayload(form);
                if (body) change.mutate({ method: "POST", path: rotatePath(worker.id), body });
              }}
            >
              {t("pleiades.workerAdmin.token.confirm")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
