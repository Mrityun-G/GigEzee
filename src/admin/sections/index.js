import { lazy } from 'react';
import { loadOrReload } from '../../lib/chunkReload';
import {
  Activity, BadgeCheck, Bell, BookOpenCheck, CalendarCheck, Camera, ClipboardCheck, Cloud, Database,
  FileDown, FileSearch, Gift, Gauge, IndianRupee, KeyRound, LayoutDashboard, LifeBuoy, MapPin, MessageSquareWarning,
  ReceiptText, RotateCcw, ScrollText, Settings, ShieldAlert, ShieldCheck, Siren, Sparkles, Star, UserCheck, UserSearch, Users, Wallet, Wrench
} from 'lucide-react';

// A portal tab opened before a release reloads once to pick it up,
// instead of failing to download a section that has moved
const section = (load) => lazy(loadOrReload(load));

export const GROUPS = [
  { id: 'main', title: null },
  { id: 'more', title: 'More tools' }
];

// The portal's sections. The numbered ones follow the brief's sidebar
// order; "More tools" keeps the earlier dashboard's other pages. Each one
// downloads when it is first opened. `permission` hides a section from a
// role that can't use it at all; the server checks every request anyway.
export const SECTIONS = [
  { id: 'dashboard', group: 'main', number: '01', title: 'Dashboard', description: 'The whole marketplace at a glance', icon: Gauge, component: section(() => import('./Dashboard')) },
  { id: 'users', group: 'main', number: '02', title: 'Customers', description: 'Customer accounts, bookings, spend and suspensions', icon: Users, component: section(() => import('./Users')) },
  { id: 'partners', group: 'main', number: '03', title: 'Partners', description: 'Partners, skills, jobs and earnings', icon: BadgeCheck, component: section(() => import('./Partners')) },
  { id: 'verification', group: 'main', number: '04', title: 'Partner Verification', description: 'Documents submitted, under review, verified', icon: UserCheck, component: section(() => import('./PartnerVerification')) },
  { id: 'services', group: 'main', number: '05', title: 'Service Categories', description: 'Categories, pricing and service areas', icon: Wrench, component: section(() => import('./Services')) },
  { id: 'bookings', group: 'main', number: '06', title: 'Bookings', description: 'Every booking and its timeline', icon: CalendarCheck, component: section(() => import('./Bookings')) },
  { id: 'requests', group: 'main', number: '', title: 'Partner Requests', description: 'Customers waiting for you to find a partner', icon: UserSearch, component: section(() => import('./PartnerRequests')) },
  { id: 'payments', group: 'main', number: '07', title: 'Payments', description: 'Every payment attempt and its outcome', icon: ReceiptText, component: section(() => import('./Payments')) },
  { id: 'payouts', group: 'main', number: '08', title: 'Partner Payouts', description: 'Withdrawals to approve, pay or reject', icon: Wallet, component: section(() => import('./PartnerPayouts')) },
  { id: 'ledger', group: 'main', number: '09', title: 'Financial Ledger', description: 'Double-entry journal of every rupee', icon: BookOpenCheck, component: section(() => import('./Ledger')) },
  { id: 'otp', group: 'main', number: '10', title: 'OTP Verification Logs', description: 'Arrival and completion code attempts', icon: ClipboardCheck, component: section(() => import('./OtpLogs')) },
  { id: 'evidence', group: 'main', number: '11', title: 'Service Evidence', description: 'Before, during and after photos and videos', icon: Camera, component: section(() => import('./ServiceEvidence')) },
  { id: 'disputes', group: 'main', number: '12', title: 'Complaints & Disputes', description: 'Customer and partner complaints', icon: MessageSquareWarning, component: section(() => import('./Disputes')) },
  { id: 'refunds', group: 'main', number: '13', title: 'Refund Management', description: 'Raise, approve and track refunds', icon: RotateCcw, component: section(() => import('./Refunds')) },
  { id: 'reviews', group: 'main', number: '14', title: 'Reviews & Ratings', description: 'What customers said about partners', icon: Star, component: section(() => import('./Reviews')) },
  { id: 'notifications', group: 'main', number: '15', title: 'Notifications', description: 'In-app, SMS and email delivery', icon: Bell, component: section(() => import('./Notifications')) },
  { id: 'reports', group: 'main', number: '16', title: 'Reports & Analytics', description: 'CSV and Excel exports', icon: FileDown, component: section(() => import('./Reports')) },
  { id: 'staff', group: 'main', number: '17', title: 'Admin Users & Permissions', description: 'Staff, roles, permissions and sessions', icon: KeyRound, component: section(() => import('./StaffAccess')) },
  { id: 'audit', group: 'main', number: '18', title: 'Audit Logs', description: 'Everything staff changed or opened', icon: ScrollText, permission: 'audit', component: section(() => import('./AuditLogs')) },
  { id: 'settings', group: 'main', number: '19', title: 'Platform Settings', description: 'Fees, tax, codes, evidence, refunds, notifications', icon: Settings, component: section(() => import('./SystemSettings')) },

  { id: 'security', group: 'more', number: '', title: 'Security Events', description: 'Forged payments, refused sign-ins, probing, floods', icon: ShieldAlert, permission: 'audit', component: section(() => import('./SecurityEvents')) },
  { id: 'overview', group: 'more', number: '', title: 'Analytics Overview', description: 'KPIs, charts, live activity', icon: LayoutDashboard, component: section(() => import('./Overview')) },
  { id: 'finance', group: 'more', number: '', title: 'Finance Overview', description: 'Payments, commissions, payout states', icon: IndianRupee, component: section(() => import('./Finance')) },
  { id: 'cloud-spending', group: 'more', number: '', title: 'Google Cloud Spending', description: 'Trial credit used and left, and daily costs', icon: Cloud, permission: 'finance', component: section(() => import('./CloudSpending')) },
  { id: 'trust', group: 'more', number: '', title: 'Trust & Safety', description: 'Strikes, escalations, suspensions', icon: ShieldCheck, component: section(() => import('./TrustSafety')) },
  { id: 'emergencies', group: 'more', number: '', title: 'Emergencies', description: 'Emergency requests and escalation', icon: Siren, component: section(() => import('./Emergencies')) },
  { id: 'support', group: 'more', number: '', title: 'Support Center', description: 'Tickets, customer communications', icon: LifeBuoy, component: section(() => import('./Support')) },
  { id: 'locations', group: 'more', number: '', title: 'Locations', description: 'Addresses, service areas, coverage', icon: MapPin, component: section(() => import('./Locations')) },
  { id: 'ai', group: 'more', number: '', title: 'AI Management', description: 'Predictions, models, AI logs', icon: Sparkles, component: section(() => import('./AIManagement')) },
  { id: 'marketing', group: 'more', number: '', title: 'Marketing & Rewards', description: 'Growth, loyalty, referrals', icon: Gift, component: section(() => import('./Marketing')) },
  { id: 'integrity', group: 'more', number: '', title: 'Data Integrity', description: 'Do bookings, payments and payouts agree?', icon: FileSearch, component: section(() => import('./Integrity')) },
  { id: 'database', group: 'more', number: '', title: 'Database Explorer', description: 'All tables, rows and columns', icon: Database, permission: 'database', component: section(() => import('./DatabaseExplorer')) },
  { id: 'system', group: 'more', number: '', title: 'System Monitoring', description: 'API health, errors, integrations', icon: Activity, component: section(() => import('./SystemMonitoring')) }
];

export const sectionById = (id) => SECTIONS.find((item) => item.id === id) || SECTIONS[0];
