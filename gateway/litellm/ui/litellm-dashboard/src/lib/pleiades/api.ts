import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { pleiadesFetch, type Method, type PleiadesApiError } from "@/lib/http/pleiadesFetch";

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
