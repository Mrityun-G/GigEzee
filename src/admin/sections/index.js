import { lazy } from 'react';
import {
  Activity, BadgeCheck, Bell, CalendarCheck, Database, FileDown, Gift, IndianRupee, KeyRound,
  LayoutDashboard, LifeBuoy, MapPin, Settings, ShieldCheck, Siren, Sparkles, Users, Wrench
} from 'lucide-react';

const section = (load) => lazy(load);

// The dashboard's eighteen sections, in the order of the brief. Each one
// downloads when it is first opened.
export const SECTIONS = [
  { id: 'overview', number: '01', title: 'Overview & Analytics', description: 'KPIs, charts, live activity', icon: LayoutDashboard, component: section(() => import('./Overview')) },
  { id: 'database', number: '02', title: 'Database Explorer', description: 'All Supabase tables, rows and columns', icon: Database, component: section(() => import('./DatabaseExplorer')) },
  { id: 'users', number: '03', title: 'User Management', description: 'Customers, accounts, profiles and sign-ins', icon: Users, component: section(() => import('./Users')) },
  { id: 'partners', number: '04', title: 'Partner Management', description: 'Applications, skills, verification', icon: BadgeCheck, component: section(() => import('./Partners')) },
  { id: 'services', number: '05', title: 'Service Management', description: 'Categories, pricing, service areas', icon: Wrench, component: section(() => import('./Services')) },
  { id: 'bookings', number: '06', title: 'Booking Management', description: 'Bookings, assignments, job history', icon: CalendarCheck, component: section(() => import('./Bookings')) },
  { id: 'finance', number: '07', title: 'Financial Management', description: 'Payments, commissions, payouts', icon: IndianRupee, component: section(() => import('./Finance')) },
  { id: 'trust', number: '08', title: 'Trust & Safety', description: 'Complaints, disputes, verification', icon: ShieldCheck, component: section(() => import('./TrustSafety')) },
  { id: 'ai', number: '09', title: 'AI Management', description: 'Predictions, models, AI logs', icon: Sparkles, component: section(() => import('./AIManagement')) },
  { id: 'locations', number: '10', title: 'Location Management', description: 'Addresses, service areas, coverage', icon: MapPin, component: section(() => import('./Locations')) },
  { id: 'notifications', number: '11', title: 'Notifications', description: 'Delivery and read history', icon: Bell, component: section(() => import('./Notifications')) },
  { id: 'marketing', number: '12', title: 'Marketing & Rewards', description: 'Growth, loyalty, coupons, referrals', icon: Gift, component: section(() => import('./Marketing')) },
  { id: 'support', number: '13', title: 'Support Center', description: 'Tickets, customer communications', icon: LifeBuoy, component: section(() => import('./Support')) },
  { id: 'emergencies', number: '14', title: 'Emergency Management', description: 'Emergency requests and escalation', icon: Siren, component: section(() => import('./Emergencies')) },
  { id: 'reports', number: '15', title: 'Reports & Exports', description: 'CSV, Excel, PDF reports', icon: FileDown, component: section(() => import('./Reports')) },
  { id: 'system', number: '16', title: 'System Monitoring', description: 'API health, errors, integrations', icon: Activity, component: section(() => import('./SystemMonitoring')) },
  { id: 'staff', number: '17', title: 'Admin & Permissions', description: 'Roles, access and audit trails', icon: KeyRound, component: section(() => import('./StaffAccess')) },
  { id: 'settings', number: '18', title: 'System Settings', description: 'Configuration and integrations', icon: Settings, component: section(() => import('./SystemSettings')) }
];

export const sectionById = (id) => SECTIONS.find((item) => item.id === id) || SECTIONS[0];
