import React from 'react';
import { RefreshCw } from 'lucide-react';
import { useResource } from '../hooks';
import { useInspect } from '../context';
import { Badge, Button, Card, Loaded, Notice, PageHeader } from '../ui';
import { dateTime } from '../format';

export default function Integrity({ section }) {
  const resource = useResource('/admin/integrity');
  const inspect = useInspect();

  return (
    <>
      <PageHeader
        title={section.title}
        description="Checks that bookings, payments, the ledger, refunds and payouts agree with each other. Run it after a deploy or whenever a figure looks wrong."
        actions={<Button size="sm" icon={RefreshCw} onClick={resource.reload}>Run again</Button>}
      />
      <Loaded resource={resource} label="Checking every record…">
        {(data) => (
          <>
            <Notice tone={data.ok ? 'good' : 'serious'} className="mb-4" title={data.ok ? 'Everything agrees' : 'Some records need attention'}>
              {`Checked ${dateTime(data.checked_at)}.`}
            </Notice>
            <div className="grid lg:grid-cols-2 gap-4">
              {data.checks.map((check) => (
                <Card key={check.key} title={check.title} actions={<Badge tone={check.ok ? 'good' : 'critical'}>{check.ok ? 'OK' : `${check.count} found`}</Badge>}>
                  <p className="text-sm text-slate-600">{check.detail}</p>
                  {!check.ok && check.examples.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 mt-3">
                      {check.examples.map((id) => (
                        <button key={id} type="button" disabled={check.key === 'payouts_not_in_ledger'} onClick={() => inspect('booking', id)}
                          className="font-mono text-[11px] px-2 py-1 rounded-[8px] bg-slate-100 hover:bg-slate-200">
                          {id.slice(0, 8)}
                        </button>
                      ))}
                    </div>
                  )}
                </Card>
              ))}
            </div>
          </>
        )}
      </Loaded>
    </>
  );
}
