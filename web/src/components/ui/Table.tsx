import type { ReactNode } from "react";
import { TableScroll } from "./TableScroll";

export type TableColumn<T> = {
  key: string;
  header: ReactNode;
  render: (row: T) => ReactNode;
};

export function Table<T extends { id: string | number }>({ columns, rows, caption }: { columns: TableColumn<T>[]; rows: T[]; caption: string }) {
  return (
    <TableScroll>
      <table className="ui-table">
        <caption>{caption}</caption>
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.key} scope="col">
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>{columns.map((column) => <td key={column.key}>{column.render(row)}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}
