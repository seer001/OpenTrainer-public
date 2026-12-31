import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";

import { server } from "../../test/setup";
import { BackupCard } from "./BackupCard";

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <BackupCard />
    </QueryClientProvider>,
  );
}

const DEFAULTS = {
  directory: null,
  keep: 8,
  effective_directory: "/home/you/data/backups",
  effective_source: "default",
  effective_directory_exists: true,
};

test("shows which directory is in effect and where that came from", async () => {
  server.use(http.get("/api/v1/settings/backup", () => HttpResponse.json(DEFAULTS)));
  renderCard();

  expect(await screen.findByText("目前生效：/home/you/data/backups")).toBeInTheDocument();
  expect(screen.getByText(/來源：預設位置/)).toBeInTheDocument();
});

test("saving sends the typed directory and shows the result", async () => {
  const sent: unknown[] = [];
  server.use(
    http.get("/api/v1/settings/backup", () => HttpResponse.json(DEFAULTS)),
    http.put("/api/v1/settings/backup", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json({
        ...DEFAULTS,
        directory: "/Volumes/Backup/opentrainer",
        effective_directory: "/Volumes/Backup/opentrainer",
        effective_source: "settings",
      });
    }),
  );
  renderCard();

  await userEvent.type(
    await screen.findByLabelText("備份資料夾"),
    "/Volumes/Backup/opentrainer",
  );
  await userEvent.click(screen.getByRole("button", { name: "儲存備份設定" }));

  expect(await screen.findByText("備份設定已儲存")).toBeInTheDocument();
  expect(sent).toEqual([{ directory: "/Volumes/Backup/opentrainer", keep: 8 }]);
  expect(screen.getByText("目前生效：/Volumes/Backup/opentrainer")).toBeInTheDocument();
});

test("a rejected path shows the reason instead of failing silently", async () => {
  server.use(
    http.get("/api/v1/settings/backup", () => HttpResponse.json(DEFAULTS)),
    http.put("/api/v1/settings/backup", () =>
      HttpResponse.json(
        {
          error: {
            code: "backup_directory_parent_missing",
            message: "上層資料夾不存在。外接磁碟沒有掛載時常會這樣——請先確認磁碟已連接。",
          },
        },
        { status: 422 },
      ),
    ),
  );
  renderCard();

  await userEvent.type(await screen.findByLabelText("備份資料夾"), "/Volumes/Gone/x");
  await userEvent.click(screen.getByRole("button", { name: "儲存備份設定" }));

  expect(await screen.findByText(/上層資料夾不存在/)).toBeInTheDocument();
});

test("says so when something outranks this page rather than looking broken", async () => {
  server.use(
    http.get("/api/v1/settings/backup", () =>
      HttpResponse.json({
        ...DEFAULTS,
        directory: "/Volumes/Backup/chosen",
        effective_directory: "/var/backups/forced",
        effective_source: "environment",
      }),
    ),
  );
  renderCard();

  expect(await screen.findByText("這個頁面的設定目前沒有生效")).toBeInTheDocument();
  expect(
    screen.getByText(/環境變數 OPENTRAINER_BACKUP_DIR 的優先順序較高/),
  ).toBeInTheDocument();
});

test("warns when the effective directory does not exist yet", async () => {
  server.use(
    http.get("/api/v1/settings/backup", () =>
      HttpResponse.json({ ...DEFAULTS, effective_directory_exists: false }),
    ),
  );
  renderCard();

  expect(await screen.findByText(/這個資料夾還不存在/)).toBeInTheDocument();
});
