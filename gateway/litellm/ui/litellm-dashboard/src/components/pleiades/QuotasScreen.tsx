"use client";
import { useMutation } from "@tanstack/react-query";
import { ArrowDown, ArrowUp } from "lucide-react";
import Link from "next/link";
import { parseAsString, useQueryState } from "nuqs";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button, buttonVariants } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { fetchUsageExport, useQuotasList, useUsageByModel, useUsageSeries, useUsageSummary, useUsageTop } from "@/lib/pleiades/api";
import {
  DEFAULT_CHART_RANGE,
  DEFAULT_LIST_PARAMS,
  PAGE_SIZES,
  QUOTA_WINDOWS,
  USED_SORT,
  nextSort,
  pageCount,
  sharePercent,
  userDetailHref,
  userLabel,
  type QuotaListParams,
} from "@/lib/pleiades/logic";
import type { ChartRange, QuotaSort, QuotaUser, Quotas, WindowName } from "@/lib/pleiades/types";
import { DuplicateMarker, GatewayErrorNote, ModelBreakdown, OverMarker, RangePicker, StatCard, UnknownUserBadge, UsageChart, WindowUsage } from "./QuotaParts";
import { FIELD_CLASS, QueryBoundary, Section, useDateFormat, useNumberFormat } from "./PleiadesShared";
import UserDetailScreen from "./UserDetailScreen";

function UserCell({ user }: { user: Pick<QuotaUser, "user_id" | "name" | "email"> }) {
  const label = userLabel(user);
  return (
    <div className="flex flex-col">
      {label ? <span className="font-medium">{label}</span> : <UnknownUserBadge />}
      {label && user.name && user.email && <span className="text-xs text-muted-foreground">{user.email}</span>}
      <code className="text-xs text-muted-foreground">{user.user_id}</code>
    </div>
  );
}

function UsageOverview({ days }: { days: ChartRange }) {
  const { t } = useTranslation();
  const number = useNumberFormat(0);
  const summary = useUsageSummary(days);
  const series = useUsageSeries(days);
  const byModel = useUsageByModel(days);
  const top = useUsageTop(days);
  return (
    <>
      <Section id="quotas-summary" title={t("pleiades.quotas.summaryTitle")}>
        <QueryBoundary query={summary}>
          {(data) => (
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <StatCard label={t("pleiades.quotas.summaryWeighted")} value={number(data.weighted_tokens)} />
              <StatCard label={t("pleiades.quotas.summaryReal")} value={number(data.real_tokens)} />
              <StatCard label={t("pleiades.quotas.requests")} value={number(data.requests)} />
              <StatCard label={t("pleiades.quotas.summaryActive")} value={number(data.active_users)} />
            </div>
          )}
        </QueryBoundary>
      </Section>
      <Section id="quotas-chart" title={t("pleiades.quotas.chartTitle")}>
        <QueryBoundary query={series}>{(data) => <UsageChart series={data.series} days={days} />}</QueryBoundary>
      </Section>
      <Section id="quotas-models" title={t("pleiades.quotas.usageByModel")}>
        <QueryBoundary query={byModel}>{(data) => <ModelBreakdown models={data.models} />}</QueryBoundary>
      </Section>
      <Section id="quotas-top" title={t("pleiades.quotas.topUsers")}>
        <QueryBoundary query={top}>
          {(data) => {
            const max = data.users.reduce((highest, row) => Math.max(highest, row.weighted_tokens), 0);
            if (data.users.length === 0) return <p className="text-sm text-muted-foreground">{t("pleiades.quotas.chartEmpty")}</p>;
            return (
              <ol className="flex flex-col gap-2">
                {data.users.map((row) => (
                  <li key={row.user_id} className="flex items-center gap-3">
                    <div className="w-56 min-w-0 truncate text-sm">
                      <Link href={userDetailHref(row.user_id)} className="underline">
                        {userLabel(row) ?? t("pleiades.quotas.unknownUser")}
                      </Link>
                    </div>
                    <div className="h-2 flex-1 rounded bg-muted">
                      <div className="h-full rounded bg-chart-2" style={{ width: `${sharePercent(row.weighted_tokens, max)}%` }} />
                    </div>
                    <div className="w-28 text-right text-sm">{number(row.weighted_tokens)}</div>
                  </li>
                ))}
              </ol>
            );
          }}
        </QueryBoundary>
      </Section>
    </>
  );
}

function SortHead({
  column,
  params,
  onSort,
  children,
}: {
  column: QuotaSort;
  params: QuotaListParams;
  onSort: (column: QuotaSort) => void;
  children: string;
}) {
  const { t } = useTranslation();
  const active = params.sort === column;
  const direction = params.order === "asc" ? "ascending" : "descending";
  const ariaSort = active ? direction : "none";
  return (
    <TableHead aria-sort={ariaSort}>
      <button type="button" className="inline-flex items-center gap-1" aria-label={t("pleiades.quotas.sortBy", { column: children })} onClick={() => onSort(column)}>
        {children}
        {active && (params.order === "asc" ? <ArrowUp aria-hidden="true" className="size-3" /> : <ArrowDown aria-hidden="true" className="size-3" />)}
      </button>
    </TableHead>
  );
}

function ExportButton({ days, params }: { days: ChartRange; params: QuotaListParams }) {
  const { t } = useTranslation();
  const [truncated, setTruncated] = useState(false);
  const download = useMutation({
    mutationFn: () => fetchUsageExport(days, params),
    onSuccess: ({ blob, filename, truncated: cut }) => {
      setTruncated(cut);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      link.click();
      URL.revokeObjectURL(url);
    },
  });
  return (
    <div className="flex flex-col items-start gap-2">
      <Button variant="outline" disabled={download.isPending} onClick={() => download.mutate()}>
        {t("pleiades.quotas.exportCsv")}
      </Button>
      {truncated && <p className="text-sm text-muted-foreground">{t("pleiades.quotas.exportTruncated")}</p>}
      <GatewayErrorNote error={download.error} />
    </div>
  );
}

function UserList({ days }: { days: ChartRange }) {
  const { t } = useTranslation();
  const date = useDateFormat();
  const [params, setParams] = useState<QuotaListParams>(DEFAULT_LIST_PARAMS);
  const [draft, setDraft] = useState("");
  const list = useQuotasList(params);
  const windowLabel = (w: WindowName) => t(`pleiades.windows.${w}`);
  const onSort = (column: QuotaSort) => setParams((current) => ({ ...current, ...nextSort(current, column), page: 1 }));
  return (
    <Section id="quotas-use" title={t("pleiades.quotas.useByWindow")}>
      <p className="text-sm text-muted-foreground">{t("pleiades.quotas.unit")}</p>
      <div className="flex flex-wrap items-end gap-3">
        <form
          role="search"
          className="flex items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            setParams((current) => ({ ...current, search: draft, page: 1 }));
          }}
        >
          <div className="flex flex-col gap-1">
            <label htmlFor="quota-search" className="text-xs font-medium text-muted-foreground">
              {t("pleiades.quotas.searchLabel")}
            </label>
            <input id="quota-search" className={`${FIELD_CLASS} w-72`} value={draft} onChange={(event) => setDraft(event.target.value)} />
          </div>
          <Button type="submit" variant="outline">
            {t("pleiades.quotas.searchAction")}
          </Button>
        </form>
        <div className="flex flex-col gap-1">
          <label htmlFor="quota-page-size" className="text-xs font-medium text-muted-foreground">
            {t("pleiades.quotas.pageSize")}
          </label>
          <select
            id="quota-page-size"
            className={FIELD_CLASS}
            value={params.pageSize}
            onChange={(event) => setParams((current) => ({ ...current, pageSize: Number(event.target.value), page: 1 }))}
          >
            {PAGE_SIZES.map((size) => (
              <option key={size} value={size}>
                {size}
              </option>
            ))}
          </select>
        </div>
        <ExportButton days={days} params={params} />
      </div>
      <QueryBoundary query={list}>
        {(data: Quotas) => {
          const pages = pageCount(data.total, data.page_size);
          if (data.users.length === 0) return <p className="text-sm text-muted-foreground">{t("pleiades.quotas.empty")}</p>;
          return (
            <>
              <Table>
                <TableHeader>
                  <TableRow>
                    <SortHead column="name" params={params} onSort={onSort}>
                      {t("pleiades.common.user")}
                    </SortHead>
                    <SortHead column="last_seen" params={params} onSort={onSort}>
                      {t("pleiades.quotas.colLastSeen")}
                    </SortHead>
                    {QUOTA_WINDOWS.map((w) => (
                      <SortHead key={w} column={USED_SORT[w]} params={params} onSort={onSort}>
                        {windowLabel(w)}
                      </SortHead>
                    ))}
                    <TableHead>{t("pleiades.common.actions")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.users.map((user) => (
                    <TableRow key={user.user_id}>
                      <TableCell>
                        <div className="flex flex-col gap-1">
                          <UserCell user={user} />
                          <OverMarker user={user} />
                          <DuplicateMarker duplicates={user.duplicates} />
                        </div>
                      </TableCell>
                      <TableCell>{date(user.last_seen_at)}</TableCell>
                      {QUOTA_WINDOWS.map((w) => (
                        <TableCell key={w}>
                          <WindowUsage use={user.windows[w]} label={t("pleiades.quotas.windowOf", { user: userLabel(user) ?? user.user_id, window: windowLabel(w) })} />
                        </TableCell>
                      ))}
                      <TableCell>
                        <Link
                          href={userDetailHref(user.user_id)}
                          aria-label={t("pleiades.quotas.open", { user: userLabel(user) ?? user.user_id })}
                          className={buttonVariants({ variant: "outline", size: "sm" })}
                        >
                          {t("pleiades.quotas.openAction")}
                        </Link>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              <div className="flex items-center gap-3 text-sm">
                <span>{t("pleiades.quotas.total", { count: data.total })}</span>
                <Button size="sm" variant="outline" disabled={data.page <= 1} onClick={() => setParams((c) => ({ ...c, page: c.page - 1 }))}>
                  {t("pleiades.quotas.previous")}
                </Button>
                <span>{t("pleiades.quotas.pageOf", { page: data.page, pages })}</span>
                <Button size="sm" variant="outline" disabled={data.page >= pages} onClick={() => setParams((c) => ({ ...c, page: c.page + 1 }))}>
                  {t("pleiades.quotas.next")}
                </Button>
              </div>
            </>
          );
        }}
      </QueryBoundary>
    </Section>
  );
}

function LocalUse() {
  const { t } = useTranslation();
  const number = useNumberFormat(0);
  const list = useQuotasList(DEFAULT_LIST_PARAMS);
  return (
    <Section id="quotas-local" title={t("pleiades.quotas.localUse")}>
      <p className="text-sm text-muted-foreground">{t("pleiades.quotas.localNote")}</p>
      <QueryBoundary query={list}>
        {(data) =>
          data.local_usage.length === 0 ? (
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
                {data.local_usage.map((row) => (
                  <TableRow key={`${row.worker_id}/${row.user_id}`}>
                    <TableCell>{row.worker_name}</TableCell>
                    <TableCell>{row.email ?? row.user_id}</TableCell>
                    <TableCell>{number(row.requests)}</TableCell>
                    <TableCell>{number(row.input_tokens)}</TableCell>
                    <TableCell>{number(row.output_tokens)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )
        }
      </QueryBoundary>
    </Section>
  );
}

export function QuotasOverview() {
  const [days, setDays] = useState<ChartRange>(DEFAULT_CHART_RANGE);
  return (
    <>
      <RangePicker value={days} onChange={setDays} />
      <UsageOverview days={days} />
      <UserList days={days} />
      <LocalUse />
    </>
  );
}

export default function QuotasScreen() {
  const [user] = useQueryState("user", parseAsString);
  return user ? <UserDetailScreen userId={user} /> : <QuotasOverview />;
}
