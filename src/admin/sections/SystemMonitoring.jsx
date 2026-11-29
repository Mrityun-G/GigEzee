import React, { useEffect, useState } from 'react';
import { Activity, Database, Globe, RefreshCw, Server } from 'lucide-react';
import { BACKEND_URL, pingBackend } from '../api';
import { useResource } from '../hooks';
import { useInspect } from '../context';
import {
  Badge, Button, Card, KeyValue, Loaded, Mono, PageHeader, StatTile, StatusBadge
} from '../ui';
import { bytes, count, dateTime, duration, integrationStatus, timeAgo } from '../format';

const Ping = ({ tick }) => {
  const [result, setResult] = useState(null);

  useEffect(() => {
    let cancelled = false;
    pingBackend().then((value) => !cancelled && setResult(value));
    return () => { cancelled = true; };
  }, [tick]);

  if (!result) return <span className="text-slate-400">Measuring…</span>;
  if (!result.ok) return <Badge tone="critical">Not answering</Badge>;
  return <span>{`${result.ms} ms`}</span>;
};

export default function SystemMonitoring({ section }) {
  const inspect = useInspect();
  const resource = useResource('/admin/system', null, { poll: 30000 });
  const [tick, setTick] = useState(0);

  const refresh = () => {
    resource.reload();
    setTick((value) => value + 1);
  };

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Whether the API, database and every outside service GigEzee relies on are working, and the crashes phones and browsers report. Updates every 30 seconds."
        actions={<Button icon={RefreshCw} loading={resource.refreshing} onClick={refresh}>Check now</Button>}
      />

      <Loaded resource={resource} label="Checking the system…">
        {(data) => {
          const problems = data.integrations.filter((item) => item.status !== 'ok');

          return (
            <div className="space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <StatTile icon={Server} label="API" value={data.api.status === 'ok' ? 'Up' : 'Down'} sub={`Up for ${duration(data.api.uptime_seconds)}`} />
                <StatTile icon={Database} label="Database" value={data.database.ok ? `${data.database.latency_ms} ms` : 'Down'}
                  sub={data.database.size_bytes ? `${bytes(data.database.size_bytes)} · ${count(data.database.tables)} tables` : `${count(data.database.tables)} tables`}
                  tone={data.database.ok ? undefined : 'critical'} />
                <StatTile icon={Globe} label="This browser to the API" value={<Ping tick={tick} />} sub="Round trip to /health" />
                <StatTile icon={Activity} label="App errors, last 24 h" value={count(data.errors.last_24h)}
                  sub={`${count(data.errors.last_7d)} in 7 days`} tone={data.errors.last_24h ? 'serious' : undefined} />
              </div>

              <div className="grid xl:grid-cols-2 gap-4">
                <Card title="API server">
                  <KeyValue items={[
                    ['Address', <Mono>{BACKEND_URL}</Mono>],
                    ['Running since', `${dateTime(data.api.started_at)} (${timeAgo(data.api.started_at)})`],
                    ['Version', data.api.version ? <Mono>{data.api.version}</Mono> : 'Not set (GIGEZEE_APP_VERSION)'],
                    ['Python', data.api.python],
                    ['Rate limits', `Sign-up ${data.rate_limits.auth}, writes ${data.rate_limits.write}, reads ${data.rate_limits.read}`],
                    ['Overdue-job checks', `Every ${data.background.escalation_sweep_minutes} minutes`]
                  ]} />
                  <p className="text-xs text-slate-500 mt-3">{data.api.workers_note}. Add Redis before running more than one server process.</p>
                </Card>
                <Card title="Database">
                  <KeyValue items={[
                    ['Status', data.database.ok ? <Badge tone="good">Connected</Badge> : <Badge tone="critical">{data.database.error || 'Not connected'}</Badge>],
                    ['Query time', `${data.database.latency_ms} ms`],
                    ['Type', data.database.dialect],
                    ['Size', data.database.size_bytes ? bytes(data.database.size_bytes) : '—'],
                    ['Tables', count(data.database.tables)],
                    ['Connections', data.database.pool ? <Mono>{data.database.pool}</Mono> : '—']
                  ]} />
                </Card>
              </div>

              <Card
                title="Integrations"
                subtitle={problems.length ? `${problems.length} need attention or aren't set up` : 'Everything is set up.'}
              >
                <ul className="divide-y divide-slate-100">
                  {data.integrations.map((item) => (
                    <li key={item.key} className="py-3 grid sm:grid-cols-[220px_150px_minmax(0,1fr)] gap-x-4 gap-y-1 items-start">
                      <div>
                        <p className="font-semibold text-sm">{item.name}</p>
                        <p className="text-xs text-slate-500">{item.used_for}</p>
                      </div>
                      <div><StatusBadge value={item.status} table={integrationStatus} /></div>
                      <p className="text-sm text-slate-600 break-words">{item.detail}</p>
                    </li>
                  ))}
                </ul>
              </Card>

              <Card
                title="App errors"
                subtitle={`${count(data.errors.distinct)} different problems, seen ${count(data.errors.occurrences)} times in all. The same fault is grouped.`}
              >
                {data.errors.recent.length ? (
                  <ul className="divide-y divide-slate-100">
                    {data.errors.recent.map((error) => (
                      <li key={error.id} className="py-3">
                        <div className="flex flex-wrap items-center gap-2">
                          <p className="font-mono text-xs font-semibold text-[#9b2020] break-all flex-1 min-w-0">{error.message}</p>
                          <Badge tone="neutral" icon={null}>{`${count(error.times_seen)}×`}</Badge>
                        </div>
                        <p className="text-xs text-slate-500 mt-1">
                          {[
                            error.screen && `on ${error.screen}`,
                            error.source,
                            error.app_version && `version ${error.app_version}`,
                            `last ${timeAgo(error.last_seen)}`,
                            `first ${dateTime(error.first_seen)}`
                          ].filter(Boolean).join(' · ')}
                          {error.user_id && (
                            <>
                              {' · '}
                              <button type="button" className="text-[#1c5cab] font-semibold" onClick={() => inspect('user', error.user_id)}>who saw it</button>
                            </>
                          )}
                        </p>
                        {error.stack && (
                          <details className="mt-1">
                            <summary className="text-xs font-semibold text-slate-600 cursor-pointer">Stack trace</summary>
                            <pre className="text-[11px] bg-slate-50 border border-slate-200 rounded-[12px] p-2 mt-1 overflow-auto admin-scroll max-h-56 whitespace-pre-wrap break-all">{error.stack}</pre>
                          </details>
                        )}
                      </li>
                    ))}
                  </ul>
                ) : <p className="text-sm text-slate-500">No errors reported. Phones and browsers report crashes here automatically.</p>}
              </Card>
            </div>
          );
        }}
      </Loaded>
    </>
  );
}
