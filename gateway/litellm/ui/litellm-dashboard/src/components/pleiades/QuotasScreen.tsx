"use client";

import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePleiadesChange, usePleiadesQuery } from "@/lib/pleiades/api";
import { parseLimit, usagePercent } from "@/lib/pleiades/logic";
import type { QuotaUser, Quotas, WindowName } from "@/lib/pleiades/types";
import { ErrorNote, FIELD_CLASS, Field, QueryBoundary, Section, useNumberFormat } from "./PleiadesShared";

const WINDOWS: WindowName[] = ["5h", "week", "month"];

function WindowCell({ user, window }: { user: QuotaUser; window: WindowName }) {
  const { t } = useTranslation();
  const number = useNumberFormat(0);
  const use = user.windows[window];
  const percent = usagePercent(use);
  return (
    <TableCell className={use.exceeded ? "text-destructive" : undefined}>
      <div className="text-sm">
        {number(use.used)} / {use.limit === null ? t("pleiades.quotas.noLimit") : number(use.limit)}
      </div>
      {percent !== null && (
        <div
          role="progressbar"
          aria-label={t("pleiades.quotas.windowOf", { user: user.email, window: t(`pleiades.windows.${window}`) })}
          aria-valuenow={percent}
          aria-valuemin={0}
          aria-valuemax={100}
          className="mt-1 h-1.5 w-28 rounded bg-muted"
        >
          <div className={`h-full rounded ${use.exceeded ? "bg-destructive" : "bg-primary"}`} style={{ width: `${percent}%` }} />
        </div>
      )}
    </TableCell>
  );
}

function OverrideForm({ quotas, initialEmail }: { quotas: Quotas; initialEmail: string }) {
  const { t } = useTranslation();
  const change = usePleiadesChange();
  const existing = quotas.users.find((u) => u.email === initialEmail);
  const [email, setEmail] = useState(initialEmail);
  const [values, setValues] = useState<Record<WindowName, string>>({
    "5h": existing?.limits["5h"]?.toString() ?? "",
    week: existing?.limits.week?.toString() ?? "",
    month: existing?.limits.month?.toString() ?? "",
  });
  const [invalid, setInvalid] = useState(false);

  const submit = () => {
    const parsed = WINDOWS.map((w) => [w, parseLimit(values[w])] as const);
    if (!email.trim() || parsed.some(([, v]) => v === "invalid")) {
      setInvalid(true);
      return;
    }
    setInvalid(false);
    change.mutate({
      method: "PUT",
      path: `/pleiades/admin/quotas/${encodeURIComponent(email.trim())}`,
      body: { limits: Object.fromEntries(parsed) },
    });
  };

  return (
    <form
      aria-label={t("pleiades.quotas.overrideForm")}
      className="flex flex-wrap items-end gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <Field label={t("pleiades.common.email")} htmlFor="quota-email">
        <input id="quota-email" type="email" className={FIELD_CLASS} value={email} onChange={(event) => setEmail(event.target.value)} />
      </Field>
      {WINDOWS.map((w) => (
        <Field key={w} label={t("pleiades.quotas.limitOf", { window: t(`pleiades.windows.${w}`) })} htmlFor={`quota-${w}`}>
          <input
            id={`quota-${w}`}
            inputMode="numeric"
            placeholder={quotas.defaults[w] === null ? t("pleiades.quotas.noLimit") : String(quotas.defaults[w])}
            className={FIELD_CLASS}
            value={values[w]}
            onChange={(event) => setValues((current) => ({ ...current, [w]: event.target.value }))}
          />
        </Field>
      ))}
      <Button type="submit" disabled={change.isPending}>
        {t("pleiades.common.save")}
      </Button>
      <Button
        type="button"
        variant="outline"
        disabled={!email.trim() || change.isPending}
        onClick={() => change.mutate({ method: "DELETE", path: `/pleiades/admin/quotas/${encodeURIComponent(email.trim())}` })}
      >
        {t("pleiades.quotas.removeOverride")}
      </Button>
      {invalid && (
        <p role="alert" className="w-full text-sm text-destructive">
          {t("pleiades.quotas.invalid")}
        </p>
      )}
      {change.isSuccess && <p className="w-full text-sm text-muted-foreground">{t("pleiades.common.saved")}</p>}
      <div className="w-full">
        <ErrorNote error={change.error} />
      </div>
    </form>
  );
}

function QuotaTables({ quotas }: { quotas: Quotas }) {
  const { t } = useTranslation();
  const number = useNumberFormat(0);
  const [editing, setEditing] = useState("");
  return (
    <>
      <Section id="quotas-use" title={t("pleiades.quotas.useByWindow")}>
        <p className="text-sm text-muted-foreground">{t("pleiades.quotas.unit")}</p>
        {quotas.users.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("pleiades.quotas.empty")}</p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t("pleiades.common.user")}</TableHead>
                {WINDOWS.map((w) => (
                  <TableHead key={w}>{t(`pleiades.windows.${w}`)}</TableHead>
                ))}
                <TableHead>{t("pleiades.common.actions")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {quotas.users.map((user) => (
                <TableRow key={user.email}>
                  <TableCell>{user.email}</TableCell>
                  {WINDOWS.map((w) => (
                    <WindowCell key={w} user={user} window={w} />
                  ))}
                  <TableCell>
                    <Button size="sm" variant="outline" aria-label={t("pleiades.quotas.adjust", { user: user.email })} onClick={() => setEditing(user.email)}>
                      {t("pleiades.quotas.adjustAction")}
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Section>
      <Section id="quotas-override" title={t("pleiades.quotas.overrides")}>
        <OverrideForm key={editing} quotas={quotas} initialEmail={editing} />
      </Section>
      <Section id="quotas-local" title={t("pleiades.quotas.localUse")}>
        <p className="text-sm text-muted-foreground">{t("pleiades.quotas.localNote")}</p>
        {quotas.local_usage.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("pleiades.quotas.localEmpty")}</p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t("pleiades.common.worker")}</TableHead>
                <TableHead>{t("pleiades.common.user")}</TableHead>
                <TableHead>{t("pleiades.quotas.requests")}</TableHead>
                <TableHead>{t("pleiades.quotas.inputTokens")}</TableHead>
                <TableHead>{t("pleiades.quotas.outputTokens")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {quotas.local_usage.map((row) => (
                <TableRow key={`${row.worker_id}/${row.email}`}>
                  <TableCell>{row.worker_name}</TableCell>
                  <TableCell>{row.email}</TableCell>
                  <TableCell>{number(row.requests)}</TableCell>
                  <TableCell>{number(row.input_tokens)}</TableCell>
                  <TableCell>{number(row.output_tokens)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Section>
    </>
  );
}

export default function QuotasScreen() {
  const quotas = usePleiadesQuery<Quotas>("/pleiades/admin/quotas", { refetchSeconds: 30 });
  return <QueryBoundary query={quotas}>{(data) => <QuotaTables quotas={data} />}</QueryBoundary>;
}
