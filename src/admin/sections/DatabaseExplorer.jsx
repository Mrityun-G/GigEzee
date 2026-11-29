import React, { useMemo, useState } from 'react';
import { ArrowDown, ArrowUp, Database, KeyRound, Link2, Lock } from 'lucide-react';
import { useDebounced, useResource } from '../hooks';
import { useStaff } from '../context';
import {
  Card, EmptyState, ErrorState, JsonView, LoadingBlock, Modal, Notice, PageHeader, Pagination,
  Refreshing, SearchInput, Select, cx
} from '../ui';
import { bytes, compact, count } from '../format';

const Cell = ({ value }) => {
  if (value === null || value === undefined) return <span className="text-slate-300 text-xs">NULL</span>;
  if (typeof value === 'boolean') return <span className="font-mono text-xs">{String(value)}</span>;
  if (typeof value === 'object' && value.binary) {
    return <span className="text-xs text-slate-500 italic">{`[file, ${bytes(value.bytes)}]`}</span>;
  }
  if (typeof value === 'object') {
    const text = JSON.stringify(value);
    return <span className="font-mono text-xs text-slate-600" title={text}>{text.length > 60 ? `${text.slice(0, 60)}…` : text}</span>;
  }

  const text = String(value);
  return <span title={text.length > 60 ? text : undefined}>{text.length > 60 ? `${text.slice(0, 60)}…` : text}</span>;
};

const TableRows = ({ name }) => {
  const [query, setQuery] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [sort, setSort] = useState({ column: null, direction: 'desc' });
  const [openRow, setOpenRow] = useState(null);
  const q = useDebounced(query, 350);

  const resource = useResource(`/admin/db/tables/${encodeURIComponent(name)}`, {
    q, page, page_size: pageSize, sort: sort.column, direction: sort.direction
  });

  const toggleSort = (column) => {
    setPage(1);
    setSort((previous) => ({
      column,
      direction: previous.column === column && previous.direction === 'desc' ? 'asc' : 'desc'
    }));
  };

  if (resource.loading) return <LoadingBlock label={`Opening ${name}…`} />;
  if (resource.error && !resource.data) return <ErrorState error={resource.error} onRetry={resource.reload} />;

  const data = resource.data;

  return (
    <Card
      title={<span className="font-mono">{data.table}</span>}
      subtitle={`${data.note ? `${data.note} · ` : ''}${count(data.total)} row${data.total === 1 ? '' : 's'}${q ? ` matching "${q}"` : ''}`}
      actions={(
        <>
          <SearchInput value={query} onChange={(value) => { setQuery(value); setPage(1); }} placeholder="Search text and IDs" className="w-60" />
          <Select value={pageSize} onChange={(event) => { setPageSize(Number(event.target.value)); setPage(1); }} className="w-auto">
            {[25, 50, 100].map((size) => <option key={size} value={size}>{`${size} rows`}</option>)}
          </Select>
        </>
      )}
    >
      <Refreshing active={resource.refreshing}>
        {data.items.length ? (
          <div className="overflow-x-auto admin-scroll -mx-5 px-5">
            <table className="text-sm border-collapse min-w-full">
              <thead>
                <tr className="border-b border-slate-200">
                  {data.columns.map((column) => (
                    <th key={column.name} scope="col" className="py-2 pr-4 text-left align-bottom whitespace-nowrap">
                      <button
                        type="button"
                        disabled={column.binary}
                        onClick={() => toggleSort(column.name)}
                        className="group inline-flex items-center gap-1 text-[11px] font-bold text-slate-600 hover:text-[#0b1c30] disabled:cursor-default"
                      >
                        {column.primary_key && <KeyRound size={11} className="text-[#eda100]" aria-label="Primary key" />}
                        {column.references && <Link2 size={11} className="text-[#2a78d6]" aria-label={`Links to ${column.references}`} />}
                        {column.masked && <Lock size={11} className="text-slate-400" aria-label="Hidden" />}
                        <span className="font-mono">{column.name}</span>
                        {data.sort === column.name && (data.direction === 'asc'
                          ? <ArrowUp size={11} aria-label="sorted ascending" /> : <ArrowDown size={11} aria-label="sorted descending" />)}
                      </button>
                      <span className="block text-[10px] font-normal text-slate-400 font-mono" title={column.references ? `→ ${column.references}` : undefined}>
                        {column.type.toLowerCase()}
                      </span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.items.map((row, index) => (
                  <tr
                    key={index}
                    tabIndex={0}
                    onClick={() => setOpenRow(row)}
                    onKeyDown={(event) => event.key === 'Enter' && setOpenRow(row)}
                    className="border-b border-slate-100 hover:bg-slate-50 cursor-pointer focus-visible:outline-none focus-visible:bg-[#fff6ef]"
                  >
                    {data.columns.map((column) => (
                      <td key={column.name} className="py-1.5 pr-4 whitespace-nowrap max-w-[320px] overflow-hidden text-ellipsis">
                        <Cell value={row[column.name]} />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <EmptyState title={q ? `No rows match "${q}".` : 'This table is empty.'} />}

        <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={setPage} />
      </Refreshing>

      <Modal open={Boolean(openRow)} onClose={() => setOpenRow(null)} title={`A row from ${data.table}`} width={640}>
        {openRow && (
          <dl className="space-y-2.5">
            {data.columns.map((column) => (
              <div key={column.name} className="grid grid-cols-[minmax(0,180px)_1fr] gap-3">
                <dt className="font-mono text-xs text-slate-500 break-all">{column.name}</dt>
                <dd className="text-sm break-all">
                  {openRow[column.name] !== null && typeof openRow[column.name] === 'object' && !openRow[column.name].binary
                    ? <JsonView value={openRow[column.name]} />
                    : <Cell value={openRow[column.name]} />}
                </dd>
              </div>
            ))}
          </dl>
        )}
      </Modal>
    </Card>
  );
};

export default function DatabaseExplorer({ section }) {
  const { can } = useStaff();
  const allowed = can('database');
  const tables = useResource('/admin/db/tables', null, { enabled: allowed });
  const [selected, setSelected] = useState(null);
  const [filter, setFilter] = useState('');

  const items = tables.data?.items || [];
  const shown = useMemo(
    () => items.filter((table) => table.name.includes(filter.trim().toLowerCase())),
    [items, filter]
  );
  const current = selected || (items.find((table) => table.name === 'users') || items[0])?.name;

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Every table in GigEzee's Supabase database, read-only. Files show only their size, and safety PINs and bank numbers stay hidden. Each table you open is recorded in the audit trail."
      />

      {!allowed ? (
        <Notice tone="neutral" title="Your role can't browse the raw tables">
          Owners and admins can. Everything here is also shown, in plain words, in the other sections.
        </Notice>
      ) : tables.loading ? <LoadingBlock /> : tables.error && !tables.data ? <ErrorState error={tables.error} onRetry={tables.reload} /> : (
        <div className="grid lg:grid-cols-[280px_minmax(0,1fr)] gap-4 items-start">
          <Card title="Tables" subtitle={`${items.length} tables · ${compact(items.reduce((sum, table) => sum + table.rows, 0))} rows`}>
            <SearchInput value={filter} onChange={setFilter} placeholder="Find a table" className="mb-3" />
            <ul className="space-y-0.5 max-h-[70vh] overflow-y-auto admin-scroll -mx-2">
              {shown.map((table) => (
                <li key={table.name}>
                  <button
                    type="button"
                    onClick={() => setSelected(table.name)}
                    aria-current={current === table.name ? 'true' : undefined}
                    className={cx(
                      'w-full flex items-center gap-2 px-2 py-1.5 rounded-[10px] text-left',
                      current === table.name ? 'bg-[#1b2a5e] text-white' : 'hover:bg-slate-100 text-[#0b1c30]'
                    )}
                    title={table.note || undefined}
                  >
                    <Database size={13} aria-hidden="true" className={current === table.name ? 'text-white/70' : 'text-slate-400'} />
                    <span className="flex-1 font-mono text-xs truncate">{table.name}</span>
                    <span className={cx('text-[11px] tabular', current === table.name ? 'text-white/80' : 'text-slate-500')}>{compact(table.rows)}</span>
                  </button>
                </li>
              ))}
            </ul>
          </Card>

          {current ? <TableRows key={current} name={current} /> : <EmptyState title="No tables found." />}
        </div>
      )}
    </>
  );
}
