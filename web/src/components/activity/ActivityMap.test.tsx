import { render, screen } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";

const leaflet = vi.hoisted(() => {
  const state = { tileErrorHandler: undefined as (() => void) | undefined };
  const mapInstance = {
    fitBounds: vi.fn(),
    remove: vi.fn(),
  };
  const tileLayerInstance = {
    on: vi.fn(),
    off: vi.fn(),
    addTo: vi.fn(),
  };
  tileLayerInstance.on.mockImplementation((...args: [string, () => void]) => {
    state.tileErrorHandler = args[1];
    return tileLayerInstance;
  });
  tileLayerInstance.off.mockImplementation(() => tileLayerInstance);
  tileLayerInstance.addTo.mockImplementation(() => tileLayerInstance);

  const polylineInstance = {
    addTo: vi.fn(),
  };
  polylineInstance.addTo.mockImplementation(() => polylineInstance);

  const circleMarkerInstance = {
    bindTooltip: vi.fn(),
    addTo: vi.fn(),
  };
  circleMarkerInstance.bindTooltip.mockImplementation(() => circleMarkerInstance);
  circleMarkerInstance.addTo.mockImplementation(() => circleMarkerInstance);

  return {
    state,
    mapInstance,
    tileLayerInstance,
    polylineInstance,
    circleMarkerInstance,
    map: vi.fn(() => mapInstance),
    latLngBounds: vi.fn((positions: unknown) => ({ positions })),
    tileLayer: vi.fn(() => tileLayerInstance),
    polyline: vi.fn(() => polylineInstance),
    circleMarker: vi.fn(() => circleMarkerInstance),
  };
});

vi.mock("leaflet", () => ({
  map: leaflet.map,
  latLngBounds: leaflet.latLngBounds,
  tileLayer: leaflet.tileLayer,
  polyline: leaflet.polyline,
  circleMarker: leaflet.circleMarker,
}));

import { ActivityMap } from "./ActivityMap";

const points = [
  { timestamp: "2026-01-01T00:00:00Z", elapsed_s: 0, lat: 25.03, lon: 121.56, pace_s_per_km: 300, pace_zone: "z4", movement_state: "running" as const, segment_break_before: false },
  { timestamp: "2026-01-01T00:00:01Z", elapsed_s: 1, lat: 25.031, lon: 121.561, pace_s_per_km: 290, pace_zone: "z5", movement_state: "running" as const, segment_break_before: false },
  { timestamp: "2026-01-01T00:00:10Z", elapsed_s: 10, lat: 25.04, lon: 121.57, pace_s_per_km: 500, pace_zone: "z2", movement_state: "walking" as const, segment_break_before: true },
];

beforeEach(() => {
  vi.clearAllMocks();
  leaflet.state.tileErrorHandler = undefined;
});

test("uses only the fixed OSM host with origin-only referrer and visible attribution", () => {
  const onTileError = vi.fn();
  const { rerender, unmount } = render(
    <ActivityMap points={points} onTileError={onTileError} />,
  );

  const mapSection = screen.getByLabelText("OpenStreetMap 路線底圖");
  const canvas = mapSection.querySelector(".activity-map-canvas");
  expect(leaflet.map).toHaveBeenCalledWith(canvas, {
    maxZoom: 17,
    minZoom: 2,
    scrollWheelZoom: false,
  });
  expect(leaflet.mapInstance.fitBounds).toHaveBeenCalledWith(
    { positions: points.map((point) => [point.lat, point.lon]) },
    { padding: [24, 24] },
  );
  expect(leaflet.tileLayer).toHaveBeenCalledWith(
    "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    expect.objectContaining({
      attribution: expect.stringContaining("OpenStreetMap contributors"),
      referrerPolicy: "origin",
      maxZoom: 19,
    }),
  );
  expect(leaflet.tileLayerInstance.on).toHaveBeenCalledWith(
    "tileerror",
    expect.any(Function),
  );
  expect(leaflet.tileLayerInstance.addTo).toHaveBeenCalledWith(leaflet.mapInstance);
  expect(screen.getByRole("link", { name: "© OpenStreetMap contributors" })).toHaveAttribute(
    "href",
    "https://www.openstreetmap.org/copyright",
  );
  expect(leaflet.polyline).toHaveBeenCalledOnce();
  expect(leaflet.polyline).toHaveBeenCalledWith(
    [
      [25.03, 121.56],
      [25.031, 121.561],
    ],
    { color: "#d64545", weight: 5, opacity: 0.9 },
  );
  expect(leaflet.circleMarker).toHaveBeenCalledTimes(2);
  expect(leaflet.circleMarkerInstance.bindTooltip).toHaveBeenNthCalledWith(1, "起點");
  expect(leaflet.circleMarkerInstance.bindTooltip).toHaveBeenNthCalledWith(2, "終點");

  const updatedTileError = vi.fn();
  rerender(<ActivityMap points={points} onTileError={updatedTileError} />);
  leaflet.state.tileErrorHandler?.();
  expect(updatedTileError).toHaveBeenCalledOnce();
  expect(onTileError).not.toHaveBeenCalled();
  expect(leaflet.map).toHaveBeenCalledOnce();

  unmount();
  expect(leaflet.tileLayerInstance.off).toHaveBeenCalledWith(
    "tileerror",
    expect.any(Function),
  );
  expect(leaflet.mapInstance.remove).toHaveBeenCalledOnce();
});
