import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { pleiadesDownload, pleiadesFetch, type Method, type PleiadesApiError, type PleiadesDownload } from "@/lib/http/pleiadesFetch";
import { overviewPath, quotasPath, usageExportFilename, usageExportPath, usagePath, userQuotaPath, type QuotaListParams } from "./logic";
import { detailPath, preflightPath } from "./workerDetailLogic";
import type { Overview, OverviewRange, PushPreflight, Quotas, UsageByModel, UsageSeries, UsageSummary, UsageTop, UserDetail, WorkerDetail } from "./types";

export { PleiadesApiError, pleiadesFetch } from "@/lib/http/pleiadesFetch";

export const usePleiadesQuery = <T>(path: string, options: { refetchSeconds?: number } = {}) =>
  useQuery<T, PleiadesApiError>({
    queryKey: ["pleiades", path],
    queryFn: () => pleiadesFetch<T>("GET", path),
    refetchInterval: options.refetchSeconds ? options.refetchSeconds * 1000 : false,
    retry: false,
  });

export interface ChangeRequest {
  method: Exclude<Method, "GET">;
  path: string;
  body?: unknown;
}

export const usePleiadesChange = <T = unknown>() => {
  const queryClient = useQueryClient();
  return useMutation<T, PleiadesApiError, ChangeRequest>({
    mutationFn: ({ method, path, body }) => pleiadesFetch<T>(method, path, body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["pleiades"] }),
  });
};

// -- Quotas page and User_Detail --

/** One page of users (`GET /pleiades/admin/quotas`). The previous page stays on screen while the next one loads. */
export const useQuotasList = (params: QuotaListParams) =>
  useQuery<Quotas, PleiadesApiError>({
    queryKey: ["pleiades", quotasPath(params)],
    queryFn: () => pleiadesFetch<Quotas>("GET", quotasPath(params)),
    placeholderData: keepPreviousData,
    refetchInterval: 30_000,
    retry: false,
  });

export const useUsageSummary = (days: number, userId?: string | null) =>
  usePleiadesQuery<UsageSummary>(usagePath("summary", days, userId));
export const useUsageSeries = (days: number, userId?: string | null) =>
  usePleiadesQuery<UsageSeries>(usagePath("series", days, userId));
export const useUsageByModel = (days: number, userId?: string | null) =>
  usePleiadesQuery<UsageByModel>(usagePath("by-model", days, userId));
export const useUsageTop = (days: number) => usePleiadesQuery<UsageTop>(usagePath("top", days));

/** `GET /pleiades/admin/quotas/{user_id}`: identity, key metadata, windows, in-flight count, duplicates and audit. */
export const useUserDetail = (userId: string) => usePleiadesQuery<UserDetail>(userQuotaPath(userId));

/** Download the Usage_Export of the range and search filter. Resolves with the file and its name. */
export const fetchUsageExport = async (
  days: number,
  params: Pick<QuotaListParams, "search" | "sort" | "order">,
): Promise<PleiadesDownload & { filename: string }> => ({
  ...(await pleiadesDownload(usageExportPath(days, params))),
  filename: usageExportFilename(days),
});

const overviewQuery = (range: OverviewRange, kind: "live" | "charts", refetchSeconds: number) => ({
  queryKey: ["pleiades", overviewPath(range), kind],
  queryFn: () => pleiadesFetch<Overview>("GET", overviewPath(range)),
  refetchInterval: refetchSeconds * 1000,
  retry: false,
});

export const useOverviewLive = (range: OverviewRange) => useQuery<Overview, PleiadesApiError>(overviewQuery(range, "live", 15));

export const useOverviewCharts = (range: OverviewRange) => useQuery<Overview, PleiadesApiError>(overviewQuery(range, "charts", 60));
export const DETAIL_REFETCH_MS = 15_000;
export const PUSH_REFETCH_MS = 2_000;

export const useWorkerDetail = (workerId: string) =>
  useQuery<WorkerDetail, PleiadesApiError>({
    queryKey: ["pleiades", detailPath(workerId)],
    queryFn: () => pleiadesFetch<WorkerDetail>("GET", detailPath(workerId)),
    refetchInterval: (query) => (query.state.data?.active_push ? PUSH_REFETCH_MS : DETAIL_REFETCH_MS),
    retry: false,
  });

export const usePreflight = (workerId: string, model: string, enabled: boolean, revision?: string) =>
  useQuery<PushPreflight, PleiadesApiError>({
    queryKey: ["pleiades", "preflight", workerId, model, revision ?? null],
    queryFn: () => pleiadesFetch<PushPreflight>("POST", preflightPath(workerId), { model, override: [], ...(revision ? { revision } : {}) }),
    enabled,
    retry: false,
    staleTime: 10_000,
  });
