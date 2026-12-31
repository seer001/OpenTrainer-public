import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import { Button, Card, EmptyState, Metric, Skeleton, Status, Table } from ".";

test("renders accessible primitives with text plus status icon", async () => {
  const user = userEvent.setup();
  render(
    <Card>
      <Metric label="Load" value="42" detail="today" tone="positive" />
      <Status kind="caution" label="Needs review" detail="stale data" />
      <EmptyState title="No activities">Import a FIT file.</EmptyState>
      <Skeleton width="120px" />
      <Button>Open</Button>
      <Table caption="Recent activities" columns={[{ key: "sport", header: "Sport", render: (row) => row.sport }]} rows={[{ id: 1, sport: "Run" }]} />
    </Card>,
  );
  expect(screen.getByRole("status")).toHaveTextContent("Needs review");
  expect(screen.getByRole("table")).toHaveAccessibleName("Recent activities");
  await user.tab();
  expect(screen.getByRole("button", { name: "Open" })).toHaveFocus();
});
