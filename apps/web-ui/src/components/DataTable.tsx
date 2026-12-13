import { ReactNode, useState } from "react";

interface Column<T> {
  header: string;
  render: (row: T) => ReactNode;
}

interface DataTableProps<T> {
  rows: T[];
  columns: Column<T>[];
  emptyText?: string;
}

export function DataTable<T>({ rows, columns, emptyText = "No records found." }: DataTableProps<T>) {
  const [pageSize, setPageSize] = useState(10);
  const [page, setPage] = useState(1);

  const total = rows.length;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = Math.min(page, totalPages);
  const start = (safePage - 1) * pageSize;
  const visible = rows.slice(start, start + pageSize);

  return (
    <>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              {columns.map((c) => (
                <th key={c.header}>{c.header}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 ? (
              <tr>
                <td colSpan={columns.length} style={{ color: "var(--muted)" }}>
                  {emptyText}
                </td>
              </tr>
            ) : (
              visible.map((r, idx) => (
                <tr key={idx}>
                  {columns.map((c) => (
                    <td key={c.header}>{c.render(r)}</td>
                  ))}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {total > 0 && (
        <div className="pagination-bar">
          <div>
            Showing {start + 1}–{Math.min(total, start + pageSize)} of {total} records
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <label>
              Per page:{" "}
              <select
                value={pageSize}
                onChange={(e) => {
                  setPageSize(Number(e.target.value));
                  setPage(1);
                }}
              >
                {[10, 25, 50, 100].map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <button type="button" className="btn btn-secondary" disabled={safePage <= 1} onClick={() => setPage(safePage - 1)}>
              Prev
            </button>
            <span>
              Page {safePage} / {totalPages}
            </span>
            <button type="button" className="btn btn-secondary" disabled={safePage >= totalPages} onClick={() => setPage(safePage + 1)}>
              Next
            </button>
          </div>
        </div>
      )}
    </>
  );
}
