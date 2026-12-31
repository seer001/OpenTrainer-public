import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { getNavigationPreferences, getSyncStatus, putNavigationPreferences } from "./client";

const LOCAL_FAVORITES_KEY = "opentrainer.favorites";

function readLocalFavorites(): string[] {
  try {
    const parsed: unknown = JSON.parse(window.localStorage.getItem(LOCAL_FAVORITES_KEY) ?? "[]");
    return Array.isArray(parsed) ? parsed.filter((value): value is string => typeof value === "string") : [];
  } catch {
    return [];
  }
}

function writeLocalFavorites(favorites: string[]) {
  window.localStorage.setItem(LOCAL_FAVORITES_KEY, JSON.stringify(favorites));
}

export function useFavorites() {
  const queryClient = useQueryClient();
  const preference = useQuery({ queryKey: ["preferences", "navigation"], queryFn: getNavigationPreferences, retry: false });
  const mutation = useMutation({
    mutationFn: putNavigationPreferences,
    onSuccess: (next) => queryClient.setQueryData(["preferences", "navigation"], next),
  });
  const remote = preference.data?.value.favorites;
  const favorites = Array.isArray(remote) ? remote.filter((value): value is string => typeof value === "string") : readLocalFavorites();

  function toggleFavorite(id: string) {
    const next = favorites.includes(id) ? favorites.filter((item) => item !== id) : [...favorites, id];
    writeLocalFavorites(next);
    mutation.mutate({ favorites: next });
  }

  return { favorites, toggleFavorite, isSaving: mutation.isPending };
}

export function useSyncFreshness() {
  return useQuery({
    queryKey: ["sync", "status"],
    queryFn: getSyncStatus,
    staleTime: 5_000,
    retry: false,
    refetchOnWindowFocus: true,
    refetchInterval: (query) => query.state.data?.job_active ? 2_000 : 60_000,
    refetchIntervalInBackground: false,
  });
}
