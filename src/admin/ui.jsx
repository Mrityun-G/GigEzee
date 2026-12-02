import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import clsx from 'clsx';
import {
  ArrowLeft, Check, ChevronLeft, ChevronRight, Circle, CircleAlert, CircleCheck,
  CircleDot, Clock, Copy, Inbox, LoaderCircle, Lock, RefreshCw, Search, TriangleAlert, X
} from 'lucide-react';

export const cx = clsx;

// ---------------------------------------------------------------------------
// Layout
// ---------------------------------------------------------------------------

export const Card = ({ title, subtitle, actions, children, className, bodyClassName, id }) => (
  <section
    id={id}
    className={cx(
      'bg-white border border-slate-200/80 rounded-2xl shadow-[0_1px_2px_rgba(15,23,42,0.04)] print-area',
      className
    )}
  >
    {(title || actions) && (
      <header className="flex flex-wrap items-start justify-between gap-3 px-5 pt-4">
        <div className="min-w-0">
          {title && <h2 className="text-[15px] font-bold text-[#0b1c30]">{title}</h2>}
          {subtitle && <p className="text-xs text-slate-500 mt-0.5">{subtitle}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2 no-print">{actions}</div>}
      </header>
    )}
    <div className={cx('px-5 pb-5', title || actions ? 'pt-3' : 'pt-5', bodyClassName)}>{children}</div>
  </section>
);

export const PageHeader = ({ number, title, description, actions }) => (
  <div className="flex flex-wrap items-end justify-between gap-4 mb-5">
    <div className="min-w-0">
      {number && (
        <p className="text-[11px] font-bold tracking-[0.16em] text-[#a14000] uppercase">Section {number}</p>
      )}
      <h1 className="text-2xl font-extrabold tracking-tight text-[#0b1c30]">{title}</h1>
      {description && <p className="text-sm text-slate-500 mt-1 max-w-3xl">{description}</p>}
    </div>
    {actions && <div className="flex flex-wrap items-center gap-2 no-print">{actions}</div>}
  </div>
);

export const Grid = ({ children, className }) => (
  <div className={cx('grid gap-4', className)}>{children}</div>
);

/** Holds the previous render dimmed while new data loads (no flashing). */
export const Refreshing = ({ active, children, className }) => (
  <div className={cx('transition-opacity duration-200', active && 'opacity-60', className)} aria-busy={active || undefined}>
    {children}
  </div>
);

// ---------------------------------------------------------------------------
// Figures
// ---------------------------------------------------------------------------

export const HeroFigure = ({ label, value, sub }) => (
  <div>
    <p className="text-sm font-semibold text-slate-600">{label}</p>
    <p className="text-5xl font-extrabold tracking-tight text-[#0b1c30] mt-1 leading-none">{value}</p>
    {sub && <p className="text-sm text-slate-500 mt-2">{sub}</p>}
  </div>
);

export const StatTile = ({ label, value, sub, icon: Icon, onClick, tone, loading }) => {
  const Tag = onClick ? 'button' : 'div';

  return (
    <Tag
      type={onClick ? 'button' : undefined}
      onClick={onClick}
      className={cx(
        'text-left bg-white border border-slate-200/80 rounded-2xl px-4 py-3.5 shadow-[0_1px_2px_rgba(15,23,42,0.04)] min-w-0',
        onClick && 'hover:border-slate-300 hover:shadow-sm transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#ff6a00]/60'
      )}
    >
      <div className="flex items-center gap-2 text-slate-500">
        {Icon && <Icon size={15} aria-hidden="true" />}
        <p className="text-xs font-semibold leading-tight line-clamp-2">{label}</p>
      </div>
      <p className={cx(
        'text-[26px] font-extrabold tracking-tight mt-1 leading-tight truncate',
        tone === 'critical' ? 'text-[#a12424]' : tone === 'serious' ? 'text-[#9a3a12]' : 'text-[#0b1c30]'
      )}>
        {loading ? <span className="inline-block w-16 h-7 rounded-md bg-slate-100 animate-pulse align-middle" /> : value}
      </p>
      {sub && <p className="text-xs text-slate-500 mt-0.5 leading-snug">{sub}</p>}
    </Tag>
  );
};

// ---------------------------------------------------------------------------
// Status badges: colour always comes with an icon and words
// ---------------------------------------------------------------------------

const TONES = {
  good: { className: 'bg-[#e8f6e8] text-[#0b5e0b]', icon: CircleCheck, iconClass: 'text-[#0ca30c]' },
  warning: { className: 'bg-[#fff4db] text-[#7a5000]', icon: Clock, iconClass: 'text-[#c98500]' },
  serious: { className: 'bg-[#fdebe3] text-[#8f3510]', icon: TriangleAlert, iconClass: 'text-[#ec835a]' },
  critical: { className: 'bg-[#fdecec] text-[#9b2020]', icon: CircleAlert, iconClass: 'text-[#d03b3b]' },
  info: { className: 'bg-[#e8f0fb] text-[#184f95]', icon: CircleDot, iconClass: 'text-[#2a78d6]' },
  neutral: { className: 'bg-slate-100 text-slate-700', icon: Circle, iconClass: 'text-slate-400' },
  brand: { className: 'bg-[#fff1e6] text-[#8a3700]', icon: CircleDot, iconClass: 'text-[#ff6a00]' }
};

export const Badge = ({ tone = 'neutral', icon, children, className, title }) => {
  const style = TONES[tone] || TONES.neutral;
  const Icon = icon === null ? null : icon || style.icon;

  return (
    <span
      title={title}
      className={cx(
        'inline-flex items-center gap-1 rounded-full pl-1.5 pr-2 py-0.5 text-[11px] font-semibold whitespace-nowrap',
        style.className,
        className
      )}
    >
      {Icon && <Icon size={12} className={style.iconClass} aria-hidden="true" />}
      {children}
    </span>
  );
};

/** A status badge from one of the format.js status tables. */
export const StatusBadge = ({ value, table }) => {
  if (!value) return <span className="text-slate-400">—</span>;
  const { label, tone } = table(value);
  return <Badge tone={tone}>{label}</Badge>;
};

// ---------------------------------------------------------------------------
// Controls
// ---------------------------------------------------------------------------

const BUTTONS = {
  primary: 'bg-[#1b2a5e] text-white hover:bg-[#0b1c30] border border-transparent',
  secondary: 'bg-white text-[#0b1c30] border border-slate-300 hover:bg-slate-50',
  ghost: 'bg-transparent text-[#1b2a5e] hover:bg-slate-100 border border-transparent',
  danger: 'bg-[#b42318] text-white hover:bg-[#912018] border border-transparent',
  good: 'bg-[#0b6b3a] text-white hover:bg-[#09552e] border border-transparent'
};

export const Button = ({
  variant = 'secondary', size = 'md', icon: Icon, loading, disabled, children, className, type = 'button', ...rest
}) => (
  <button
    type={type}
    disabled={disabled || loading}
    className={cx(
      'inline-flex items-center justify-center gap-1.5 rounded-[12px] font-semibold transition whitespace-nowrap',
      'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#ff6a00]/60 disabled:opacity-50 disabled:cursor-not-allowed',
      size === 'sm' ? 'text-xs px-2.5 py-1.5' : 'text-sm px-3.5 py-2',
      BUTTONS[variant],
      className
    )}
    {...rest}
  >
    {loading ? <LoaderCircle size={size === 'sm' ? 13 : 15} className="animate-spin" aria-hidden="true" />
      : Icon && <Icon size={size === 'sm' ? 13 : 15} aria-hidden="true" />}
    {children}
  </button>
);

export const IconButton = ({ icon: Icon, label, onClick, className, disabled }) => (
  <button
    type="button"
    aria-label={label}
    title={label}
    onClick={onClick}
    disabled={disabled}
    className={cx(
      'inline-flex items-center justify-center w-9 h-9 rounded-[12px] text-slate-600 hover:bg-slate-100 hover:text-[#0b1c30]',
      'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#ff6a00]/60 disabled:opacity-40',
      className
    )}
  >
    <Icon size={17} aria-hidden="true" />
  </button>
);

const fieldClass =
  'rounded-[12px] border border-slate-300 bg-white px-3 py-2 text-sm text-[#0b1c30] placeholder:text-slate-400 ' +
  'focus:outline-none focus:ring-2 focus:ring-[#ff6a00]/40 focus:border-[#ff6a00]/60 disabled:bg-slate-50';

// Full width unless the caller sets a width (two width classes would fight,
// and Tailwind's order, not the caller, would decide which one wins)
const widthOf = (className) => (/(^|\s)w-/.test(className || '') ? '' : 'w-full');

export const Input = React.forwardRef(({ className, ...rest }, ref) => (
  <input ref={ref} className={cx(fieldClass, widthOf(className), className)} {...rest} />
));

export const Textarea = ({ className, ...rest }) => (
  <textarea className={cx(fieldClass, widthOf(className), 'min-h-[84px]', className)} {...rest} />
);

export const Select = ({ className, children, ...rest }) => (
  <select className={cx(fieldClass, widthOf(className), 'pr-8 cursor-pointer', className)} {...rest}>{children}</select>
);

export const Field = ({ label, hint, children, className }) => (
  <label className={cx('block', className)}>
    <span className="block text-xs font-semibold text-slate-600 mb-1">{label}</span>
    {children}
    {hint && <span className="block text-[11px] text-slate-500 mt-1">{hint}</span>}
  </label>
);

export const SearchInput = ({ value, onChange, placeholder = 'Search', className, label = 'Search' }) => (
  <label className={cx('relative block', className)}>
    <span className="sr-only">{label}</span>
    <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden="true" />
    <input
      type="search"
      value={value}
      onChange={(event) => onChange(event.target.value)}
      placeholder={placeholder}
      className={cx(fieldClass, 'w-full pl-9')}
    />
  </label>
);

/** One row of choices, e.g. 7 / 30 / 90 days. */
export const Segmented = ({ options, value, onChange, label }) => (
  <div role="radiogroup" aria-label={label} className="inline-flex rounded-[12px] border border-slate-300 bg-white p-0.5">
    {options.map((option) => (
      <button
        key={option.value}
        type="button"
        role="radio"
        aria-checked={value === option.value}
        onClick={() => onChange(option.value)}
        className={cx(
          'px-3 py-1.5 text-xs font-semibold rounded-[10px] transition',
          value === option.value ? 'bg-[#1b2a5e] text-white' : 'text-slate-600 hover:bg-slate-100'
        )}
      >
        {option.label}
      </button>
    ))}
  </div>
);

export const Tabs = ({ tabs, value, onChange }) => (
  <div role="tablist" className="flex gap-1 border-b border-slate-200 mb-4 overflow-x-auto admin-scroll">
    {tabs.map((tab) => (
      <button
        key={tab.value}
        type="button"
        role="tab"
        aria-selected={value === tab.value}
        onClick={() => onChange(tab.value)}
        className={cx(
          'px-3 py-2 text-sm font-semibold border-b-2 -mb-px whitespace-nowrap transition',
          value === tab.value
            ? 'border-[#ff6a00] text-[#0b1c30]'
            : 'border-transparent text-slate-500 hover:text-[#0b1c30]'
        )}
      >
        {tab.label}
        {tab.count !== undefined && tab.count !== null && (
          <span className="ml-1.5 text-[11px] font-bold text-slate-500 tabular">{tab.count}</span>
        )}
      </button>
    ))}
  </div>
);

/** A filter chip with an optional count. */
export const Chip = ({ active, onClick, children, count }) => (
  <button
    type="button"
    aria-pressed={active}
    onClick={onClick}
    className={cx(
      'inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold transition',
      active ? 'bg-[#1b2a5e] text-white border-[#1b2a5e]' : 'bg-white text-slate-700 border-slate-300 hover:bg-slate-50'
    )}
  >
    {active && <Check size={12} aria-hidden="true" />}
    {children}
    {count !== undefined && count !== null && (
      <span className={cx('tabular', active ? 'text-white/80' : 'text-slate-500')}>{count}</span>
    )}
  </button>
);

export const FilterRow = ({ children }) => (
  <div className="flex flex-wrap items-center gap-2 mb-4 no-print">{children}</div>
);

// ---------------------------------------------------------------------------
// Tables
// ---------------------------------------------------------------------------

/**
 * columns: [{ key, header, render(row), align: 'right', className }]
 * Rows are keyboard-focusable when onRowClick is given.
 */
export const DataTable = ({ columns, rows, onRowClick, rowKey = 'id', empty = 'Nothing to show yet.', dense, caption }) => {
  if (!rows?.length) {
    return <EmptyState title={empty} />;
  }

  return (
    <div className="overflow-x-auto admin-scroll -mx-5 px-5">
      <table className="w-full text-sm border-collapse">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead>
          <tr className="border-b border-slate-200">
            {columns.map((column) => (
              <th
                key={column.key}
                scope="col"
                className={cx(
                  'py-2 pr-4 text-[11px] font-bold uppercase tracking-wide text-slate-500 whitespace-nowrap',
                  column.align === 'right' ? 'text-right' : 'text-left',
                  column.className
                )}
              >
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr
              key={(typeof rowKey === 'function' ? rowKey(row) : row[rowKey]) ?? index}
              onClick={onRowClick ? () => onRowClick(row) : undefined}
              onKeyDown={onRowClick ? (event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault();
                  onRowClick(row);
                }
              } : undefined}
              tabIndex={onRowClick ? 0 : undefined}
              className={cx(
                'border-b border-slate-100 last:border-0 align-top',
                onRowClick && 'cursor-pointer hover:bg-slate-50 focus-visible:outline-none focus-visible:bg-[#fff6ef]'
              )}
            >
              {columns.map((column) => (
                <td
                  key={column.key}
                  className={cx(
                    dense ? 'py-1.5' : 'py-2.5',
                    'pr-4 text-[#0b1c30]',
                    column.align === 'right' && 'text-right tabular whitespace-nowrap',
                    column.className
                  )}
                >
                  {column.render ? column.render(row) : row[column.key] ?? '—'}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
};

export const Pagination = ({ page, pages, total, pageSize, onPage }) => {
  if (!total) return null;

  const first = (page - 1) * pageSize + 1;
  const last = Math.min(page * pageSize, total);

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 pt-4 text-xs text-slate-500 no-print">
      <span className="tabular">{`Showing ${first.toLocaleString('en-IN')}–${last.toLocaleString('en-IN')} of ${total.toLocaleString('en-IN')}`}</span>
      <div className="flex items-center gap-1">
        <IconButton icon={ChevronLeft} label="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)} />
        <span className="px-2 tabular">{`Page ${page} of ${pages}`}</span>
        <IconButton icon={ChevronRight} label="Next page" disabled={page >= pages} onClick={() => onPage(page + 1)} />
      </div>
    </div>
  );
};

// ---------------------------------------------------------------------------
// States
// ---------------------------------------------------------------------------

export const Spinner = ({ label = 'Loading' }) => (
  <span className="inline-flex items-center gap-2 text-sm text-slate-500" role="status">
    <LoaderCircle size={16} className="animate-spin" aria-hidden="true" />
    {label}
  </span>
);

export const LoadingBlock = ({ label = 'Loading…', className }) => (
  <div className={cx('flex items-center justify-center py-14', className)}>
    <Spinner label={label} />
  </div>
);

export const EmptyState = ({ icon: Icon = Inbox, title, children }) => (
  <div className="flex flex-col items-center justify-center text-center py-10 px-4">
    <Icon size={22} className="text-slate-300" aria-hidden="true" />
    <p className="text-sm font-semibold text-slate-600 mt-2">{title}</p>
    {children && <div className="text-xs text-slate-500 mt-1 max-w-md">{children}</div>}
  </div>
);

export const ErrorState = ({ error, onRetry }) => (
  <div className="flex flex-col items-center justify-center text-center py-10 px-4" role="alert">
    <CircleAlert size={22} className="text-[#d03b3b]" aria-hidden="true" />
    <p className="text-sm font-semibold text-[#0b1c30] mt-2">{error?.message || 'Something went wrong.'}</p>
    {onRetry && (
      <Button size="sm" icon={RefreshCw} className="mt-3" onClick={onRetry}>Try again</Button>
    )}
  </div>
);

/** Loading / error / content, in one place. */
export const Loaded = ({ resource, children, label }) => {
  if (resource.loading) return <LoadingBlock label={label} />;
  if (resource.error && !resource.data) return <ErrorState error={resource.error} onRetry={resource.reload} />;
  if (!resource.data) return null;
  return <Refreshing active={resource.refreshing}>{children(resource.data)}</Refreshing>;
};

export const PermissionNote = ({ children }) => (
  <p className="inline-flex items-center gap-1.5 text-xs text-slate-500">
    <Lock size={13} aria-hidden="true" />
    {children}
  </p>
);

export const Notice = ({ tone = 'info', title, children, className }) => {
  const style = TONES[tone] || TONES.info;
  const Icon = style.icon;

  return (
    <div className={cx('flex gap-3 rounded-2xl px-4 py-3 text-sm', style.className, className)} role={tone === 'critical' ? 'alert' : undefined}>
      <Icon size={17} className={cx('shrink-0 mt-0.5', style.iconClass)} aria-hidden="true" />
      <div className="min-w-0">
        {title && <p className="font-bold">{title}</p>}
        {children && <div className={cx(title && 'mt-0.5', 'opacity-90')}>{children}</div>}
      </div>
    </div>
  );
};

// ---------------------------------------------------------------------------
// Details
// ---------------------------------------------------------------------------

export const KeyValue = ({ items, columns = 2 }) => (
  <dl className={cx('grid gap-x-6 gap-y-3', columns === 3 ? 'sm:grid-cols-3' : columns === 1 ? '' : 'sm:grid-cols-2')}>
    {items.filter(Boolean).map(([label, value]) => (
      <div key={label} className="min-w-0">
        <dt className="text-[11px] font-bold uppercase tracking-wide text-slate-500">{label}</dt>
        <dd className="text-sm text-[#0b1c30] mt-0.5 break-words">{value ?? '—'}</dd>
      </div>
    ))}
  </dl>
);

export const SubHeading = ({ children, actions }) => (
  <div className="flex items-center justify-between gap-2 mt-6 mb-2">
    <h3 className="text-xs font-bold uppercase tracking-[0.12em] text-slate-500">{children}</h3>
    {actions}
  </div>
);

export const Avatar = ({ src, name, size = 36 }) => {
  const [failed, setFailed] = useState(false);
  const initials = (name || '?').split(/\s+/).filter(Boolean).slice(0, 2).map((part) => part[0]).join('').toUpperCase();

  if (src && !failed) {
    return (
      <img
        src={src}
        alt=""
        width={size}
        height={size}
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
        className="rounded-full object-cover bg-slate-100 shrink-0"
        style={{ width: size, height: size }}
      />
    );
  }

  return (
    <span
      aria-hidden="true"
      className="rounded-full bg-[#dce1ff] text-[#1b2a5e] font-bold flex items-center justify-center shrink-0"
      style={{ width: size, height: size, fontSize: size * 0.38 }}
    >
      {initials || '?'}
    </span>
  );
};

/** Name with avatar and a second line, for table cells. */
export const PersonCell = ({ name, sub, avatar }) => (
  <div className="flex items-center gap-2.5 min-w-[160px]">
    <Avatar src={avatar} name={name} size={30} />
    <div className="min-w-0">
      <p className="font-semibold truncate max-w-[220px]">{name || '—'}</p>
      {sub && <p className="text-xs text-slate-500 truncate max-w-[220px]">{sub}</p>}
    </div>
  </div>
);

export const LinkButton = ({ children, onClick, className }) => (
  <button
    type="button"
    onClick={(event) => {
      event.stopPropagation();
      onClick();
    }}
    className={cx('text-[#1c5cab] font-semibold hover:underline text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#ff6a00]/60 rounded', className)}
  >
    {children}
  </button>
);

export const CopyButton = ({ value, label = 'Copy' }) => {
  const [copied, setCopied] = useState(false);

  return (
    <button
      type="button"
      aria-label={`${label}: ${value}`}
      title={label}
      onClick={(event) => {
        event.stopPropagation();
        navigator.clipboard?.writeText(String(value)).then(() => {
          setCopied(true);
          setTimeout(() => setCopied(false), 1200);
        });
      }}
      className="inline-flex items-center text-slate-400 hover:text-[#0b1c30] ml-1 align-middle"
    >
      {copied ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
    </button>
  );
};

export const Mono = ({ children }) => (
  <span className="font-mono text-xs break-all">{children}</span>
);

export const JsonView = ({ value }) => (
  <pre className="text-xs bg-slate-50 border border-slate-200 rounded-[12px] p-3 overflow-auto admin-scroll max-h-96 whitespace-pre-wrap break-all">
    {JSON.stringify(value, null, 2)}
  </pre>
);

// ---------------------------------------------------------------------------
// Overlays
// ---------------------------------------------------------------------------

const useEscape = (onEscape, active) => {
  useEffect(() => {
    if (!active) return undefined;
    const handler = (event) => {
      if (event.key === 'Escape') onEscape();
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [onEscape, active]);
};

export const Drawer = ({ open, onClose, onBack, title, children, width = 760 }) => {
  const panel = useRef(null);
  useEscape(onClose, open);

  useEffect(() => {
    if (open) panel.current?.focus();
  }, [open, title]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-40 no-print">
      <div className="absolute inset-0 bg-slate-900/30 admin-fade" onClick={onClose} aria-hidden="true" />
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={typeof title === 'string' ? title : 'Details'}
        tabIndex={-1}
        className="admin-drawer absolute right-0 top-0 h-full w-full bg-[#f7f8fa] shadow-2xl overflow-y-auto admin-scroll focus:outline-none"
        style={{ maxWidth: width }}
      >
        <div className="sticky top-0 z-10 flex items-center gap-2 bg-white/95 backdrop-blur border-b border-slate-200 px-4 py-2.5">
          {onBack && <IconButton icon={ArrowLeft} label="Back" onClick={onBack} />}
          <div className="flex-1 min-w-0 text-sm font-bold text-[#0b1c30] truncate">{title}</div>
          <IconButton icon={X} label="Close" onClick={onClose} />
        </div>
        <div className="p-4 sm:p-5">{children}</div>
      </div>
    </div>
  );
};

export const Modal = ({ open, onClose, title, children, footer, width = 480 }) => {
  useEscape(onClose, open);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 no-print">
      <div className="absolute inset-0 bg-slate-900/40 admin-fade" onClick={onClose} aria-hidden="true" />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="relative w-full bg-white rounded-2xl shadow-2xl admin-fade max-h-[90vh] overflow-y-auto admin-scroll"
        style={{ maxWidth: width }}
      >
        <div className="flex items-start justify-between gap-3 px-5 pt-4">
          <h2 className="text-base font-bold text-[#0b1c30]">{title}</h2>
          <IconButton icon={X} label="Close" onClick={onClose} className="-mr-2 -mt-1" />
        </div>
        <div className="px-5 py-3">{children}</div>
        {footer && <div className="flex justify-end gap-2 px-5 pb-4">{footer}</div>}
      </div>
    </div>
  );
};

// ---------------------------------------------------------------------------
// Confirm / ask for a reason
// ---------------------------------------------------------------------------

const DialogContext = createContext(null);

export const DialogProvider = ({ children }) => {
  const [dialog, setDialog] = useState(null);
  const [value, setValue] = useState('');
  const [choice, setChoice] = useState('');

  const ask = useCallback((options) => new Promise((resolve) => {
    setValue(options.input?.initial || '');
    setChoice(options.choices?.[0]?.value ?? '');
    setDialog({ ...options, resolve });
  }), []);

  const close = (result) => {
    dialog?.resolve(result);
    setDialog(null);
  };

  const input = dialog?.input;
  const tooShort = input?.required && value.trim().length < (input.minLength || 1);

  const confirm = () => {
    if (tooShort) return;
    if (!input && !dialog.choices) return close(true);
    close({ text: value.trim(), choice });
  };

  return (
    <DialogContext.Provider value={ask}>
      {children}
      <Modal
        open={Boolean(dialog)}
        onClose={() => close(null)}
        title={dialog?.title}
        footer={(
          <>
            <Button onClick={() => close(null)}>Cancel</Button>
            <Button variant={dialog?.tone === 'danger' ? 'danger' : 'primary'} disabled={tooShort} onClick={confirm}>
              {dialog?.confirmLabel || 'Confirm'}
            </Button>
          </>
        )}
      >
        {dialog?.message && <p className="text-sm text-slate-600 mb-3">{dialog.message}</p>}
        {dialog?.choices && (
          <Field label={dialog.choiceLabel || 'Choose'} className="mb-3">
            <Select value={choice} onChange={(event) => setChoice(event.target.value)}>
              {dialog.choices.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </Select>
          </Field>
        )}
        {input && (
          <Field
            label={input.label}
            hint={input.required ? `Required${input.minLength ? `, at least ${input.minLength} characters` : ''}.` : input.hint}
          >
            {input.multiline ? (
              <Textarea autoFocus value={value} placeholder={input.placeholder} maxLength={input.maxLength || 1000}
                onChange={(event) => setValue(event.target.value)} />
            ) : (
              <Input autoFocus value={value} placeholder={input.placeholder} maxLength={input.maxLength || 200}
                onChange={(event) => setValue(event.target.value)}
                onKeyDown={(event) => event.key === 'Enter' && confirm()} />
            )}
          </Field>
        )}
      </Modal>
    </DialogContext.Provider>
  );
};

export const useDialog = () => useContext(DialogContext);

// ---------------------------------------------------------------------------
// Toasts
// ---------------------------------------------------------------------------

const ToastContext = createContext(() => {});

export const ToastProvider = ({ children }) => {
  const [toasts, setToasts] = useState([]);

  const toast = useCallback((message, tone = 'info') => {
    const id = Math.random().toString(36).slice(2);
    setToasts((previous) => [...previous.slice(-3), { id, message, tone }]);
    setTimeout(() => setToasts((previous) => previous.filter((item) => item.id !== id)), 5000);
  }, []);

  return (
    <ToastContext.Provider value={toast}>
      {children}
      <div className="fixed bottom-4 right-4 z-[60] flex flex-col gap-2 w-[min(380px,calc(100vw-2rem))] no-print" aria-live="polite">
        {toasts.map((item) => (
          <Notice key={item.id} tone={item.tone} className="shadow-lg border border-white/60 admin-fade">
            {item.message}
          </Notice>
        ))}
      </div>
    </ToastContext.Provider>
  );
};

export const useToast = () => useContext(ToastContext);
