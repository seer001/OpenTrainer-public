import { useCallback, useEffect } from "react";
import { type Location, useBeforeUnload, useBlocker } from "react-router-dom";

type NavigationAttempt = {
  currentLocation: Location;
  nextLocation: Location;
};

export function useDirtyFormBlocker(isDirty: boolean) {
  useBeforeUnload(
    useCallback(
      (event) => {
        if (!isDirty) return;
        event.preventDefault();
        event.returnValue = "";
      },
      [isDirty],
    ),
  );

  const blocker = useBlocker(
    useCallback(
      ({ currentLocation, nextLocation }: NavigationAttempt) =>
        isDirty
        && (
          currentLocation.pathname !== nextLocation.pathname
          || currentLocation.search !== nextLocation.search
          || currentLocation.hash !== nextLocation.hash
        ),
      [isDirty],
    ),
  );

  useEffect(() => {
    if (!isDirty && blocker.state === "blocked") blocker.proceed();
  }, [blocker, isDirty]);

  return {
    isBlocked: blocker.state === "blocked",
    stay: () => {
      if (blocker.state === "blocked") blocker.reset();
    },
    leave: () => {
      if (blocker.state === "blocked") blocker.proceed();
    },
  };
}
