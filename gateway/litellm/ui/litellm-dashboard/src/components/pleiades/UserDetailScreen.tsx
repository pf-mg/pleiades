"use client";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { buttonVariants } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { PleiadesApiError, useUsageByModel, useUsageSeries, useUserDetail } from "@/lib/pleiades/api";
import { DEFAULT_CHART_RANGE, QUOTA_WINDOWS, isUserId, userLabel } from "@/lib/pleiades/logic";
import type { ChartRange, UserAuditEvent, UserDetail } from "@/lib/pleiades/types";
import { DuplicateMarker, ModelBreakdown, OverMarker, OverrideForm, RangePicker, UnknownUserBadge, UsageChart, WindowUsage } from "./QuotaParts";
import { QueryBoundary, Section, useDateFormat, useNumberFormat } from "./PleiadesShared";

const BACK_HREF = "?";

function BackLink() {
  const { t } = useTranslation();
  return (
    <Link href={BACK_HREF} className={`${buttonVariants({ variant: "outline", size: "sm" })} w-fit`}>
      <ArrowLeft aria-hidden="true" />
      {t("pleiades.quotas.back")}
    </Link>
  );
}

function NotFound() {
  const { t } = useTranslation();
  return (
    <div className="flex flex-col items-start gap-3">
      <BackLink />
      <h2 className="text-lg font-semibold text-foreground">{t("pleiades.quotas.notFound")}</h2>
      <p className="text-sm text-muted-foreground">{t("pleiades.quotas.notFoundNote")}</p>
    </div>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col">
      <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
      <dd className="text-sm">{children}</dd>
    </div>
  );
}

function auditText(event: UserAuditEvent, t: (key: never) => string): string {
  const keys: Record<string, string> = {
    "quota.override_set": "pleiades.quotas.auditSet",
    "quota.override_deleted": "pleiades.quotas.auditDeleted",
  };
  return keys[event.action] ? t(keys[event.action] as never) : event.action;
}

function limitsText(details: Record<string, unknown>, empty: string, number: (value: number) => string): string {
  const parts = QUOTA_WINDOWS.map((w) => {
    const value = details[`limit_${w}`];
    return typeof value === "number" ? `${w}: ${number(value)}` : null;
  }).filter((part): part is string => part !== null);
  return parts.length > 0 ? parts.join(", ") : empty;
}

function AuditTable({ audit }: { audit: UserDetail["audit"] }) {
  const { t } = useTranslation();
  const date = useDateFormat();
  const number = useNumberFormat(0);
  if (!audit.available) return <p className="text-sm text-muted-foreground">{t("pleiades.quotas.auditUnavailable")}</p>;
  if (audit.records.length === 0) return <p className="text-sm text-muted-foreground">{t("pleiades.quotas.auditNone")}</p>;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>{t("pleiades.quotas.colAt")}</TableHead>
          <TableHead>{t("pleiades.quotas.colActor")}</TableHead>
          <TableHead>{t("pleiades.quotas.colAction")}</TableHead>
          <TableHead>{t("pleiades.quotas.colDetails")}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {audit.records.map((event) => (
          <TableRow key={event.id}>
            <TableCell>{date(event.at)}</TableCell>
            <TableCell>{event.actor}</TableCell>
            <TableCell>{auditText(event, t as never)}</TableCell>
            <TableCell>{limitsText(event.details, "-", number)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function Detail({ detail }: { detail: UserDetail }) {
  const { t } = useTranslation();
  const date = useDateFormat();
  const number = useNumberFormat(0);
  const [days, setDays] = useState<ChartRange>(DEFAULT_CHART_RANGE);
  const series = useUsageSeries(days, detail.user_id);
  const byModel = useUsageByModel(days, detail.user_id);
  const identity = detail.identity;
  const label = identity ? userLabel(identity) : null;
  const windowName = (w: (typeof QUOTA_WINDOWS)[number]) => t(`pleiades.windows.${w}`);
  const limit = (value: number | null) => (value === null ? t("pleiades.quotas.noLimit") : number(value));
  return (
    <div className="flex flex-col gap-6">
      <BackLink />
      <Section id="user-identity" title={label ?? t("pleiades.quotas.unknownUser")}>
        <div className="flex flex-wrap items-center gap-2">
          {!detail.known && <UnknownUserBadge />}
          <OverMarker user={detail} />
        </div>
        {!detail.known && <p className="text-sm text-muted-foreground">{t("pleiades.quotas.unknownUserNote")}</p>}
        <dl className="grid grid-cols-2 gap-3 md:grid-cols-3">
          <Fact label={t("pleiades.quotas.userId")}>
            <code>{detail.user_id}</code>
          </Fact>
          {identity && (
            <>
              <Fact label={t("pleiades.common.email")}>{identity.email ?? "-"}</Fact>
              <Fact label={t("pleiades.common.name")}>{identity.name ?? "-"}</Fact>
              {identity.role && <Fact label={t("pleiades.quotas.role")}>{identity.role}</Fact>}
              <Fact label={t("pleiades.quotas.firstSeen")}>{date(identity.first_seen_at)}</Fact>
              <Fact label={t("pleiades.quotas.colLastSeen")}>{date(identity.last_seen_at)}</Fact>
            </>
          )}
        </dl>
        <DuplicateMarker duplicates={detail.duplicates} detailed />
      </Section>

      <Section id="user-key" title={t("pleiades.quotas.keyTitle")}>
        {detail.key ? (
          <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Fact label={t("pleiades.quotas.keyState")}>{detail.key.exists ? t("pleiades.common.yes") : t("pleiades.common.no")}</Fact>
            <Fact label={t("pleiades.common.created")}>{date(detail.key.created_at)}</Fact>
            <Fact label={t("pleiades.quotas.keyExpires")}>{date(detail.key.expires_at)}</Fact>
            <Fact label={t("pleiades.quotas.keyLastUsed")}>{date(detail.key.last_used_at)}</Fact>
          </dl>
        ) : (
          <p className="text-sm text-muted-foreground">{t("pleiades.quotas.keyNone")}</p>
        )}
        <p className="text-sm text-muted-foreground">{t("pleiades.quotas.keyNote")}</p>
      </Section>

      <RangePicker value={days} onChange={setDays} />
      <Section id="user-chart" title={t("pleiades.quotas.chartTitle")}>
        <QueryBoundary query={series}>{(data) => <UsageChart series={data.series} days={days} />}</QueryBoundary>
      </Section>
      <Section id="user-models" title={t("pleiades.quotas.usageByModel")}>
        <QueryBoundary query={byModel}>{(data) => <ModelBreakdown models={data.models} />}</QueryBoundary>
      </Section>

      <Section id="user-windows" title={t("pleiades.quotas.windowsTitle")}>
        <p className="text-sm text-muted-foreground">{t("pleiades.quotas.unit")}</p>
        <p className="text-sm">{t("pleiades.quotas.inFlight", { count: detail.in_flight.count })}</p>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{t("pleiades.quotas.colWindow")}</TableHead>
              <TableHead>{t("pleiades.quotas.colUsed")}</TableHead>
              <TableHead>{t("pleiades.quotas.colRemaining")}</TableHead>
              <TableHead>{t("pleiades.quotas.limitsEffective")}</TableHead>
              <TableHead>{t("pleiades.quotas.limitsDefault")}</TableHead>
              <TableHead>{t("pleiades.quotas.limitsOverride")}</TableHead>
              <TableHead>{t("pleiades.common.state")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {QUOTA_WINDOWS.map((w) => (
              <TableRow key={w}>
                <TableCell>{windowName(w)}</TableCell>
                <TableCell>
                  <WindowUsage use={detail.windows[w]} label={t("pleiades.quotas.windowOf", { user: label ?? detail.user_id, window: windowName(w) })} />
                </TableCell>
                <TableCell>{detail.windows[w].remaining === null || detail.windows[w].remaining === undefined ? t("pleiades.quotas.noLimit") : number(detail.windows[w].remaining)}</TableCell>
                <TableCell>{limit(detail.limits[w])}</TableCell>
                <TableCell>{limit(detail.defaults[w])}</TableCell>
                <TableCell>{detail.override?.[w] == null ? t("pleiades.quotas.overrideNone") : number(detail.override[w])}</TableCell>
                <TableCell>{detail.windows[w].exceeded ? t("pleiades.quotas.overLimitShort") : t("pleiades.quotas.withinLimit")}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Section>

      <Section id="user-override" title={t("pleiades.quotas.overrides")}>
        <OverrideForm key={JSON.stringify(detail.override)} userId={detail.user_id} defaults={detail.defaults} override={detail.override} />
      </Section>

      <Section id="user-audit" title={t("pleiades.quotas.auditTitle")}>
        <AuditTable audit={detail.audit} />
      </Section>
    </div>
  );
}

function LoadedDetail({ userId }: { userId: string }) {
  const query = useUserDetail(userId);
  if (query.error instanceof PleiadesApiError && query.error.status === 404) return <NotFound />;
  return <QueryBoundary query={query}>{(detail) => <Detail detail={detail} />}</QueryBoundary>;
}

export default function UserDetailScreen({ userId }: { userId: string }) {
  if (!isUserId(userId)) return <NotFound />;
  return <LoadedDetail userId={userId.trim().toLowerCase()} />;
}
