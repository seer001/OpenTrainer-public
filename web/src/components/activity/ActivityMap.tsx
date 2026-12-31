import { useEffect, useRef } from "react";
import {
  circleMarker,
  latLngBounds,
  map as createMap,
  polyline,
  tileLayer,
  type LatLngExpression,
} from "leaflet";

import "leaflet/dist/leaflet.css";

import type { RouteResponse } from "../../api/client";

const OSM_TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const OSM_ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>';

function zoneColor(zone: string | null | undefined): string {
  const colors: Record<string, string> = {
    z1: "#4f8dd6",
    z2: "#32a852",
    z3: "#d4a72c",
    z4: "#e06c2b",
    z5: "#d64545",
  };
  return colors[zone ?? ""] ?? "#6f7782";
}

export function ActivityMap({
  points,
  onTileError,
}: {
  points: RouteResponse["points"];
  onTileError: () => void;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const onTileErrorRef = useRef(onTileError);

  useEffect(() => {
    onTileErrorRef.current = onTileError;
  }, [onTileError]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || !points.length) return;

    const positions = points.map(
      (point) => [point.lat, point.lon] as LatLngExpression,
    );
    const leafletMap = createMap(container, {
      maxZoom: 17,
      minZoom: 2,
      scrollWheelZoom: false,
    });
    leafletMap.fitBounds(latLngBounds(positions), { padding: [24, 24] });

    const handleTileError = () => onTileErrorRef.current();
    const tiles = tileLayer(OSM_TILE_URL, {
      attribution: OSM_ATTRIBUTION,
      referrerPolicy: "origin",
      maxZoom: 19,
    });
    tiles.on("tileerror", handleTileError);
    tiles.addTo(leafletMap);

    points.slice(1).forEach((point, index) => {
      const previous = points[index];
      if (point.segment_break_before) return;
      polyline(
        [
          [previous.lat, previous.lon],
          [point.lat, point.lon],
        ],
        {
          color: zoneColor(point.pace_zone ?? previous.pace_zone),
          weight: 5,
          opacity: 0.9,
        },
      ).addTo(leafletMap);
    });

    circleMarker([points[0].lat, points[0].lon], {
      radius: 7,
      color: "#167847",
      fillColor: "#ffffff",
      fillOpacity: 1,
      weight: 3,
    })
      .bindTooltip("起點")
      .addTo(leafletMap);

    const lastPoint = points.at(-1) ?? points[0];
    circleMarker([lastPoint.lat, lastPoint.lon], {
      radius: 7,
      color: "#b3261e",
      fillColor: "#ffffff",
      fillOpacity: 1,
      weight: 3,
    })
      .bindTooltip("終點")
      .addTo(leafletMap);

    return () => {
      tiles.off("tileerror", handleTileError);
      leafletMap.remove();
    };
  }, [points]);

  if (!points.length) return null;

  return (
    <section className="activity-map" aria-label="OpenStreetMap 路線底圖">
      <div ref={containerRef} className="activity-map-canvas" />
      <p className="activity-map-attribution">
        圖磚：{" "}
        <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">
          © OpenStreetMap contributors
        </a>
      </p>
    </section>
  );
}
