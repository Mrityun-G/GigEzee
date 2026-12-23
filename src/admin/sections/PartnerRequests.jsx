import React, { useState } from 'react';
import { BellRing, RefreshCw } from 'lucide-react';
import { useResource } from '../hooks';
import { useInspect } from '../context';
import { Button, Card, DataTable, Loaded, PageHeader, PersonCell } from '../ui';
import { dateTime, rupees, timeAgo } from '../format';

const canAsk = () => 'Notification' in window && Notification.permission === 'default';

export default function PartnerRequests({ section }) {
  const inspect = useInspect();
  const [askAlerts, setAskAlerts] = useState(canAsk);
  const resource = useResource('/admin/job-requests', undefined, { poll: 20000 });

  const turnOnAlerts = async () => {
    await Notification.requestPermission();
    setAskAlerts(canAsk());
  };

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Customers no partner nearby could take. Open one to see who is free farther away, and link them. Updates every 20 seconds."
        actions={(
          <>
            {askAlerts && <Button icon={BellRing} onClick={turnOnAlerts}>Turn on desktop alerts</Button>}
            <Button icon={RefreshCw} loading={resource.refreshing} onClick={resource.reload}>Refresh</Button>
          </>
        )}
      />

      <Card>
        <Loaded resource={resource}>
          {(data) => (
            <DataTable
              rows={data.items}
              onRowClick={(row) => inspect('jobRequest', row.id)}
              empty="Nobody is waiting for a partner."
              columns={[
                { key: 'service', header: 'Job', render: (row) => <span className="font-semibold">{row.service}</span> },
                { key: 'customer', header: 'Customer', render: (row) => <PersonCell name={row.customer?.name} sub={row.customer?.phone} avatar={row.customer?.avatar} /> },
                { key: 'where', header: 'Where', render: (row) => <span className="text-xs block max-w-[220px] truncate" title={row.address || ''}>{row.address || '—'}</span> },
                { key: 'when', header: 'Wanted for', render: (row) => <span className="whitespace-nowrap">{dateTime(row.scheduled_at)}</span> },
                { key: 'amount', header: 'Bill', align: 'right', render: (row) => rupees(row.total_amount) },
                { key: 'asked', header: 'Asked', align: 'right', render: (row) => <span className="whitespace-nowrap">{timeAgo(row.created_at)}</span> },
                {
                  key: 'open', header: '', align: 'right', render: (row) => (
                    <Button size="sm" variant="primary" onClick={(event) => { event.stopPropagation(); inspect('jobRequest', row.id); }}>
                      Find a partner
                    </Button>
                  )
                }
              ]}
            />
          )}
        </Loaded>
      </Card>
    </>
  );
}
