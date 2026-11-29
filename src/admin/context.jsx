import { createContext, useContext } from 'react';

// The signed-in staff member: { profile, can(permission), signOut }
export const StaffContext = createContext({ profile: null, can: () => false, signOut: () => {} });
export const useStaff = () => useContext(StaffContext);

// Open any record in the side panel: inspect('booking', id). Panels stack,
// so a booking can open its customer, who can open another booking...
export const InspectContext = createContext(() => {});
export const useInspect = () => useContext(InspectContext);

// Go to another section, optionally with filters: navigate('bookings', { status: 'PENDING' })
export const NavigateContext = createContext(() => {});
export const useNavigate = () => useContext(NavigateContext);

// The current route's query (filters a section was opened with)
export const RouteContext = createContext({ section: 'overview', query: {} });
export const useRoute = () => useContext(RouteContext);
