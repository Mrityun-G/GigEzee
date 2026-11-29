import React, { useMemo, useState } from 'react';
import { ChartColumn, Table2 } from 'lucide-react';
import { Card, DataTable, EmptyState, cx } from './ui';
import { compact, dayLabel } from './format';
import { useWidth } from './hooks';

// Charts follow the dataviz rules this dashboard was built with:
// - categorical colours in a fixed order (validated palette, see admin.css),
//   one hue for a single series, never more than three series per chart
// - 2px lines, bars at most 24px thick with a 4px rounded data end, a 2px
//   white gap between touching marks, hairline solid gridlines
// - one y-axis per chart (two measures => two charts)
// - a legend whenever there are two or more series, direct end labels when
//   they don't collide, values in text colours (never the series colour)
// - hover / keyboard tooltip on every plot, and a table view of the same data

export const SERIES = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)'];

// Parts of a whole (segmented bars) can run past three: slots 4-6 of the
// palette, then the de-emphasis grey for "other" / "not recorded"
export const PART_COLORS = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300'];
export const MUTED_PART = '#c3c2b7';

const AXIS_TEXT = '#898781';
const GRID = '#e1e0d9';
const BASELINE = '#c3c2b7';

const niceStep = (raw) => {
  const exponent = Math.floor(Math.log10(raw));
  const fraction = raw / 10 ** exponent;
  const nice = fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 2.5 ? 2.5 : fraction <= 5 ? 5 : 10;
  return nice * 10 ** exponent;
};

export const niceTicks = (max, count = 4, integers = false) => {
  if (!max || max <= 0) return [0, integers ? 1 : 1];

  let step = niceStep(max / count);

  if (integers) step = Math.max(1, Math.round(step));

  const top = Math.ceil(max / step) * step;
  const ticks = [];

  for (let value = 0; value <= top + step / 2; value += step) {
    ticks.push(Math.round(value * 100) / 100);
  }

  return ticks;
};

const xTickIndexes = (length, wanted = 6) => {
  if (length <= wanted) return [...Array(length).keys()];

  const step = (length - 1) / (wanted - 1);
  return [...new Set([...Array(wanted).keys()].map((i) => Math.round(i * step)))];
};

// ---------------------------------------------------------------------------
// The card every chart sits in, with its table view
// ---------------------------------------------------------------------------

export const ChartCard = ({ title, subtitle, table, children, actions, className }) => {
  const [asTable, setAsTable] = useState(false);

  return (
    <Card
      title={title}
      subtitle={subtitle}
      className={className}
      actions={(
        <>
          {actions}
          {table && (
            <button
              type="button"
              aria-pressed={asTable}
              onClick={() => setAsTable((value) => !value)}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-[#0b1c30] px-2 py-1 rounded-[10px] hover:bg-slate-100"
            >
              {asTable ? <ChartColumn size={14} aria-hidden="true" /> : <Table2 size={14} aria-hidden="true" />}
              {asTable ? 'Chart' : 'Table'}
            </button>
          )}
        </>
      )}
    >
      {asTable && table ? (
        <div className="max-h-80 overflow-y-auto admin-scroll">
          <DataTable columns={table.columns} rows={table.rows} rowKey={table.rowKey || ((row) => JSON.stringify(row))} dense />
        </div>
      ) : children}
    </Card>
  );
};

export const Legend = ({ series, kind = 'line' }) => (
  <ul className="flex flex-wrap gap-x-4 gap-y-1 mb-2 text-xs text-slate-600">
    {series.map((item, index) => (
      <li key={item.key} className="inline-flex items-center gap-1.5">
        {kind === 'line' ? (
          <span className="inline-block w-4 h-0.5 rounded-full" style={{ background: item.color || SERIES[index] }} aria-hidden="true" />
        ) : (
          <span className="inline-block w-2.5 h-2.5 rounded-[3px]" style={{ background: item.color || SERIES[index] }} aria-hidden="true" />
        )}
        {item.label}
      </li>
    ))}
  </ul>
);

const Tooltip = ({ left, title, rows, containerWidth }) => {
  const width = 190;
  const x = Math.min(Math.max(left - width / 2, 0), Math.max(containerWidth - width, 0));

  return (
    <div
      className="pointer-events-none absolute top-0 z-10 rounded-[12px] bg-white border border-slate-200 shadow-lg px-3 py-2 text-xs"
      style={{ left: x, width }}
      role="status"
    >
      <p className="text-slate-500 font-semibold mb-1">{title}</p>
      {rows.map((row) => (
        <div key={row.label} className="flex items-center gap-2 py-0.5">
          {row.color && <span className="inline-block w-3 h-0.5 rounded-full shrink-0" style={{ background: row.color }} aria-hidden="true" />}
          <span className="font-bold text-[#0b1c30] tabular">{row.value}</span>
          <span className="text-slate-500 truncate">{row.label}</span>
        </div>
      ))}
    </div>
  );
};

// ---------------------------------------------------------------------------
// Line chart (trend over time). One series gets a soft area wash.
// ---------------------------------------------------------------------------

export const LineChart = ({
  data, xKey = 'date', series, height = 230, valueFormat = compact, axisFormat = compact,
  xFormat = dayLabel, integers = false, label
}) => {
  const [ref, width] = useWidth();
  const [hover, setHover] = useState(null);

  const colored = series.map((item, index) => ({ ...item, color: item.color || SERIES[index] }));
  const showEndLabels = colored.length <= 4;

  // Leave room on the right for the longest end label (value + name),
  // so labels are never clipped by the edge of the chart
  const lastRow = data[data.length - 1] || {};
  const longestLabel = Math.max(0, ...colored.map((item) => (
    `${valueFormat(lastRow[item.key])}${colored.length >= 2 ? ` ${item.label}` : ''}`.length
  )));
  const endRoom = Math.min(Math.max(longestLabel * 6.4 + 18, 48), 190);
  const margin = { top: 14, right: showEndLabels ? endRoom : 16, bottom: 26, left: 54 };
  const plotWidth = Math.max(width - margin.left - margin.right, 10);
  const plotHeight = height - margin.top - margin.bottom;

  const max = Math.max(0, ...data.flatMap((row) => colored.map((item) => Number(row[item.key]) || 0)));
  const ticks = niceTicks(max, 4, integers);
  const top = ticks[ticks.length - 1] || 1;

  const x = (index) => margin.left + (data.length <= 1 ? plotWidth / 2 : (index * plotWidth) / (data.length - 1));
  const y = (value) => margin.top + plotHeight - ((Number(value) || 0) / top) * plotHeight;
  const baseline = margin.top + plotHeight;

  const last = data.length - 1;

  // End labels only when they sit clear of each other; otherwise the
  // legend and tooltip carry identity (no nudging labels off their lines)
  const ends = colored.map((item) => ({ ...item, y: y(data[last]?.[item.key]) })).sort((a, b) => a.y - b.y);
  const endsClear = ends.every((item, index) => index === 0 || item.y - ends[index - 1].y >= 26);

  const pointerIndex = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    const px = event.clientX - box.left - margin.left;
    const index = Math.round((px / plotWidth) * (data.length - 1));
    return Math.min(Math.max(index, 0), last);
  };

  if (!data.length) return <EmptyState title="No data for this period." />;

  return (
    <div>
      {colored.length >= 2 && <Legend series={colored} />}
      <div ref={ref} className="relative" style={{ height }}>
        {width > 0 && (
          <svg
            width={width}
            height={height}
            role="img"
            aria-label={label || colored.map((item) => item.label).join(' and ')}
            tabIndex={0}
            className="block focus:outline-none focus-visible:ring-2 focus-visible:ring-[#ff6a00]/50 rounded-[10px]"
            onPointerMove={(event) => setHover(pointerIndex(event))}
            onPointerLeave={() => setHover(null)}
            onFocus={() => setHover(last)}
            onBlur={() => setHover(null)}
            onKeyDown={(event) => {
              if (event.key === 'ArrowLeft') setHover((value) => Math.max((value ?? last) - 1, 0));
              if (event.key === 'ArrowRight') setHover((value) => Math.min((value ?? last) + 1, last));
            }}
          >
            {ticks.map((tick) => (
              <g key={tick}>
                <line x1={margin.left} x2={margin.left + plotWidth} y1={y(tick)} y2={y(tick)}
                  stroke={tick === 0 ? BASELINE : GRID} strokeWidth="1" shapeRendering="crispEdges" />
                <text x={margin.left - 8} y={y(tick)} dy="0.32em" textAnchor="end" fontSize="11" fill={AXIS_TEXT} className="tabular">
                  {axisFormat(tick)}
                </text>
              </g>
            ))}

            {xTickIndexes(data.length).map((index) => (
              <text key={index} x={x(index)} y={height - 6} textAnchor="middle" fontSize="11" fill={AXIS_TEXT}>
                {xFormat(data[index][xKey])}
              </text>
            ))}

            {colored.length === 1 && data.length > 1 && (
              <path
                d={`${data.map((row, index) => `${index ? 'L' : 'M'}${x(index)},${y(row[colored[0].key])}`).join('')}L${x(last)},${baseline}L${x(0)},${baseline}Z`}
                fill={colored[0].color}
                opacity="0.1"
              />
            )}

            {colored.map((item) => (
              <path
                key={item.key}
                d={data.map((row, index) => `${index ? 'L' : 'M'}${x(index)},${y(row[item.key])}`).join('')}
                fill="none"
                stroke={item.color}
                strokeWidth="2"
                strokeLinejoin="round"
                strokeLinecap="round"
              />
            ))}

            {/* End markers, ringed in the surface colour */}
            {colored.map((item) => (
              <circle key={item.key} cx={x(last)} cy={y(data[last][item.key])} r="4" fill={item.color} stroke="#ffffff" strokeWidth="2" />
            ))}

            {showEndLabels && endsClear && ends.map((item) => (
              <text key={item.key} x={x(last) + 10} y={item.y} dy="0.32em" fontSize="11">
                <tspan fill="#0b1c30" fontWeight="700">{valueFormat(data[last][item.key])}</tspan>
                {colored.length >= 2 && <tspan fill="#52514e">{` ${item.label}`}</tspan>}
              </text>
            ))}

            {hover !== null && (
              <g pointerEvents="none">
                <line x1={x(hover)} x2={x(hover)} y1={margin.top} y2={baseline} stroke={BASELINE} strokeWidth="1" />
                {colored.map((item) => (
                  <circle key={item.key} cx={x(hover)} cy={y(data[hover][item.key])} r="4.5" fill={item.color} stroke="#ffffff" strokeWidth="2" />
                ))}
              </g>
            )}
          </svg>
        )}

        {hover !== null && width > 0 && (
          <Tooltip
            left={x(hover)}
            containerWidth={width}
            title={xFormat(data[hover][xKey])}
            rows={colored.map((item) => ({ label: item.label, value: valueFormat(data[hover][item.key]), color: item.color }))}
          />
        )}
      </div>
    </div>
  );
};

// ---------------------------------------------------------------------------
// Stacked columns (parts of each day's total)
// ---------------------------------------------------------------------------

const roundedTop = (x, y, w, h, r) => {
  const radius = Math.min(r, w / 2, h);
  return `M${x},${y + h}V${y + radius}Q${x},${y} ${x + radius},${y}H${x + w - radius}Q${x + w},${y} ${x + w},${y + radius}V${y + h}Z`;
};

export const StackedColumns = ({
  data, xKey = 'date', series, height = 240, valueFormat = compact, axisFormat = compact, xFormat = dayLabel, label
}) => {
  const [ref, width] = useWidth();
  const [hover, setHover] = useState(null);

  const colored = series.map((item, index) => ({ ...item, color: item.color || SERIES[index] }));
  const margin = { top: 14, right: 12, bottom: 26, left: 54 };
  const plotWidth = Math.max(width - margin.left - margin.right, 10);
  const plotHeight = height - margin.top - margin.bottom;

  const totals = data.map((row) => colored.reduce((sum, item) => sum + (Number(row[item.key]) || 0), 0));
  const ticks = niceTicks(Math.max(0, ...totals));
  const top = ticks[ticks.length - 1] || 1;

  const band = plotWidth / Math.max(data.length, 1);
  const barWidth = Math.max(Math.min(24, band * 0.62), 2);
  const y = (value) => margin.top + plotHeight - (value / top) * plotHeight;
  const baseline = margin.top + plotHeight;
  const gap = 2;

  if (!data.length) return <EmptyState title="No data for this period." />;

  return (
    <div>
      {colored.length >= 2 && <Legend series={colored} kind="rect" />}
      <div ref={ref} className="relative" style={{ height }}>
        {width > 0 && (
          <svg width={width} height={height} role="img" aria-label={label || colored.map((item) => item.label).join(' and ')} className="block">
            {ticks.map((tick) => (
              <g key={tick}>
                <line x1={margin.left} x2={margin.left + plotWidth} y1={y(tick)} y2={y(tick)}
                  stroke={tick === 0 ? BASELINE : GRID} strokeWidth="1" shapeRendering="crispEdges" />
                <text x={margin.left - 8} y={y(tick)} dy="0.32em" textAnchor="end" fontSize="11" fill={AXIS_TEXT}>
                  {axisFormat(tick)}
                </text>
              </g>
            ))}

            {xTickIndexes(data.length).map((index) => (
              <text key={index} x={margin.left + band * (index + 0.5)} y={height - 6} textAnchor="middle" fontSize="11" fill={AXIS_TEXT}>
                {xFormat(data[index][xKey])}
              </text>
            ))}

            {data.map((row, index) => {
              const left = margin.left + band * (index + 0.5) - barWidth / 2;
              let cursor = baseline;
              const segments = colored
                .map((item) => ({ item, value: Number(row[item.key]) || 0 }))
                .filter((segment) => segment.value > 0);

              return (
                <g
                  key={row[xKey]}
                  opacity={hover === null || hover === index ? 1 : 0.55}
                  tabIndex={0}
                  role="img"
                  aria-label={`${xFormat(row[xKey])}: ${colored.map((item) => `${item.label} ${valueFormat(row[item.key])}`).join(', ')}`}
                  onPointerEnter={() => setHover(index)}
                  onPointerLeave={() => setHover(null)}
                  onFocus={() => setHover(index)}
                  onBlur={() => setHover(null)}
                  className="focus:outline-none"
                >
                  {/* Hit area: the whole band, not just the painted bar */}
                  <rect x={margin.left + band * index} y={margin.top} width={band} height={plotHeight} fill="transparent" />
                  {segments.map((segment, position) => {
                    // Each segment above the first leaves a 2px surface gap
                    // under itself, so touching parts read as separate
                    const fullHeight = (segment.value / top) * plotHeight;
                    const segmentHeight = Math.max(fullHeight - (position > 0 ? gap : 0), 0.5);
                    const yTop = cursor - fullHeight;
                    const isTop = position === segments.length - 1;
                    cursor -= fullHeight;

                    return isTop ? (
                      <path key={segment.item.key} d={roundedTop(left, yTop, barWidth, segmentHeight, 4)} fill={segment.item.color} />
                    ) : (
                      <rect key={segment.item.key} x={left} y={yTop} width={barWidth}
                        height={segmentHeight} fill={segment.item.color} />
                    );
                  })}
                </g>
              );
            })}
          </svg>
        )}

        {hover !== null && width > 0 && (
          <Tooltip
            left={margin.left + band * (hover + 0.5)}
            containerWidth={width}
            title={xFormat(data[hover][xKey])}
            rows={[
              ...colored.map((item) => ({ label: item.label, value: valueFormat(data[hover][item.key]), color: item.color })),
              ...(colored.length > 1 ? [{ label: 'Total', value: valueFormat(totals[hover]) }] : [])
            ]}
          />
        )}
      </div>
    </div>
  );
};

// ---------------------------------------------------------------------------
// Ranked horizontal bars (compare parts; one hue)
// ---------------------------------------------------------------------------

export const BarList = ({ items, valueFormat = compact, empty = 'Nothing yet.', onSelect, detail }) => {
  const max = Math.max(0, ...items.map((item) => Number(item.value) || 0));

  if (!items.length) return <EmptyState title={empty} />;

  return (
    <ul className="space-y-2.5">
      {items.map((item) => {
        const share = max ? (Number(item.value) || 0) / max : 0;
        const Row = onSelect ? 'button' : 'div';

        return (
          <li key={item.key ?? item.label}>
            <Row
              type={onSelect ? 'button' : undefined}
              onClick={onSelect ? () => onSelect(item) : undefined}
              title={detail ? detail(item) : undefined}
              className={cx(
                'w-full grid grid-cols-[minmax(0,40%)_1fr] items-center gap-3 text-left rounded-[10px]',
                onSelect && 'hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#ff6a00]/50'
              )}
            >
              <span className="text-sm text-[#0b1c30] truncate">{item.label}</span>
              <span className="flex items-center gap-2 min-w-0">
                <span className="flex-1 min-w-0">
                  <span
                    className="block h-2.5 rounded-r-[4px]"
                    style={{ width: `${Math.max(share * 100, item.value ? 1.5 : 0)}%`, background: item.color || SERIES[0] }}
                  />
                </span>
                <span className="text-xs font-semibold text-slate-700 tabular whitespace-nowrap w-20 text-right">
                  {valueFormat(item.value)}
                </span>
              </span>
            </Row>
          </li>
        );
      })}
    </ul>
  );
};

// ---------------------------------------------------------------------------
// Thin segmented bar + the list that carries the figures
// ---------------------------------------------------------------------------

export const SegmentBar = ({ parts, valueFormat = compact, empty = 'Nothing yet.' }) => {
  const total = parts.reduce((sum, part) => sum + (Number(part.value) || 0), 0);
  const colored = useMemo(
    () => parts.map((part, index) => ({ ...part, color: part.color || PART_COLORS[index] || MUTED_PART })),
    [parts]
  );

  if (!total) return <EmptyState title={empty} />;

  return (
    <div>
      <div className="flex h-2 w-full overflow-hidden rounded-full gap-[2px] bg-white" role="img"
        aria-label={colored.map((part) => `${part.label} ${Math.round(((part.value || 0) / total) * 100)}%`).join(', ')}>
        {colored.filter((part) => part.value > 0).map((part) => (
          <span
            key={part.key ?? part.label}
            title={`${part.label}: ${valueFormat(part.value)} (${Math.round((part.value / total) * 100)}%)`}
            style={{ width: `${(part.value / total) * 100}%`, background: part.color }}
          />
        ))}
      </div>
      <ul className="mt-3 space-y-1.5">
        {colored.map((part) => (
          <li key={part.key ?? part.label} className="flex items-center gap-2 text-sm">
            <span className="w-2.5 h-2.5 rounded-[3px] shrink-0" style={{ background: part.color }} aria-hidden="true" />
            <span className="flex-1 min-w-0 truncate text-[#0b1c30]">{part.label}</span>
            <span className="font-semibold tabular text-[#0b1c30]">{valueFormat(part.value)}</span>
            <span className="w-11 text-right text-xs text-slate-500 tabular">
              {`${Math.round(((part.value || 0) / total) * 100)}%`}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
};
