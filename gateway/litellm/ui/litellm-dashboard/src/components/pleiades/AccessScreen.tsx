"use client";

import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { PleiadesApiError, usePleiadesChange, usePleiadesQuery } from "@/lib/pleiades/api";
import type { IpEntry, IpList } from "@/lib/pleiades/types";
import { ErrorNote, FIELD_CLASS, Field, QueryBoundary, Section, useDateFormat } from "./PleiadesShared";

const BASE = "/pleiades/admin/ip-allowlist";

function AddForm() {
  const { t } = useTranslation();
  const change = usePleiadesChange();
  const [cidr, setCidr] = useState("");
  const [description, setDescription] = useState("");
  return (
    <form
      aria-label={t("pleiades.access.addForm")}
      className="flex flex-wrap items-end gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        change.mutate(
          { method: "POST", path: BASE, body: { cidr: cidr.trim(), description: description.trim() } },
          {
            onSuccess: () => {
              setCidr("");
              setDescription("");
            },
          },
        );
      }}
    >
      <Field label={t("pleiades.access.range")} htmlFor="ip-cidr">
        <input id="ip-cidr" className={FIELD_CLASS} placeholder="203.0.113.0/24" value={cidr} onChange={(event) => setCidr(event.target.value)} />
      </Field>
      <Field label={t("pleiades.common.description")} htmlFor="ip-description">
        <input id="ip-description" className={FIELD_CLASS} value={description} onChange={(event) => setDescription(event.target.value)} />
      </Field>
      <Button type="submit" disabled={!cidr.trim() || !description.trim() || change.isPending}>
        {t("pleiades.common.add")}
      </Button>
      <div className="w-full">
        <ErrorNote error={change.error} />
      </div>
    </form>
  );
}

function EntriesTable({ list }: { list: IpList }) {
  const { t } = useTranslation();
  const date = useDateFormat();
  const change = usePleiadesChange();
  const [confirming, setConfirming] = useState<IpEntry | null>(null);
  const [failure, setFailure] = useState<Error | null>(null);

  const remove = (entry: IpEntry, confirmed: boolean) => {
    setFailure(null);
    change.mutate(
      { method: "DELETE", path: `${BASE}/${entry.id}${confirmed ? "?confirm_self_removal=true" : ""}` },
      {
        onSuccess: () => setConfirming(null),
        onError: (error) => {
          if (error instanceof PleiadesApiError && error.code === "confirmation_required") setConfirming(entry);
          else setFailure(error);
        },
      },
    );
  };

  return (
    <>
      <p className="text-sm text-muted-foreground">{t("pleiades.access.yourAddress", { address: list.client_ip || "-" })}</p>
      {list.using_bootstrap && (
        <Alert>
          <AlertDescription>{t("pleiades.access.bootstrap", { ranges: list.bootstrap_ranges.join(", ") || "-" })}</AlertDescription>
        </Alert>
      )}
      {confirming && (
        <Alert variant="destructive" role="alertdialog" aria-label={t("pleiades.access.confirmTitle")}>
          <AlertDescription className="flex flex-col gap-2">
            <span>{t("pleiades.access.confirmBody", { range: confirming.cidr })}</span>
            <span className="flex gap-2">
              <Button variant="destructive" disabled={change.isPending} onClick={() => remove(confirming, true)}>
                {t("pleiades.access.confirmRemove")}
              </Button>
              <Button variant="outline" onClick={() => setConfirming(null)}>
                {t("pleiades.common.cancel")}
              </Button>
            </span>
          </AlertDescription>
        </Alert>
      )}
      <ErrorNote error={failure} />
      {list.entries.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("pleiades.access.empty")}</p>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{t("pleiades.access.range")}</TableHead>
              <TableHead>{t("pleiades.common.description")}</TableHead>
              <TableHead>{t("pleiades.access.addedBy")}</TableHead>
              <TableHead>{t("pleiades.common.created")}</TableHead>
              <TableHead>{t("pleiades.common.actions")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {list.entries.map((entry) => (
              <TableRow key={entry.id}>
                <TableCell className="font-mono">{entry.cidr}</TableCell>
                <TableCell>{entry.description}</TableCell>
                <TableCell>{entry.created_by}</TableCell>
                <TableCell className="text-xs">{date(entry.created_at)}</TableCell>
                <TableCell>
                  <Button
                    size="sm"
                    variant="destructive"
                    disabled={change.isPending}
                    aria-label={t("pleiades.access.removeEntry", { range: entry.cidr })}
                    onClick={() => remove(entry, false)}
                  >
                    {t("pleiades.common.remove")}
                  </Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </>
  );
}

export default function AccessScreen() {
  const { t } = useTranslation();
  const list = usePleiadesQuery<IpList>(BASE);
  return (
    <>
      <Section id="access-list" title={t("pleiades.access.list")}>
        <QueryBoundary query={list}>{(data) => <EntriesTable list={data} />}</QueryBoundary>
      </Section>
      <Section id="access-add" title={t("pleiades.access.add")}>
        <AddForm />
      </Section>
    </>
  );
}
