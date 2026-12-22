import React, { useEffect, useRef, useState } from 'react';
import { useApp } from '../context/AppContext';
import { relationLabel } from '../lib/bookFor';
import {
  diagnosisPhotoUrl,
  fetchDiagnosisForOrder,
  likelihoodLabel,
  urgencyInfo
} from '../lib/diagnosis';
import {
  DEFAULT_JOB_MINUTES,
  findClash,
  jobsToTimeRanges
} from '../lib/schedule';
import { useSecondsLeft } from '../lib/useSecondsLeft';
import { documentFileError } from '../lib/validators';
import { safePhotoLink } from '../lib/repairPhoto';
import { PartnerPayouts } from '../components/PartnerPayouts';
import { PartnerJobPanel, PartnerReportProblem } from '../components/PartnerJobPanel';
import { PartnerReliability } from '../components/PartnerReliability';
import { PartnerWorkingHours } from '../components/PartnerWorkingHours';
import { Avatar } from '../components/Avatar';
import { LiveMap } from '../components/LiveMap';
import { ServiceCard, ServiceThumb } from '../components/ServiceCard';
import {
  authorizedFetch,
  authorizedFetchOrNull,
  BACKEND_URL
} from '../lib/authorizedFetch';

// Marks a job the customer booked by phone call (offline mode): they have
// no app and pay in cash
// "Child, 7 yrs · 6 hrs" for a booking made for someone else
const bookedForSummary = (bookedFor, durationMinutes) =>
  [
    bookedFor &&
      `${relationLabel(bookedFor.relation)}${
        bookedFor.age != null ? `, ${bookedFor.age} yrs` : ''
      }`,
    durationMinutes &&
      `${Math.round(durationMinutes / 60)} hr${durationMinutes === 60 ? '' : 's'}`
  ]
    .filter(Boolean)
    .join(' · ');

const PhoneBookingBadge = () => (
  <span className="inline-flex items-center gap-1 mt-1 text-[10px] font-bold text-[#7b2f00] bg-[#ffdbcc] px-2 py-0.5 rounded-full">
    <span className="material-symbols-outlined text-[13px]">call</span>
    Phone booking • Cash
  </span>
);

export const PartnerDashboard = () => {
  const {
    isPartnerOnline,
    togglePartnerDuty,
    partnerStats,
    partnerProfile,
    hasIncomingJob,
    incomingCountdown,
    incomingJobDetails,
    acceptIncomingJob,
    declineIncomingJob,
    reviews,
    showToast,
    navigateTo,
    isSharingLocation,
    startSharingLocation,
    stopSharingLocation,
    partnerLocation,
    destinationCoords,
    liveRoute,
    liveDistanceKm,
    liveEtaMinutes,
    isFirebaseConfigured,
    activeOrder,
    verifyArrivalOtp,
    setChatPartner,
    setIsChatOpen,
    logout,
    activeTab,
    setActiveTab,
    requestExtraCharge,
    submitRepairPhoto,
    confirmCashPayment,
    phoneBookingNumber,
    partnerUpcomingJobs,
    cycleServiceRadius,
    trustFee,
    platformCommissionPercent,
    refreshPartnerOverview,
    notifications,
    markNotificationsRead
  } = useApp();

  // Earnings tab Refresh: reloads the overview and the payouts list
  const [earningsRefreshKey, setEarningsRefreshKey] = useState(0);
  const [earningsRefreshing, setEarningsRefreshing] = useState(false);

  const refreshEarnings = async () => {
    if (earningsRefreshing) return;

    setEarningsRefreshing(true);
    setEarningsRefreshKey((key) => key + 1);

    try {
      await refreshPartnerOverview();
    } finally {
      setEarningsRefreshing(false);
    }
  };

  // Home Refresh: the overview cards are a snapshot taken by the server,
  // so a job finished or a rating left elsewhere only shows here once
  // they're asked for again
  const [homeRefreshing, setHomeRefreshing] = useState(false);

  const refreshHome = async () => {
    if (homeRefreshing) return;

    setHomeRefreshing(true);

    try {
      await refreshPartnerOverview();
    } finally {
      setHomeRefreshing(false);
    }
  };

  // What the partner actually takes home from a request: the job price
  // minus GigEzee's commission (same split the backend makes when the
  // customer pays; the trust fee and GST aren't the partner's, and extra
  // parts added later go to them in full). Older requests carry only the
  // customer's total, from before GST was charged.
  const partnerShareOf = (job) => {
    const servicePrice = job?.servicePrice != null
      ? Number(job.servicePrice)
      : Math.max(Number(job?.payout || 0) - Number(trustFee || 0), 0);

    return Math.round(
      servicePrice * (1 - Number(platformCommissionPercent || 0) / 100)
    );
  };

  // Accepting checks the schedule and updates the order, which takes a
  // few seconds; show that it's working and stop double taps
  const [acceptingJob, setAcceptingJob] = useState(false);

  const handleAcceptJob = async () => {
    if (acceptingJob) {
      return;
    }

    setAcceptingJob(true);

    try {
      await acceptIncomingJob();
    } finally {
      setAcceptingJob(false);
    }
  };

  // Going online waits for a location fix first, which can take several
  // seconds indoors; show the switch working and ignore repeat taps
  const [switchingDuty, setSwitchingDuty] = useState(false);

  const handleDutySwitch = async () => {
    if (switchingDuty) {
      return;
    }

    setSwitchingDuty(true);

    try {
      await togglePartnerDuty();
    } finally {
      setSwitchingDuty(false);
    }
  };

  const [payoutSetupOpen, setPayoutSetupOpen] = useState(false);
  const [showAllReviews, setShowAllReviews] = useState(false);
  const [calendarOpen, setCalendarOpen] = useState(false);
  const [calendarMonth, setCalendarMonth] = useState(() => {
    const today = new Date();
    return new Date(today.getFullYear(), today.getMonth(), 1);
  });
  const [calendarDay, setCalendarDay] = useState(() => new Date().toDateString());
  const [arrivalInput, setArrivalInput] = useState('');

  const completionSecondsLeft = useSecondsLeft(
    activeOrder.currentStep === 4
      ? activeOrder.completionOtpExpiresAt
      : null
  );
  const [extraItem, setExtraItem] = useState('');
  const [extraAmount, setExtraAmount] = useState('');
  const [extraPhoto, setExtraPhoto] = useState(null);
  const [isSendingExtra, setIsSendingExtra] = useState(false);
  const [isUploadingRepair, setIsUploadingRepair] = useState(false);
  const [isRecordingCash, setIsRecordingCash] = useState(false);

  // ================================
  // PARTNER BOTTOM NAVIGATION
  // ================================

  const PARTNER_TABS = ['home', 'jobs', 'services', 'earnings', 'profile'];

  // Reopen on the tab we navigated back to (e.g. Profile after Edit Profile)
  const [partnerTab, setPartnerTab] = useState(
    PARTNER_TABS.includes(activeTab) ? activeTab : 'home'
  );
  const rootRef = useRef(null);

  const partnerNavItems = [
    { id: 'home', label: 'Home', icon: 'home' },
    { id: 'jobs', label: 'Jobs', icon: 'assignment', badge: hasIncomingJob },
    { id: 'services', label: 'Services', icon: 'add_circle' },
    { id: 'earnings', label: 'Earnings', icon: 'currency_rupee' },
    { id: 'profile', label: 'Profile', icon: 'person' }
  ];

  const switchPartnerTab = (tabId) => {
    setPartnerTab(tabId);
    setActiveTab(tabId);
    rootRef.current?.scrollIntoView({ block: 'start' });
  };

  // The bell: what GigEzee told this partner (ID checks, job updates)
  const [showNotices, setShowNotices] = useState(false);
  const noticeMenuRef = useRef(null);
  const partnerNotices = notifications.filter((n) => n.target === 'partner');
  const hasPartnerUnread = partnerNotices.some((n) => n.unread);
  // Changes when an ID or police check result arrives, so Profile reloads them
  const latestCheckNotice = partnerNotices.find((n) => n.tab === 'profile')?.id;

  useEffect(() => {
    if (!showNotices) return undefined;

    const closeOutside = (event) => {
      if (!noticeMenuRef.current?.contains(event.target)) setShowNotices(false);
    };

    document.addEventListener('pointerdown', closeOutside);
    return () => document.removeEventListener('pointerdown', closeOutside);
  }, [showNotices]);

  const SERVICE_RADIUS_KM = partnerStats.serviceRadiusKm || 5;

  const getGreeting = () => {
    const hour = new Date().getHours();

    if (hour < 12) {
      return 'Good morning';
    }

    if (hour < 17) {
      return 'Good afternoon';
    }

    return 'Good evening';
  };

  // ================================
  // SCHEDULED JOBS (accepted bookings from Supabase)
  // ================================

  const JOB_STYLES = [
    { match: /electric/i, icon: 'electric_bolt', tone: 'bg-[#ffdbcc] text-[#a14000]' },
    { match: /plumb/i, icon: 'plumbing', tone: 'bg-[#dce1ff] text-[#4e5c92]' },
    { match: /clean/i, icon: 'cleaning_services', tone: 'bg-[#c8f7e1] text-[#006c49]' },
    { match: /ac|appliance/i, icon: 'mode_fan', tone: 'bg-[#d3e4fe] text-[#05164b]' },
    { match: /carpent|paint/i, icon: 'carpenter', tone: 'bg-amber-100 text-amber-700' }
  ];

  const getJobDayLabel = (date) => {
    const today = new Date();
    const tomorrow = new Date(today);
    tomorrow.setDate(today.getDate() + 1);

    if (date.toDateString() === today.toDateString()) {
      return 'Today';
    }

    if (date.toDateString() === tomorrow.toDateString()) {
      return 'Tomorrow';
    }

    return date.toLocaleDateString('en-IN', {
      weekday: 'short',
      day: 'numeric',
      month: 'short'
    });
  };

  const scheduledJobs = partnerUpcomingJobs.map((job) => {
    const when = job.booking_time ? new Date(job.booking_time) : null;
    const style =
      JOB_STYLES.find((s) => s.match.test(`${job.category} ${job.title}`)) ||
      { icon: 'home_repair_service', tone: 'bg-[#dce1ff] text-[#4e5c92]' };

    return {
      id: job.booking_id,
      title: job.title,
      day: when ? getJobDayLabel(when) : 'Scheduled',
      time: when
        ? when.toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' })
        : '',
      price: Number(job.amount || 0),
      icon: style.icon,
      tone: style.tone,
      status: job.status === 'IN_PROGRESS' ? 'In progress' : 'Confirmed',
      customer: job.customer_name || 'GigEzee Customer',
      address: job.address || 'Nearby',
      date: when,
      startMs: when ? when.getTime() : null,
      minutes: Number(job.duration_minutes) || DEFAULT_JOB_MINUTES
    };
  });

  // Accepted jobs whose times overlap another accepted job
  const clashingJobIds = new Set(
    scheduledJobs
      .filter(job => job.startMs !== null)
      .filter(job =>
        findClash(
          job.startMs,
          job.minutes,
          jobsToTimeRanges(partnerUpcomingJobs).filter(range => range.id !== job.id)
        )
      )
      .map(job => job.id)
  );

  // Does the incoming request overlap a job the partner already has?
  const incomingClash = incomingJobDetails?.scheduledAt
    ? findClash(
        Number(incomingJobDetails.scheduledAt),
        incomingJobDetails.durationMinutes || DEFAULT_JOB_MINUTES,
        jobsToTimeRanges(partnerUpcomingJobs)
      )
    : null;

  const formatRequestTime = (ms) =>
    `${getJobDayLabel(new Date(ms))}, ${new Date(ms).toLocaleTimeString('en-IN', {
      hour: 'numeric',
      minute: '2-digit'
    })}`;

  // ================================
  // CALENDAR (month grid of accepted jobs)
  // ================================

  const calendarYear = calendarMonth.getFullYear();
  const calendarMonthIndex = calendarMonth.getMonth();
  const daysInMonth = new Date(calendarYear, calendarMonthIndex + 1, 0).getDate();
  const firstWeekday = new Date(calendarYear, calendarMonthIndex, 1).getDay();

  const calendarCells = [
    ...Array.from({ length: firstWeekday }, () => null),
    ...Array.from(
      { length: daysInMonth },
      (_, index) => new Date(calendarYear, calendarMonthIndex, index + 1)
    )
  ];

  const jobsOnDay = (dayString) =>
    scheduledJobs
      .filter(job => job.date && job.date.toDateString() === dayString)
      .sort((a, b) => a.startMs - b.startMs);

  const selectedDayJobs = jobsOnDay(calendarDay);

  const shiftCalendarMonth = (step) => {
    setCalendarMonth(new Date(calendarYear, calendarMonthIndex + step, 1));
  };

  // The job being worked on now, else the next one that hasn't ended yet.
  // Old accepted jobs whose time has passed are skipped.
  const nextJob =
    scheduledJobs.find(job => job.status === 'In progress') ||
    scheduledJobs.find(job =>
      job.startMs === null ||
      job.startMs + job.minutes * 60 * 1000 > Date.now()
    );

  // ================================
  // PARTNER SERVICES STATE
  // ================================

  const [partnerServices, setPartnerServices] = useState([]);
  const [availableServices, setAvailableServices] = useState([]);
  const [servicesLoading, setServicesLoading] = useState(false);

  const [serviceModalOpen, setServiceModalOpen] = useState(false);
  const [editingService, setEditingService] = useState(null);

  const [selectedServiceId, setSelectedServiceId] = useState('');
  const [serviceExperience, setServiceExperience] = useState('');
  const [servicePrice, setServicePrice] = useState('');
  const [serviceSaving, setServiceSaving] = useState(false);

  // ================================
  // LOAD PARTNER SERVICES
  // ================================

  const loadPartnerServices = async () => {
    if (!partnerProfile?.id) {
      return;
    }

    try {
      setServicesLoading(true);

      // The partner's own listings need a sign-in; the service
      // catalogue is public, so it stays a plain fetch.
      const [partnerServiceData, servicesResponse] =
        await Promise.all([
          authorizedFetch(
            `/partner-services/partner/${partnerProfile.id}`
          ),
          fetch(`${BACKEND_URL}/services/`)
        ]);

      if (!servicesResponse.ok) {
        throw new Error(
          'Failed to load available services'
        );
      }

      const serviceData =
        await servicesResponse.json();

      setPartnerServices(partnerServiceData);
      setAvailableServices(serviceData);

    } catch (error) {
      console.error(
        'Failed to load services:',
        error
      );

      showToast(
        'Unable to load your services'
      );
    } finally {
      setServicesLoading(false);
    }
  };
  const loadAvailableServices = async () => {
  try {
    const response = await fetch(
      `${BACKEND_URL}/services/`
    );

    if (!response.ok) {
      throw new Error('Failed to load available services');
    }

    const data = await response.json();

    setAvailableServices(data);
  } catch (error) {
    console.error(
      'Failed to load available services:',
      error
    );
  }
};

  // Load services whenever partner profile becomes available
  useEffect(() => {
  loadAvailableServices();

  if (partnerProfile?.id) {
    loadPartnerServices();
  }
}, [partnerProfile?.id]);

  // ================================
  // SERVICE HELPERS
  // ================================

  const getServiceDetails = (serviceId) => {
    return availableServices.find(
      service => service.id === serviceId
    );
  };

  const getServiceTitle = (serviceId) => {
    const service = getServiceDetails(serviceId);

    return service?.title || 'Unknown Service';
  };

  const getServiceCategory = (serviceId) => {
    const service = getServiceDetails(serviceId);

    return service?.category || 'General';
  };

  const getServicePrice = (partnerService) => {
    if (
      partnerService.price_override !== null &&
      partnerService.price_override !== undefined
    ) {
      return partnerService.price_override;
    }

    const service = getServiceDetails(
      partnerService.service_id
    );

    return service?.price || 0;
  };

  // ================================
  // OPEN ADD SERVICE MODAL
  // ================================

  const openAddServiceModal = () => {
    setEditingService(null);
    setSelectedServiceId('');
    setServiceExperience('');
    setServicePrice('');
    setServiceModalOpen(true);
  };

  // ================================
  // OPEN EDIT SERVICE MODAL
  // ================================

  const openEditServiceModal = (service) => {
    setEditingService(service);

    setSelectedServiceId(
      service.service_id
    );

    setServiceExperience(
      String(service.experience_years ?? 0)
    );

    setServicePrice(
      service.price_override === null ||
      service.price_override === undefined
        ? ''
        : String(service.price_override)
    );

    setServiceModalOpen(true);
  };

  // ================================
  // CLOSE SERVICE MODAL
  // ================================

  const closeServiceModal = () => {
    if (serviceSaving) {
      return;
    }

    setServiceModalOpen(false);
    setEditingService(null);
    setSelectedServiceId('');
    setServiceExperience('');
    setServicePrice('');
  };

  // ================================
  // SAVE SERVICE
  // ================================

  const handleSaveService = async () => {
    if (!partnerProfile?.id) {
      showToast('Partner profile not available');
      return;
    }

    if (!selectedServiceId) {
      showToast('Please select a service');
      return;
    }

    const experience =
      Number(serviceExperience);

    if (
      serviceExperience !== '' &&
      (Number.isNaN(experience) || experience < 0)
    ) {
      showToast(
        'Please enter a valid experience'
      );
      return;
    }

    let priceOverride = null;

    if (servicePrice !== '') {
      const parsedPrice =
        Number(servicePrice);

      if (
        Number.isNaN(parsedPrice) ||
        parsedPrice < 0
      ) {
        showToast(
          'Please enter a valid price'
        );
        return;
      }

      priceOverride = parsedPrice;
    }

    const payload = {
      partner_id: partnerProfile.id,
      service_id: selectedServiceId,
      experience_years:
        experience || 0,
      price_override:
        priceOverride
    };

    try {
      setServiceSaving(true);

      if (editingService) {
        // EDIT
        await authorizedFetch(
          `/partner-services/${editingService.id}`,
          {
            method: 'PATCH',
            body: JSON.stringify(payload)
          }
        );
      } else {
        // ADD
        await authorizedFetch(
          '/partner-services/',
          {
            method: 'POST',
            body: JSON.stringify(payload)
          }
        );
      }

      showToast(
        editingService
          ? 'Service updated successfully'
          : 'Service added successfully'
      );

      closeServiceModal();

      await loadPartnerServices();

    } catch (error) {
      console.error(
        'Failed to save service:',
        error
      );

      showToast(
        error.message ||
        'Unable to save service'
      );
    } finally {
      setServiceSaving(false);
    }
  };

  // ================================
  // REMOVE SERVICE
  // ================================

  const handleRemoveService = async (
    partnerService
  ) => {
    const serviceTitle =
      getServiceTitle(
        partnerService.service_id
      );

    const confirmed = window.confirm(
      `Remove "${serviceTitle}" from your services?`
    );

    if (!confirmed) {
      return;
    }

    try {
      await authorizedFetch(
        `/partner-services/${partnerService.id}`,
        {
          method: 'DELETE'
        }
      );

      showToast(
        'Service removed successfully'
      );

      await loadPartnerServices();

    } catch (error) {
      console.error(
        'Failed to remove service:',
        error
      );

      showToast(
        error.message ||
        'Unable to remove service'
      );
    }
  };

  // ================================
  // FORMAT COUNTDOWN
  // ================================

  const formatTime = (secs) => {
    const m = Math.floor(secs / 60);
    const s = secs % 60;

    return `${m
      .toString()
      .padStart(2, '0')}:${s
      .toString()
      .padStart(2, '0')}`;
  };

  // ================================
  // ARRIVAL VERIFICATION
  // ================================

  const handleVerifyArrival = async () => {
    if (arrivalInput.length !== 4) {
      return;
    }

    if (await verifyArrivalOtp(arrivalInput)) {
      setArrivalInput('');
    }
  };

  // ================================
  // GIGEZEE AI DIAGNOSIS
  // When the member photographed the problem instead of naming it, the
  // partner sees the same photo and the causes to check before they go.
  // ================================

  const [jobDiagnosis, setJobDiagnosis] = useState(null);

  useEffect(() => {
    const orderId = activeOrder.orderId;

    if (!orderId) {
      setJobDiagnosis(null);
      return;
    }

    let cancelled = false;

    fetchDiagnosisForOrder(orderId)
      .then((result) => {
        if (!cancelled) setJobDiagnosis(result);
      })
      .catch((error) => {
        console.error('Could not load the diagnosis:', error);
      });

    return () => {
      cancelled = true;
    };
  }, [activeOrder.orderId]);

  // ================================
  // ID DOCUMENTS (Aadhaar, PAN, Voter ID)
  // GigEzee staff check them; once they approve, customers see the
  // partner's Verified tick
  // ================================

  const ID_DOCUMENTS = [
    { kind: 'aadhaar', label: 'Aadhaar Card' },
    { kind: 'pan', label: 'PAN Card' },
    { kind: 'voter_id', label: 'Voter ID Card' }
  ];

  const ID_STATUS = {
    NOT_SUBMITTED: {
      label: 'Upload all three documents to get your Verified tick',
      tone: 'bg-amber-100 text-amber-600',
      icon: 'pending',
      canReplace: true
    },
    UNDER_REVIEW: {
      label: 'Submitted — GigEzee staff are checking them',
      tone: 'bg-amber-100 text-amber-600',
      icon: 'hourglass_top',
      canReplace: false
    },
    VERIFIED: {
      label: 'Verified — customers see your Verified tick',
      tone: 'bg-[#00ae78]/15 text-[#006c49]',
      icon: 'verified',
      canReplace: false
    },
    REJECTED: {
      label: 'Not approved — please upload again',
      tone: 'bg-red-50 text-red-500',
      icon: 'error',
      canReplace: true
    }
  };

  const [idCheck, setIdCheck] = useState({
    status: 'NOT_SUBMITTED',
    rejection_reason: null,
    documents: {}
  });
  const [uploadingIdKind, setUploadingIdKind] = useState(null);
  const idFileInputRef = useRef(null);
  // Which document the file picker was opened for
  const idKindRef = useRef(null);

  const idStatusInfo = ID_STATUS[idCheck.status] || ID_STATUS.NOT_SUBMITTED;

  useEffect(() => {
    if (!partnerProfile?.id) {
      return;
    }

    let cancelled = false;

    authorizedFetchOrNull(`/partners/${partnerProfile.id}/id-documents`)
      .then((data) => {
        if (data && !cancelled) {
          setIdCheck(data);
        }
      })
      .catch((error) => {
        console.error('Failed to load ID documents:', error);
      });

    return () => {
      cancelled = true;
    };
  }, [partnerProfile?.id, latestCheckNotice]);

  const pickIdDocument = (kind) => {
    idKindRef.current = kind;
    idFileInputRef.current?.click();
  };

  const handleIdDocumentSelected = async (event) => {
    const file = event.target.files?.[0];
    const kind = idKindRef.current;
    // Allow picking the same file again after an error
    event.target.value = '';

    if (!file || !kind || !partnerProfile?.id) {
      return;
    }

    const problem = documentFileError(file);

    if (problem) {
      showToast(problem);
      return;
    }

    const formData = new FormData();
    formData.append('file', file);

    setUploadingIdKind(kind);

    try {
      const data = await authorizedFetch(
        `/partners/${partnerProfile.id}/id-documents/${kind}`,
        { method: 'POST', body: formData }
      );

      setIdCheck(data);

      showToast(
        data.status === 'UNDER_REVIEW'
          ? 'All three documents are in. GigEzee staff will check them shortly.'
          : 'Uploaded. Add the remaining documents to send them for checking.'
      );
    } catch (error) {
      console.error('ID document upload failed:', error);
      showToast(error.message || 'Upload failed. Please try again.');
    } finally {
      setUploadingIdKind(null);
    }
  };

  // ================================
  // POLICE VERIFICATION
  // ================================

  const POLICE_STATUS = {
    NOT_SUBMITTED: {
      label: 'Upload your police clearance certificate (PDF, JPG or PNG, max 5 MB)',
      tone: 'bg-slate-100 text-slate-500',
      canUpload: true
    },
    UNDER_REVIEW: {
      label: 'Submitted — waiting for admin approval',
      tone: 'bg-amber-100 text-amber-600',
      canUpload: false
    },
    VERIFIED: {
      label: 'Approved by admin',
      tone: 'bg-[#00ae78]/15 text-[#006c49]',
      canUpload: false
    },
    REJECTED: {
      label: 'Rejected by admin — please upload again',
      tone: 'bg-red-50 text-red-500',
      canUpload: true
    }
  };

  const [policeVerification, setPoliceVerification] = useState({
    status: 'NOT_SUBMITTED',
    rejection_reason: null
  });
  const [isUploadingPolice, setIsUploadingPolice] = useState(false);
  const policeFileInputRef = useRef(null);

  const policeStatusInfo =
    POLICE_STATUS[policeVerification.status] || POLICE_STATUS.NOT_SUBMITTED;

  useEffect(() => {
    if (!partnerProfile?.id) {
      return;
    }

    let cancelled = false;

    authorizedFetchOrNull(
      `/partners/${partnerProfile.id}/police-verification`
    )
      .then((data) => {
        if (data && !cancelled) {
          setPoliceVerification(data);
        }
      })
      .catch((error) => {
        console.error('Failed to load police verification:', error);
      });

    return () => {
      cancelled = true;
    };
  }, [partnerProfile?.id, latestCheckNotice]);

  const handlePoliceCertificateSelected = async (event) => {
    const file = event.target.files?.[0];
    // Allow picking the same file again after an error
    event.target.value = '';

    if (!file || !partnerProfile?.id) {
      return;
    }

    if (!['application/pdf', 'image/jpeg', 'image/png'].includes(file.type)) {
      showToast('Upload a PDF, JPG or PNG file.');
      return;
    }

    if (file.size > 5 * 1024 * 1024) {
      showToast('File must be 5 MB or smaller.');
      return;
    }

    const formData = new FormData();
    formData.append('file', file);

    setIsUploadingPolice(true);

    // Don't let a hanging request leave the card stuck on "Uploading…"
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 60000);

    try {
      const data = await authorizedFetch(
        `/partners/${partnerProfile.id}/police-verification`,
        { method: 'POST', body: formData, signal: controller.signal }
      );

      // The backend parks the certificate at UNDER_REVIEW until an admin
      // approves it. Fall back to that if the body didn't come back.
      setPoliceVerification(
        data?.status
          ? data
          : { status: 'UNDER_REVIEW', rejection_reason: null }
      );

      showToast('Certificate submitted. An admin will approve it shortly.');
    } catch (error) {
      console.error('Police certificate upload failed:', error);

      showToast(
        error.name === 'AbortError'
          ? 'Upload timed out. Please try again.'
          : error.message || 'Upload failed. Please try again.'
      );
    } finally {
      clearTimeout(timeoutId);
      setIsUploadingPolice(false);
    }
  };

  // ================================
  // EXTRA PARTS COST
  // ================================

  const EXTRA_CHARGE_STATUS = {
    PENDING: { label: 'Awaiting approval', tone: 'bg-amber-100 text-amber-700' },
    APPROVED: { label: 'Approved', tone: 'bg-[#00ae78]/15 text-[#006c49]' },
    DECLINED: { label: 'Declined', tone: 'bg-red-50 text-red-500' }
  };

  const extraChargeList = Object.entries(
    activeOrder.extraCharges || {}
  ).sort(
    ([, a], [, b]) => (a.createdAt || 0) - (b.createdAt || 0)
  );

  const hasPendingExtraCharge = extraChargeList.some(
    ([, charge]) => charge.status === 'PENDING'
  );

  // The customer completes the job only after seeing the finished repair
  // and settling every extra cost, so the code is held back until then
  const canShareCompletionCode =
    Boolean(activeOrder.repairPhotoUrl) && !hasPendingExtraCharge;

  // Codes issued and checked by the server, with evidence at each stage
  // (newer bookings); older ones keep the codes the phones rotate
  const serverCodes = activeOrder.otpMode === 'server';

  const handleRequestExtraCharge = async () => {
    if (isSendingExtra) return;

    setIsSendingExtra(true);

    if (await requestExtraCharge(extraItem, extraAmount, extraPhoto)) {
      setExtraItem('');
      setExtraAmount('');
      setExtraPhoto(null);
    }

    setIsSendingExtra(false);
  };

  // Booked by phone call (offline mode): the customer has no app, so they
  // can't chat or see a completion code, and they pay in cash
  const isPhoneBooking = activeOrder.source === 'PHONE';

  const handleCashReceived = async () => {
    if (isRecordingCash) return;

    if (!window.confirm(`Confirm you received ₹${activeOrder.totalAmount} in cash from the customer?`)) {
      return;
    }

    setIsRecordingCash(true);
    await confirmCashPayment();
    setIsRecordingCash(false);
  };

  const handleRepairPhoto = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';

    if (!file || isUploadingRepair) return;

    setIsUploadingRepair(true);
    await submitRepairPhoto(file);
    setIsUploadingRepair(false);
  };

  // ================================
  // NAVIGATION TO CUSTOMER
  // ================================

  const openNavigationToCustomer = () => {
    const hasCoords =
      activeOrder.customerLat != null &&
      activeOrder.customerLng != null;

    const destination = hasCoords
      ? `${activeOrder.customerLat},${activeOrder.customerLng}`
      : activeOrder.area;

    if (!destination) {
      showToast("The customer's location isn't available yet. Message them for the address.");
      return;
    }

    window.open(
      `https://www.google.com/maps/dir/?api=1&destination=${encodeURIComponent(destination)}&travelmode=driving`,
      '_blank',
      'noopener'
    );
  };
  return (
    <div
      ref={rootRef}
      className="flex-1 flex flex-col relative w-full bg-[#f8f9ff]"
    >

      {/* ========================================= */}
      {/* TOP HEADER */}
      {/* ========================================= */}

      <header className="sticky top-0 inset-x-0 z-40 bg-[#f8f9ff]/90 backdrop-blur-xl shadow-[0_1px_8px_rgba(0,0,0,0.04)] border-b border-slate-100">
        <div className="h-16 px-4 flex items-center justify-between gap-2">

          <button
            aria-label="Go to Partner Home"
            onClick={() => switchPartnerTab('home')}
            className="flex items-center gap-2 min-w-0 active:scale-95 transition-transform text-left"
          >
            <img
              src="/logo.svg"
              alt="GigEzee Community Logo"
              className="h-8 w-auto object-contain shrink-0"
            />

            <div className="flex flex-col min-w-0">
              <span className="font-bold text-base text-[#0b1c30] leading-none">
                Partner Hub
              </span>

              <span
                className={`text-[11px] font-bold flex items-center gap-1 mt-1 ${
                  isPartnerOnline
                    ? 'text-[#006c49]'
                    : 'text-slate-400'
                }`}
              >
                {isPartnerOnline
                  ? 'Online'
                  : 'Offline'}

                <span
                  className={`w-2 h-2 rounded-full ${
                    isPartnerOnline
                      ? 'bg-[#00ae78] animate-pulse'
                      : 'bg-slate-400'
                  }`}
                />
              </span>
            </div>
          </button>

          <div className="flex items-center gap-2 shrink-0">
          <div className="relative" ref={noticeMenuRef}>
          <button
            aria-label={hasPartnerUnread ? 'Notifications (new)' : 'Notifications'}
            aria-expanded={showNotices}
            onClick={() => setShowNotices((open) => !open)}
            title="Notifications"
            className="relative w-10 h-10 flex items-center justify-center rounded-full bg-[#eff4ff] hover:bg-[#dce9ff] text-[#a14000] active:scale-95 transition-all border border-slate-200"
          >
            <span
              className="material-symbols-outlined text-[20px]"
              style={{
                fontVariationSettings: hasIncomingJob || hasPartnerUnread
                  ? "'FILL' 1"
                  : "'FILL' 0"
              }}
            >
              notifications
            </span>

            {(hasIncomingJob || hasPartnerUnread) && (
              <span className={`absolute top-1.5 right-2 w-2.5 h-2.5 rounded-full bg-[#ff6a00] ring-2 ring-[#eff4ff] ${hasIncomingJob ? 'animate-pulse' : ''}`} />
            )}
          </button>

          {showNotices && (
            <div className="absolute right-0 mt-2 w-80 max-w-[calc(100vw-2rem)] max-h-[70vh] overflow-y-auto bg-white rounded-2xl shadow-2xl border border-slate-100 p-3 z-50">
              <div className="flex items-center justify-between pb-2 border-b border-slate-100 mb-2">
                <span className="font-bold text-sm text-[#0b1c30]">
                  Notifications
                </span>

                {hasPartnerUnread && (
                  <button
                    onClick={() => markNotificationsRead('partner')}
                    className="text-[11px] font-semibold text-primary"
                  >
                    Mark all read
                  </button>
                )}
              </div>

              <div className="flex flex-col gap-2">
                {hasIncomingJob && (
                  <button
                    onClick={() => {
                      setShowNotices(false);
                      switchPartnerTab('jobs');
                    }}
                    className="p-2 rounded-xl text-left bg-[#ffdbcc]/60"
                  >
                    <span className="block font-bold text-xs text-[#7b2f00]">
                      New job request waiting
                    </span>
                    <span className="block text-[11px] text-slate-600 mt-0.5">
                      Open Jobs to accept or decline it.
                    </span>
                  </button>
                )}

                {!hasIncomingJob && partnerNotices.length === 0 && (
                  <p className="text-xs text-slate-400 text-center py-4">
                    No notifications yet
                  </p>
                )}

                {partnerNotices.map((notice) => (
                  <button
                    key={notice.id}
                    onClick={() => {
                      setShowNotices(false);

                      if (PARTNER_TABS.includes(notice.tab)) {
                        switchPartnerTab(notice.tab);
                      }
                    }}
                    className={`p-2 rounded-xl text-left transition-colors ${
                      notice.unread ? 'bg-[#eff4ff]' : 'hover:bg-slate-50'
                    }`}
                  >
                    <span className="flex items-start justify-between gap-2">
                      <span className="font-bold text-xs text-[#0b1c30]">
                        {notice.title}
                      </span>

                      <span className="text-[10px] text-slate-400 shrink-0">
                        {notice.time}
                      </span>
                    </span>

                    {notice.desc && (
                      <span className="block text-[11px] text-slate-600 mt-0.5">
                        {notice.desc}
                      </span>
                    )}
                  </button>
                ))}
              </div>
            </div>
          )}
          </div>

          {/* Partner Profile Avatar */}
          <button
            aria-label="Partner Profile"
            onClick={() => switchPartnerTab('profile')}
            title="View profile & settings"
            className="w-10 h-10 flex items-center justify-center rounded-full p-0.5 hover:ring-2 hover:ring-[#ff6a00]/30 active:scale-95 transition-all"
          >
            {partnerProfile?.avatar ? (
              <img
                alt="Profile"
                className="w-8 h-8 rounded-full object-cover shadow-sm ring-1 ring-slate-200"
                src={partnerProfile.avatar}
              />
            ) : (
              <span className="w-8 h-8 rounded-full bg-[#ffdbcc] text-[#a14000] ring-1 ring-slate-200 flex items-center justify-center text-sm font-bold">
                {(partnerProfile?.name || 'P').trim().charAt(0).toUpperCase()}
              </span>
            )}
          </button>
          </div>
        </div>
      </header>

      {/* ========================================= */}
      {/* MAIN CONTENT */}
      {/* ========================================= */}

      <main className="flex-1 flex flex-col relative w-full pb-6 px-4 space-y-3.5 pt-3">

        {/* Requests expire quickly, so flag them on every tab */}
        {hasIncomingJob && !['home', 'jobs'].includes(partnerTab) && (
          <button
            onClick={() => switchPartnerTab('home')}
            className="w-full flex items-center justify-between gap-2 bg-[#ff6a00] text-white rounded-2xl px-4 py-3 shadow-md active:scale-[0.98] transition-all"
          >
            <span className="flex items-center gap-2 text-xs font-bold">
              <span className="material-symbols-outlined text-[18px] animate-bounce">
                notifications_active
              </span>
              New job request — tap to respond
            </span>
            <span className="text-xs font-extrabold">
              {formatTime(incomingCountdown)}
            </span>
          </button>
        )}

        {partnerTab === 'home' && (
          <>
        {/* ========================================= */}
        {/* GREETING & ONLINE STATUS */}
        {/* ========================================= */}

        <div
          className={`relative overflow-hidden rounded-2xl p-4 text-white shadow-md transition-colors ${
            isPartnerOnline
              ? 'bg-gradient-to-r from-[#ff6a00] via-[#a14000] to-[#7b2f00]'
              : 'bg-gradient-to-r from-slate-500 to-slate-700'
          }`}
        >
          {/* Decorative circles */}
          <div className="absolute -top-10 -right-8 w-32 h-32 rounded-full bg-white/10 pointer-events-none" />
          <div className="absolute -bottom-12 right-16 w-24 h-24 rounded-full bg-white/10 pointer-events-none" />

          <div className="relative flex items-center justify-between gap-3">

            <div className="min-w-0">

              <p className="text-[11px] font-semibold text-white/80">
                {getGreeting()} 👋
              </p>

              <h1 className="font-extrabold text-lg leading-tight truncate">
                {partnerProfile?.name || 'Partner'}
              </h1>
            </div>

            {/* On/off switch: knob right and green = online */}
            <button
              type="button"
              role="switch"
              aria-checked={isPartnerOnline}
              aria-label="Online"
              onClick={handleDutySwitch}
              disabled={switchingDuty}
              className="flex items-center gap-2 shrink-0 disabled:cursor-wait"
            >
              <span className="text-xs font-bold">
                {switchingDuty
                  ? isPartnerOnline ? 'Going offline…' : 'Going online…'
                  : isPartnerOnline ? 'Online' : 'Offline'}
              </span>

              <span
                className={`relative w-12 h-7 rounded-full transition-colors duration-200 shadow-inner ${
                  isPartnerOnline
                    ? 'bg-[#00ae78]'
                    : 'bg-white/30 ring-1 ring-white/50'
                }`}
              >
                <span
                  className={`absolute top-1 left-1 w-5 h-5 rounded-full bg-white shadow-md flex items-center justify-center transition-transform duration-200 motion-reduce:transition-none ${
                    isPartnerOnline ? 'translate-x-5' : 'translate-x-0'
                  }`}
                >
                  {switchingDuty && (
                    <span className="material-symbols-outlined animate-spin text-[13px] text-slate-500">
                      progress_activity
                    </span>
                  )}
                </span>
              </span>
            </button>
          </div>

          <div className="relative mt-3 inline-flex items-center gap-1.5 bg-white/15 backdrop-blur-sm px-2.5 py-1 rounded-full text-[11px] font-semibold">
            <span className="material-symbols-outlined text-[14px]">
              {isPartnerOnline ? 'radar' : 'bedtime'}
            </span>

            {isPartnerOnline
              ? `Receiving jobs within ${SERVICE_RADIUS_KM} km`
              : 'Go online to receive jobs'}
          </div>
        </div>

        <PartnerReliability />

        {/* ========================================= */}
        {/* NEW JOB REQUEST */}
        {/* ========================================= */}

        {hasIncomingJob && (
          <section className="relative overflow-hidden bg-white rounded-2xl p-4 shadow-lg border border-[#ffdbcc] animate-in fade-in duration-300">

            <div className="absolute -top-12 -right-12 w-32 h-32 bg-[#ff6a00]/10 rounded-full blur-2xl pointer-events-none" />

            <div className="flex items-center justify-between gap-2 mb-3">

              <span className="flex items-center gap-1.5 text-[11px] font-extrabold tracking-wide text-[#a14000]">

                <span
                  className="material-symbols-outlined text-[18px] animate-bounce"
                  style={{
                    fontVariationSettings:
                      "'FILL' 1"
                  }}
                >
                  notifications_active
                </span>

                NEW JOB REQUEST
              </span>

              <span className="flex items-center gap-1 bg-[#ffdbcc] text-[#a14000] px-2 py-0.5 rounded-full text-xs font-bold font-mono">

                <span className="material-symbols-outlined text-[13px]">
                  timer
                </span>

                {formatTime(incomingCountdown)}
              </span>
            </div>

            <h3 className="font-bold text-base text-[#0b1c30] line-clamp-1">
              {incomingJobDetails.title}
            </h3>

            {incomingJobDetails.isPhoneBooking && <PhoneBookingBadge />}

            <div className="mt-2 space-y-1.5 text-xs text-[#5a4136]">

              <p className="flex items-center gap-1.5">
                <span className="material-symbols-outlined text-[16px] text-[#a14000]">
                  location_on
                </span>

                <span className="font-bold text-[#0b1c30]">
                  {incomingJobDetails.distance} away
                </span>

                • {incomingJobDetails.area}
              </p>

              <p className="flex items-center gap-1.5">
                <span className="material-symbols-outlined text-[16px] text-[#a14000]">
                  schedule
                </span>

                {incomingJobDetails.scheduledAt
                  ? formatRequestTime(incomingJobDetails.scheduledAt)
                  : `Today • ${incomingJobDetails.etaMins} mins to reach`}
              </p>

              {incomingClash && (
                <p className="flex items-center gap-1.5 text-red-500 font-bold">
                  <span className="material-symbols-outlined text-[16px]">
                    event_busy
                  </span>
                  Clashes with your job at {formatRequestTime(incomingClash.start)}
                </p>
              )}

              <p className="flex items-center gap-1.5">
                <span className="material-symbols-outlined text-[16px] text-[#a14000]">
                  payments
                </span>

                Estimated earning

                <span className="font-extrabold text-[#a14000] text-sm">
                  ₹{partnerShareOf(incomingJobDetails)}
                </span>
              </p>
            </div>

            <div className="flex items-center gap-2 mt-4">

              <button
                onClick={declineIncomingJob}
                className="flex-1 py-2.5 px-3 rounded-full bg-slate-100 hover:bg-slate-200 text-slate-600 text-xs font-bold active:scale-95 transition-all"
              >
                Reject
              </button>

              <button
                onClick={handleAcceptJob}
                disabled={acceptingJob}
                className="flex-1 disabled:opacity-60 py-2.5 px-3 rounded-full bg-[#ff6a00] hover:bg-[#a14000] text-white text-xs font-bold active:scale-95 transition-all shadow-md flex items-center justify-center gap-1.5"
              >
                <span className="material-symbols-outlined text-[16px]">
                  check_circle
                </span>

                {acceptingJob ? 'Accepting…' : 'Accept'}
              </button>
            </div>
          </section>
        )}

        {/* ========================================= */}
        {/* TODAY'S OVERVIEW */}
        {/* ========================================= */}

        <section className="space-y-2">

          <div className="px-1 flex items-center justify-between gap-2">
            <h2 className="text-sm font-bold text-[#0b1c30] flex items-center gap-1.5">
              <span className="material-symbols-outlined text-[18px] text-[#ff6a00]">
                insights
              </span>
              Today's Overview
            </h2>

            <button
              type="button"
              onClick={refreshHome}
              disabled={homeRefreshing}
              aria-label="Refresh today's overview"
              title="Refresh today's overview"
              className="flex items-center gap-0.5 px-2.5 py-1 rounded-full bg-[#eff4ff] hover:bg-[#dce9ff] text-[11px] font-bold text-[#a14000] disabled:opacity-60 active:scale-95 transition-all"
            >
              <span className={`material-symbols-outlined text-[15px] ${homeRefreshing ? 'animate-spin' : ''}`}>
                refresh
              </span>
              {homeRefreshing ? 'Refreshing' : 'Refresh'}
            </button>
          </div>

          <div className="grid grid-cols-2 gap-2.5">
            {[
              {
                label: "Today's Earnings",
                value: `₹${Number(partnerStats.todayEarnings || 0).toLocaleString('en-IN')}`,
                icon: 'currency_rupee',
                card: 'bg-gradient-to-br from-[#fff4ec] to-[#ffdbcc] border-[#ffc9ad]',
                iconTone: 'bg-[#ff6a00] text-white',
                valueTone: 'text-[#7b2f00]',
                tab: 'earnings'
              },
              {
                label: 'Jobs Completed',
                value: partnerStats.completedJobs,
                icon: 'task_alt',
                card: 'bg-gradient-to-br from-[#ecfdf5] to-[#c8f7e1] border-[#a7ecd0]',
                iconTone: 'bg-[#00ae78] text-white',
                valueTone: 'text-[#006c49]',
                tab: 'jobs'
              },
              {
                label: 'Rating',
                value: partnerStats.rating,
                icon: 'star',
                card: 'bg-gradient-to-br from-[#fffbeb] to-[#fde9a8] border-[#fbd96b]',
                iconTone: 'bg-amber-500 text-white',
                valueTone: 'text-amber-800',
                tab: 'profile'
              },
              {
                label: 'Service Radius • tap to change',
                value: `${SERVICE_RADIUS_KM} km`,
                onClick: cycleServiceRadius,
                icon: 'radar',
                card: 'bg-gradient-to-br from-[#eef0ff] to-[#dce1ff] border-[#c5ccff]',
                iconTone: 'bg-[#4e5c92] text-white',
                valueTone: 'text-[#05164b]',
                tab: 'services'
              }
            ].map(stat => (
              <button
                key={stat.label}
                onClick={stat.onClick || (() => switchPartnerTab(stat.tab))}
                className={`rounded-2xl p-3 gap-2.5 min-[380px]:p-3.5 min-[380px]:gap-3 shadow-sm border flex items-center text-left active:scale-[0.98] transition-all ${stat.card}`}
              >
                <div className={`w-9 h-9 min-[380px]:w-10 min-[380px]:h-10 rounded-xl flex items-center justify-center shrink-0 shadow-sm ${stat.iconTone}`}>
                  <span
                    className="material-symbols-outlined text-[20px]"
                    style={{
                      fontVariationSettings:
                        "'FILL' 1"
                    }}
                  >
                    {stat.icon}
                  </span>
                </div>

                <div className="min-w-0">
                  <p className={`text-base min-[380px]:text-lg font-extrabold leading-none tabular-nums [overflow-wrap:anywhere] ${stat.valueTone}`}>
                    {stat.value}
                  </p>

                  {/* Wraps rather than cuts off: on a small phone "tap to
                      change" was lost behind an ellipsis */}
                  <p className="text-[10px] font-medium text-slate-600 mt-1 leading-tight">
                    {stat.label}
                  </p>
                </div>
              </button>
            ))}
          </div>
        </section>

        {/* The days and times customers can book them */}
        <PartnerWorkingHours />

        {/* ========================================= */}
        {/* NEXT JOB */}
        {/* ========================================= */}

        <section className="space-y-2">

          <div className="px-1">
            <h2 className="text-sm font-bold text-[#0b1c30] flex items-center gap-1.5">
              <span className="material-symbols-outlined text-[18px] text-[#4e5c92]">
                event_upcoming
              </span>
              Next Job
            </h2>
          </div>

          {nextJob ? (
            <div className="relative overflow-hidden bg-white rounded-2xl p-4 pl-5 shadow-sm border border-slate-100">

              {/* Colour accent strip */}
              <div className="absolute inset-y-0 left-0 w-1.5 bg-gradient-to-b from-[#ff6a00] to-[#a14000]" />

              <div className="flex items-start justify-between gap-3">

                <div className="flex items-start gap-3 min-w-0">

                  <ServiceThumb
                    title={nextJob.title}
                    icon={nextJob.icon}
                    fallbackClassName={nextJob.tone}
                  />

                  <div className="min-w-0">
                    <h3 className="font-bold text-sm text-[#0b1c30] truncate">
                      {nextJob.title}
                    </h3>

                    <p className="text-[11px] text-slate-500 mt-0.5">
                      {[nextJob.day, nextJob.time].filter(Boolean).join(' • ')}
                    </p>

                    <p className="text-[11px] text-slate-500 truncate">
                      {`Customer: ${nextJob.customer}`}
                    </p>

                    {nextJob.status === 'In progress' && (
                      <span className="inline-flex items-center gap-1 mt-1 text-[10px] font-bold text-[#006c49] bg-[#c8f7e1] px-1.5 py-0.5 rounded-full">
                        <span className="w-1.5 h-1.5 rounded-full bg-[#00ae78] animate-pulse" />
                        In progress
                      </span>
                    )}
                  </div>
                </div>

                <span className="font-extrabold text-sm text-[#006c49] bg-[#00ae78]/15 px-2.5 py-1 rounded-full shrink-0">
                  ₹{nextJob.price}
                </span>
              </div>

              <button
                onClick={() => switchPartnerTab('jobs')}
                className="w-full mt-3 py-2.5 rounded-full bg-gradient-to-r from-[#ff6a00] to-[#a14000] hover:opacity-90 text-white text-xs font-bold shadow-md active:scale-95 transition-all flex items-center justify-center gap-1.5"
              >
                View Job
                <span className="material-symbols-outlined text-[16px]">
                  arrow_forward
                </span>
              </button>
            </div>
          ) : (
            <div className="bg-white rounded-2xl p-4 shadow-xs border border-slate-100 text-center">
              <p className="text-xs text-slate-400">
                No upcoming jobs scheduled.
              </p>
            </div>
          )}
        </section>
          </>
        )}

        {partnerTab === 'jobs' && (
          <>
        {/* ========================================= */}
        {/* LIVE GPS */}
        {/* ========================================= */}

        <div className="bg-white rounded-2xl p-4 shadow-xs border border-slate-100 flex items-center justify-between gap-3">

          <div className="flex items-center gap-3 min-w-0">

            <div
              className={`w-9 h-9 rounded-full flex items-center justify-center shrink-0 ${
                isSharingLocation
                  ? 'bg-[#00ae78]/15 text-[#006c49]'
                  : 'bg-slate-100 text-slate-500'
              }`}
            >
              <span className="material-symbols-outlined text-[18px]">
                my_location
              </span>
            </div>

            <div className="min-w-0">

              <p className="text-xs font-bold text-[#0b1c30]">
                Live GPS Sharing
              </p>

              <p className="text-[11px] text-slate-500 leading-snug">

                {!isFirebaseConfigured
                  ? 'Add Firebase keys to .env.local to enable'
                  : isSharingLocation
                  ? partnerLocation
                    ? `Broadcasting (${partnerLocation.lat.toFixed(
                        4
                      )}, ${partnerLocation.lng.toFixed(
                        4
                      )})`
                    : 'Waiting for GPS fix…'
                  : 'Customer sees your real-time location once enabled'}
              </p>
            </div>
          </div>

          <button
            aria-label="Toggle Live GPS Sharing"
            disabled={!isFirebaseConfigured}
            onClick={
              isSharingLocation
                ? stopSharingLocation
                : startSharingLocation
            }
            className={`shrink-0 px-3 py-1.5 rounded-full font-bold text-xs transition-all active:scale-95 border disabled:opacity-40 disabled:cursor-not-allowed ${
              isSharingLocation
                ? 'bg-[#ffdbcc] text-[#a14000] border-[#ffdbcc]'
                : 'bg-[#eff4ff] text-[#0b1c30] border-slate-200'
            }`}
          >
            {isSharingLocation
              ? 'Stop'
              : 'Start'}
          </button>
        </div>

        {!hasIncomingJob && (
          <div className="bg-white rounded-2xl p-4 shadow-xs border border-slate-100 flex items-center gap-3">
            <div className="w-9 h-9 rounded-full bg-[#eff4ff] text-slate-500 flex items-center justify-center shrink-0">
              <span className="material-symbols-outlined text-[18px]">
                inbox
              </span>
            </div>

            <p className="text-[11px] text-slate-500">
              {isPartnerOnline
                ? 'No new job requests right now. New requests nearby will appear here.'
                : 'You are offline. Go online from Home to receive job requests.'}
            </p>
          </div>
        )}

        {hasIncomingJob && (
          <section className="relative overflow-hidden bg-white rounded-2xl p-4 shadow-lg border border-[#ffdbcc] animate-in fade-in duration-300">

            <div className="absolute -top-12 -right-12 w-32 h-32 bg-[#ff6a00]/10 rounded-full blur-2xl pointer-events-none" />

            <div className="flex items-center justify-between bg-[#ffdbcc] rounded-xl px-3 py-2 text-[#7b2f00] mb-3">

              <div className="flex items-center gap-1.5 min-w-0">

                <span
                  className="material-symbols-outlined text-[18px] text-[#a14000] shrink-0 animate-bounce"
                  style={{
                    fontVariationSettings:
                      "'FILL' 1"
                  }}
                >
                  bolt
                </span>

                <span className="text-xs font-bold truncate">
                  New Request Nearby!
                </span>
              </div>

              <div className="flex items-center gap-1 shrink-0 bg-white/90 px-2 py-0.5 rounded-full shadow-2xs text-[#a14000]">

                <span className="material-symbols-outlined text-[13px]">
                  timer
                </span>

                <span className="text-xs font-bold font-mono">
                  {formatTime(
                    incomingCountdown
                  )}
                </span>
              </div>
            </div>

            <div className="flex items-start justify-between gap-2 mb-2">

              <div className="min-w-0">

                <span className="inline-block text-[10px] font-semibold text-[#4e5c92] bg-[#dce1ff]/60 px-2 py-0.5 rounded-md mb-1">
                  {incomingJobDetails.category}
                </span>

                <h3 className="font-bold text-sm text-[#0b1c30] line-clamp-1">
                  {incomingJobDetails.title}
                </h3>

                {incomingJobDetails.isPhoneBooking && <PhoneBookingBadge />}

                <p className="text-xs text-[#5a4136] flex items-center gap-1 mt-0.5">

                  <span className="material-symbols-outlined text-[15px] text-[#a14000]">
                    near_me
                  </span>

                  <span className="font-bold text-[#0b1c30]">
                    {incomingJobDetails.distance}
                  </span>

                  ({incomingJobDetails.etaMins} mins away) •{' '}
                  {incomingJobDetails.area}
                </p>

                {incomingJobDetails.scheduledAt && (
                  <p className="text-xs text-[#5a4136] flex items-center gap-1 mt-0.5">
                    <span className="material-symbols-outlined text-[15px] text-[#a14000]">
                      schedule
                    </span>
                    <span className="font-bold text-[#0b1c30]">
                      {formatRequestTime(incomingJobDetails.scheduledAt)}
                    </span>
                  </p>
                )}

                {(incomingJobDetails.bookedFor || incomingJobDetails.durationMinutes) && (
                  <p className="text-xs text-[#5a4136] flex items-center gap-1 mt-0.5">
                    <span className="material-symbols-outlined text-[15px] text-[#a14000]">
                      {incomingJobDetails.bookedFor?.relation === 'CHILD' ? 'child_care' : 'person'}
                    </span>
                    <span className="font-bold text-[#0b1c30]">
                      {incomingJobDetails.bookedFor
                        ? `For the customer's ${bookedForSummary(
                            incomingJobDetails.bookedFor,
                            incomingJobDetails.durationMinutes
                          ).toLowerCase()}`
                        : bookedForSummary(null, incomingJobDetails.durationMinutes)}
                    </span>
                  </p>
                )}

                {incomingClash && (
                  <p className="text-xs text-red-500 font-bold flex items-center gap-1 mt-0.5">
                    <span className="material-symbols-outlined text-[15px]">
                      event_busy
                    </span>
                    Clashes with your job at {formatRequestTime(incomingClash.start)}
                  </p>
                )}
              </div>

              <div className="text-right shrink-0 bg-[#eff4ff] px-2.5 py-1 rounded-xl">

                <p className="text-[10px] text-slate-400 font-medium">
                  Est. Payout
                </p>

                <p className="text-base font-extrabold text-[#a14000]">
                  ₹{partnerShareOf(incomingJobDetails)}
                </p>
              </div>
            </div>

            <div className="flex items-center justify-between p-2.5 bg-[#eff4ff] rounded-xl mb-3">

              <div className="flex items-center gap-2 min-w-0">

                <div className="w-8 h-8 rounded-full overflow-hidden shrink-0">
                  {incomingJobDetails.customerAvatar ? (
                    <img
                      className="w-full h-full object-cover"
                      alt={`Customer ${incomingJobDetails.customerName}`}
                      src={incomingJobDetails.customerAvatar}
                    />
                  ) : (
                    <span className="w-full h-full bg-[#ffdbcc] text-[#a14000] flex items-center justify-center text-xs font-bold">
                      {(incomingJobDetails.customerName || 'C').trim().charAt(0).toUpperCase()}
                    </span>
                  )}
                </div>

                <div className="min-w-0">

                  <p className="text-xs font-bold text-[#0b1c30] truncate">
                    {incomingJobDetails.customerName}
                  </p>

                  <div className="flex items-center gap-1 text-[10px] text-slate-500">

                    <span
                      className="material-symbols-outlined text-[13px] text-amber-500"
                      style={{
                        fontVariationSettings:
                          "'FILL' 1"
                      }}
                    >
                      star
                    </span>

                    <span className="font-bold text-[#0b1c30]">
                      {Number(incomingJobDetails.customerRating || 0).toFixed(2)}
                    </span>

                    <span>
                      • Verified Resident
                    </span>
                  </div>
                </div>
              </div>

              <span className="text-[10px] text-[#006c49] bg-[#00ae78]/15 px-2 py-0.5 rounded-full font-bold shrink-0">
                Cash / UPI
              </span>
            </div>

            <div className="flex items-center gap-2">

              <button
                onClick={declineIncomingJob}
                className="flex-1 py-2.5 px-3 rounded-full bg-slate-100 hover:bg-slate-200 text-slate-600 text-xs font-bold active:scale-95 transition-all text-center"
              >
                Decline
              </button>

              <button
                onClick={handleAcceptJob}
                disabled={acceptingJob}
                className="flex-[2] disabled:opacity-60 py-2.5 px-3 rounded-full bg-[#ff6a00] hover:bg-[#a14000] text-white text-xs font-bold active:scale-95 transition-all shadow-md flex items-center justify-center gap-1.5"
              >
                <span className="material-symbols-outlined text-[16px]">
                  check_circle
                </span>

                <span>
                  {acceptingJob
                    ? 'Accepting…'
                    : `Accept Job (Earn ₹${partnerShareOf(incomingJobDetails)})`}
                </span>
              </button>
            </div>
          </section>
        )}

        {jobDiagnosis && activeOrder.currentStep <= 4 && (
          <section className="bg-white rounded-2xl p-4 border border-[#ffdbcc] flex flex-col gap-3">
            <div className="flex items-start gap-3">
              <div className="w-9 h-9 rounded-full bg-[#ffdbcc] text-[#a14000] flex items-center justify-center shrink-0">
                <span className="material-symbols-outlined text-[18px]">
                  auto_awesome
                </span>
              </div>

              <div className="min-w-0 flex-1">
                <p className="text-xs font-bold text-[#0b1c30]">
                  GigEzee AI read the customer's photo
                </p>
                <p className="text-[11px] text-slate-600" data-no-translate>
                  {jobDiagnosis.appliance}
                </p>
              </div>

              {jobDiagnosis.urgency && (
                <span
                  className={`shrink-0 px-2 py-0.5 rounded-full text-[10px] font-bold ${urgencyInfo(jobDiagnosis.urgency).tone}`}
                >
                  {urgencyInfo(jobDiagnosis.urgency).label}
                </span>
              )}
            </div>

            {jobDiagnosis.safety_warning && (
              <div className="flex items-start gap-2 p-2.5 rounded-xl bg-red-50">
                <span
                  className="material-symbols-outlined text-red-600 text-[18px] shrink-0"
                  style={{ fontVariationSettings: "'FILL' 1" }}
                >
                  warning
                </span>
                <p className="text-[11px] text-red-700 leading-relaxed">
                  {jobDiagnosis.safety_warning}
                </p>
              </div>
            )}

            <div className="flex items-start gap-3">
              {diagnosisPhotoUrl(jobDiagnosis) && (
                <a
                  href={diagnosisPhotoUrl(jobDiagnosis)}
                  target="_blank"
                  rel="noreferrer"
                  className="shrink-0"
                >
                  <img
                    src={diagnosisPhotoUrl(jobDiagnosis)}
                    alt="What the customer photographed"
                    className="w-24 aspect-[4/3] object-contain bg-slate-50"
                  />
                </a>
              )}

              <div className="min-w-0 flex-1">
                <p className="text-[11px] text-[#0b1c30] leading-relaxed" data-no-translate>
                  {jobDiagnosis.summary_for_partner}
                </p>

                {jobDiagnosis.member_note && (
                  <p className="text-[11px] text-slate-500 mt-1.5 italic" data-no-translate>
                    {`"${jobDiagnosis.member_note}"`}
                  </p>
                )}
              </div>
            </div>

            <div className="flex flex-col gap-1.5">
              <p className="text-[11px] font-bold text-[#0b1c30]">
                Likely causes to check
              </p>

              {jobDiagnosis.likely_causes?.map((cause, index) => (
                <div
                  key={cause.cause}
                  className="flex items-start gap-2 text-[11px] text-slate-600"
                >
                  <span className="font-bold text-[#a14000] shrink-0">
                    {`${index + 1}.`}
                  </span>
                  <span data-no-translate>
                    {cause.cause}
                    <span className="text-slate-400">
                      {` · ${likelihoodLabel(cause.likelihood)}`}
                    </span>
                  </span>
                </div>
              ))}
            </div>

            <p className="text-[10px] text-slate-400 leading-relaxed">
              This is the AI's reading of a photo, not a confirmed fault.
              Check it yourself on arrival and tell the customer what you
              find before starting work.
            </p>
          </section>
        )}

        {activeOrder.bookedFor?.name &&
          activeOrder.currentStep >= 3 &&
          activeOrder.currentStep <= 4 && (
            <section className="bg-[#eff4ff] rounded-2xl p-4 border border-[#dce1ff] flex flex-col gap-3">
              <div className="flex items-start gap-3">
                <div className="w-9 h-9 rounded-full bg-[#dce1ff] text-[#4e5c92] flex items-center justify-center shrink-0">
                  <span className="material-symbols-outlined text-[18px]">
                    {activeOrder.bookedFor.relation === 'CHILD' ? 'child_care' : 'person'}
                  </span>
                </div>

                <div className="min-w-0">
                  <p className="text-xs font-bold text-[#0b1c30]">
                    <span>You'll be meeting</span>{' '}
                    <span data-no-translate>{activeOrder.bookedFor.name}</span>
                  </p>
                  <p className="text-[11px] text-slate-600">
                    {bookedForSummary(activeOrder.bookedFor, activeOrder.durationMinutes)}
                    {' · '}
                    {`Booked by ${activeOrder.customerName || 'the customer'}`}
                  </p>
                  {activeOrder.area && (
                    <p className="text-[11px] text-slate-600 mt-0.5" data-no-translate>
                      {activeOrder.area}
                    </p>
                  )}
                </div>
              </div>

              {activeOrder.bookedFor.notes && (
                <p className="text-[11px] text-[#0b1c30] bg-white rounded-xl p-2.5 whitespace-pre-line" data-no-translate>
                  {activeOrder.bookedFor.notes}
                </p>
              )}

              <p className="text-[11px] text-slate-600">
                {activeOrder.currentStep === 3
                  ? `When you arrive, call ${activeOrder.customerName || 'the customer'} for the arrival code. It is on their phone, not with the person at home.`
                  : `When you finish, give ${activeOrder.customerName || 'the customer'} the completion code over the phone.`}
              </p>

              <div className="flex gap-2">
                {activeOrder.customerPhone && (
                  <a
                    href={`tel:${activeOrder.customerPhone}`}
                    className="flex-1 py-2.5 rounded-xl bg-[#ff6a00] hover:bg-[#a14000] text-white text-xs font-bold text-center active:scale-95 transition-all"
                  >
                    {`Call ${(activeOrder.customerName || 'customer').split(' ')[0]}`}
                  </a>
                )}

                {activeOrder.bookedFor.phone && (
                  <a
                    href={`tel:${activeOrder.bookedFor.phone}`}
                    className="flex-1 py-2.5 rounded-xl bg-white border border-slate-200 text-[#0b1c30] text-xs font-bold text-center active:scale-95 transition-all"
                  >
                    {`Call ${activeOrder.bookedFor.name.split(' ')[0]}`}
                  </a>
                )}
              </div>
            </section>
          )}

        {isPhoneBooking &&
          activeOrder.currentStep >= 3 &&
          activeOrder.currentStep <= 4 && (
            <section className="bg-[#fff8f4] rounded-2xl p-4 border border-[#ffdbcc] flex flex-col gap-3">
              <div className="flex items-start gap-3">
                <div className="w-9 h-9 rounded-full bg-[#ffdbcc] text-[#a14000] flex items-center justify-center shrink-0">
                  <span className="material-symbols-outlined text-[18px]">call</span>
                </div>

                <div className="min-w-0">
                  <p className="text-xs font-bold text-[#0b1c30]">Phone booking • Cash</p>
                  <p className="text-[11px] text-slate-600">
                    {`This customer booked by phone and has no app. Call them for the exact address. They pay ₹${activeOrder.totalAmount} in cash after the work.`}
                  </p>
                </div>
              </div>

              {activeOrder.customerPhone && (
                <a
                  href={`tel:${activeOrder.customerPhone}`}
                  className="w-full py-2.5 rounded-xl bg-[#ff6a00] hover:bg-[#a14000] text-white text-xs font-bold text-center active:scale-95 transition-all"
                >
                  <span data-no-translate>{`Call ${activeOrder.customerPhone}`}</span>
                </a>
              )}
            </section>
          )}

        {serverCodes &&
          activeOrder.currentStep >= 3 &&
          activeOrder.currentStep <= 4 && (
            <PartnerJobPanel
              order={activeOrder}
              showToast={showToast}
              onFinalPhoto={(file) => submitRepairPhoto(file)}
            />
          )}

        {!serverCodes &&
          activeOrder.currentStep >= 3 &&
  activeOrder.currentStep < 4 && (
          <section className="bg-white rounded-2xl p-4 shadow-xs border border-slate-100 space-y-3">

            <div className="flex items-center gap-2">

              <div className="w-9 h-9 rounded-full bg-[#ffdbcc] text-[#a14000] flex items-center justify-center shrink-0">
                <span className="material-symbols-outlined text-[18px]">
                  pin
                </span>
              </div>

              <div className="min-w-0">

                <p className="text-xs font-bold text-[#0b1c30]">
                  Verify Arrival Code
                </p>

                <p className="text-[11px] text-slate-500 truncate">
                  Ask the customer for their 4-digit code to start the job
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2">

              <input
                value={arrivalInput}
                onChange={(e) =>
                  setArrivalInput(
                    e.target.value
                      .replace(/\D/g, '')
                      .slice(0, 4)
                  )
                }
                placeholder="Enter code"
                inputMode="numeric"
                className="flex-1 rounded-xl border border-slate-200 bg-[#f8f9ff] px-3 py-2.5 text-sm font-mono tracking-widest text-[#0b1c30] focus:outline-none focus:ring-2 focus:ring-[#ff6a00]/40"
              />

              <button
                onClick={handleVerifyArrival}
                disabled={
                  arrivalInput.length !== 4
                }
                className="shrink-0 px-4 py-2.5 rounded-xl bg-[#ff6a00] hover:bg-[#a14000] disabled:bg-slate-200 disabled:text-slate-400 text-white text-xs font-bold active:scale-95 transition-all"
              >
                Verify & Start
              </button>
            </div>
          </section>
        )}

        {activeOrder.currentStep === 4 &&
          !serverCodes &&
          !isPhoneBooking &&
          activeOrder.completionOtp &&
          canShareCompletionCode && (
            <section className="bg-white rounded-2xl p-4 shadow-xs border border-slate-100 flex items-center justify-between gap-3">

              <div className="flex items-center gap-3 min-w-0">

                <div className="w-9 h-9 rounded-full bg-[#6ffbbe]/40 text-[#006c49] flex items-center justify-center shrink-0">
                  <span className="material-symbols-outlined text-[18px]">
                    task_alt
                  </span>
                </div>

                <div className="min-w-0">

                  <p className="text-xs font-bold text-[#0b1c30]">
                    Share Completion Code
                  </p>

                  <p className="text-[11px] text-slate-500 truncate">
                    Give this code to the customer once the job is done
                    {completionSecondsLeft != null && (
                      <span> · <span>changes in</span> {completionSecondsLeft}s</span>
                    )}
                  </p>
                </div>
              </div>

              <div className="shrink-0 bg-[#eff4ff] px-3 py-1.5 rounded-xl border border-slate-200">

                <span className="text-base tracking-widest text-[#a14000] font-extrabold font-mono">
                  {activeOrder.completionOtp}
                </span>
              </div>
            </section>
          )}

        {activeOrder.currentStep === 4 && (
          <section className="bg-white rounded-2xl p-4 shadow-xs border border-slate-100 flex flex-col gap-3">

            <div className="flex items-center gap-3">

              <div className="w-9 h-9 rounded-full bg-amber-100 text-amber-600 flex items-center justify-center shrink-0">
                <span className="material-symbols-outlined text-[18px]">
                  build
                </span>
              </div>

              <div className="min-w-0">
                <p className="text-xs font-bold text-[#0b1c30]">
                  Extra Parts Cost
                </p>

                <p className="text-[11px] text-slate-500">
                  {isPhoneBooking
                    ? `Show the customer the part, then ask them to call ${phoneBookingNumber || "GigEzee's phone booking number"} to approve it.`
                    : 'Need a costly component? Send the estimate for the customer to approve.'}
                </p>
              </div>
            </div>

            {extraChargeList.length > 0 && (
              <div className="space-y-1.5">
                {extraChargeList.map(([chargeId, charge]) => (
                  <div
                    key={chargeId}
                    className="flex items-center justify-between gap-2 bg-[#f8f9ff] rounded-xl px-3 py-2"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      {safePhotoLink(charge.photoUrl) && (
                        <img
                          src={safePhotoLink(charge.photoUrl)}
                          alt={charge.item}
                          className="w-10 aspect-[4/3] object-contain bg-slate-50 shrink-0"
                        />
                      )}

                      <span className="text-xs text-[#0b1c30] truncate">
                        {charge.item} • ₹{charge.amount}
                      </span>
                    </div>

                    <span
                      className={`shrink-0 text-[10px] font-bold px-2 py-0.5 rounded-full ${EXTRA_CHARGE_STATUS[charge.status]?.tone || 'bg-slate-100 text-slate-500'}`}
                    >
                      {EXTRA_CHARGE_STATUS[charge.status]?.label || charge.status}
                    </span>
                  </div>
                ))}
              </div>
            )}

            <div className="flex gap-2">
              <input
                value={extraItem}
                onChange={(e) => setExtraItem(e.target.value)}
                placeholder="Part (e.g. Capacitor)"
                className="flex-1 min-w-0 rounded-xl border border-slate-200 bg-[#f8f9ff] px-3 py-2.5 text-xs text-[#0b1c30] focus:outline-none focus:ring-2 focus:ring-[#ff6a00]/40"
              />

              <input
                value={extraAmount}
                onChange={(e) =>
                  setExtraAmount(
                    e.target.value.replace(/\D/g, '').slice(0, 6)
                  )
                }
                placeholder="₹ Amount"
                inputMode="numeric"
                className="w-24 rounded-xl border border-slate-200 bg-[#f8f9ff] px-3 py-2.5 text-xs text-[#0b1c30] focus:outline-none focus:ring-2 focus:ring-[#ff6a00]/40"
              />
            </div>

            <label className="flex items-center gap-2 rounded-xl border border-dashed border-slate-300 bg-[#f8f9ff] px-3 py-2 text-xs text-slate-500 cursor-pointer">
              <span className="material-symbols-outlined text-[18px] text-[#a14000]">
                photo_camera
              </span>

              <span className="flex-1 min-w-0 truncate">
                {extraPhoto ? extraPhoto.name : 'Add a photo of the part (optional)'}
              </span>

              {extraPhoto && (
                <button
                  type="button"
                  aria-label="Remove photo"
                  onClick={(e) => {
                    e.preventDefault();
                    setExtraPhoto(null);
                  }}
                  className="material-symbols-outlined text-[16px] text-slate-400"
                >
                  close
                </button>
              )}

              <input
                type="file"
                accept="image/*"
                capture="environment"
                className="hidden"
                onChange={(e) => {
                  setExtraPhoto(e.target.files?.[0] || null);
                  e.target.value = '';
                }}
              />
            </label>

            <button
              onClick={handleRequestExtraCharge}
              disabled={!extraItem.trim() || !extraAmount || isSendingExtra}
              className="w-full py-2.5 rounded-xl bg-[#ff6a00] hover:bg-[#a14000] disabled:bg-slate-200 disabled:text-slate-400 text-white text-xs font-bold active:scale-95 transition-all"
            >
              {isSendingExtra ? 'Sending…' : 'Send for Approval'}
            </button>
          </section>
        )}

        {activeOrder.currentStep === 4 && !serverCodes && (
          <section className="bg-white rounded-2xl p-4 shadow-xs border border-slate-100 flex flex-col gap-3">

            <div className="flex items-center gap-3">

              <div className="w-9 h-9 rounded-full bg-[#eff4ff] text-[#a14000] flex items-center justify-center shrink-0">
                <span className="material-symbols-outlined text-[18px]">
                  add_a_photo
                </span>
              </div>

              <div className="min-w-0">
                <p className="text-xs font-bold text-[#0b1c30]">
                  Repair Photo
                </p>

                <p className="text-[11px] text-slate-500">
                  {isPhoneBooking
                    ? 'Show this photo to the customer before collecting cash. GigEzee keeps it as proof of the work.'
                    : activeOrder.repairPhotoUrl
                    ? 'The customer can see this with the final bill.'
                    : 'Take a photo of the finished work. The customer sees it with the bill before paying.'}
                </p>
              </div>
            </div>

            {activeOrder.repairPhotoUrl && (
              <img
                src={safePhotoLink(activeOrder.repairPhotoUrl)}
                alt="Finished repair"
                className="w-full max-h-48 object-contain bg-slate-50"
              />
            )}

            <label
              className={`w-full py-2.5 rounded-xl text-xs font-bold text-center cursor-pointer active:scale-95 transition-all ${
                activeOrder.repairPhotoUrl
                  ? 'border border-slate-200 text-[#0b1c30] bg-white'
                  : 'bg-[#ff6a00] hover:bg-[#a14000] text-white'
              } ${isUploadingRepair ? 'opacity-60 pointer-events-none' : ''}`}
            >
              {isUploadingRepair
                ? 'Uploading…'
                : activeOrder.repairPhotoUrl
                ? 'Retake Photo'
                : 'Upload Repair Photo'}

              <input
                type="file"
                accept="image/*"
                capture="environment"
                className="hidden"
                onChange={handleRepairPhoto}
              />
            </label>

            {!canShareCompletionCode && (
              <p className="text-[11px] font-medium text-amber-700">
                {isPhoneBooking
                  ? hasPendingExtraCharge
                    ? 'Cash collection opens once the customer approves or declines the extra parts cost by phone.'
                    : 'Cash collection opens once the repair photo is uploaded.'
                  : hasPendingExtraCharge
                  ? 'The completion code appears once the customer answers the extra parts cost.'
                  : 'The completion code appears once the repair photo is uploaded.'}
              </p>
            )}
          </section>
        )}

        {isPhoneBooking &&
          activeOrder.currentStep === 4 &&
          canShareCompletionCode && (
            <section className="bg-white rounded-2xl p-4 shadow-xs border border-[#6ffbbe]/60 flex flex-col gap-3">
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3 min-w-0">
                  <div className="w-9 h-9 rounded-full bg-[#6ffbbe]/40 text-[#006c49] flex items-center justify-center shrink-0">
                    <span className="material-symbols-outlined text-[18px]">payments</span>
                  </div>

                  <div className="min-w-0">
                    <p className="text-xs font-bold text-[#0b1c30]">Collect Cash</p>
                    <p className="text-[11px] text-slate-500">
                      Take the full amount, then confirm to finish the job
                    </p>
                  </div>
                </div>

                <span className="shrink-0 text-lg font-extrabold text-[#006c49]">
                  ₹{activeOrder.totalAmount}
                </span>
              </div>

              <button
                onClick={handleCashReceived}
                disabled={isRecordingCash}
                className="w-full py-2.5 rounded-xl bg-[#006c49] hover:bg-[#005237] disabled:opacity-60 text-white text-xs font-bold active:scale-95 transition-all"
              >
                {isRecordingCash ? 'Recording…' : 'Cash Received'}
              </button>
            </section>
          )}

        {!isPhoneBooking && activeOrder.currentStep >= 3 && (
          <PartnerReportProblem order={activeOrder} showToast={showToast} />
        )}

        {/* Only with a job: the chat is the one for that booking */}
        {!isPhoneBooking && activeOrder?.orderId && (
        <button
          onClick={() => {
            setChatPartner({
              name: activeOrder?.customerName || 'GigEzee Customer',
              avatar: activeOrder?.customerAvatar || '',
              customerId: activeOrder?.customerId
            });
            setIsChatOpen(true);
          }}
          className="w-full flex items-center justify-between gap-3 bg-white rounded-2xl p-4 shadow-xs border border-slate-100 active:scale-[0.99] transition-all"
        >
          <div className="flex items-center gap-3 min-w-0">

            <div className="w-9 h-9 rounded-full bg-[#eff4ff] text-[#a14000] flex items-center justify-center shrink-0">
              <span className="material-symbols-outlined text-[18px]">
                chat_bubble
              </span>
            </div>

            <div className="min-w-0 text-left">

              <p className="text-xs font-bold text-[#0b1c30]">
                Message Customer
              </p>

              <p className="text-[11px] text-slate-500 truncate">
                Order {activeOrder.orderId} •{' '}
                {activeOrder.serviceTitle}
              </p>
            </div>
          </div>

          <span className="material-symbols-outlined text-[18px] text-slate-400">
            chevron_right
          </span>
        </button>
        )}

        {activeOrder.bookingStatus === 'ACCEPTED' && (
          <div className="bg-white rounded-2xl shadow-xs border border-slate-100 overflow-hidden">

            {/* Job map: you (live GPS) and the customer, with the road route */}
            {activeOrder.currentStep === 3 && destinationCoords && (
              <div className="relative h-48">
                <LiveMap
                  partnerLocation={partnerLocation}
                  destination={destinationCoords}
                  route={liveRoute?.path}
                  interactive
                />

                <div className="absolute left-2 top-2 z-10 bg-white/95 rounded-xl px-2.5 py-1.5 shadow-sm pointer-events-none">
                  <p className="text-[11px] font-bold text-[#0b1c30]">
                    {liveEtaMinutes != null
                      ? `${liveEtaMinutes} min • ${liveDistanceKm.toFixed(1)} km`
                      : isSharingLocation
                      ? 'Finding your location…'
                      : 'Turn on Live GPS to see your route'}
                  </p>
                </div>
              </div>
            )}

            <button
              onClick={openNavigationToCustomer}
              className="w-full flex items-center justify-between gap-3 p-4 active:scale-[0.99] transition-all"
            >
              <div className="flex items-center gap-3 min-w-0">

                <div className="w-9 h-9 rounded-full bg-[#ff6a00]/15 text-[#a14000] flex items-center justify-center shrink-0">
                  <span className="material-symbols-outlined text-[18px]">
                    navigation
                  </span>
                </div>

                <div className="min-w-0 text-left">

                  <p className="text-xs font-bold text-[#0b1c30]">
                    Navigate to Customer
                  </p>

                  <p className="text-[11px] text-slate-500 truncate">
                    {activeOrder.customerLat != null
                      ? 'Turn-by-turn directions in Google Maps'
                      : `Directions to ${activeOrder.area || 'customer area'}`}
                  </p>
                </div>
              </div>

              <span className="material-symbols-outlined text-[18px] text-slate-400">
                open_in_new
              </span>
            </button>
          </div>
        )}

        <section className="space-y-2 pt-1">

          <div className="flex items-center justify-between px-1">

            <h2 className="text-sm font-bold text-[#0b1c30]">
              Scheduled Ahead
            </h2>

            <button
              onClick={() => setCalendarOpen(true)}
              className="text-xs text-[#a14000] font-bold hover:underline"
            >
              View Calendar
            </button>
          </div>

          <div className="space-y-2">
            {scheduledJobs.length === 0 && (
              <div className="bg-white rounded-2xl p-4 shadow-xs border border-slate-100 text-center">
                <p className="text-xs text-slate-400">
                  No accepted jobs yet. Jobs you accept will appear here.
                </p>
              </div>
            )}

            {scheduledJobs.map(job => (
              <div
                key={job.id}
                className="bg-white rounded-2xl p-3.5 shadow-xs border border-slate-100 flex items-start justify-between gap-3"
              >

                <div className="flex items-start gap-3 min-w-0">

                  <ServiceThumb
                    title={job.title}
                    icon={job.icon}
                    fallbackClassName={job.tone}
                  />

                  <div className="min-w-0">

                    <div className="flex items-center gap-1.5">

                      <span className="bg-[#eff4ff] text-[#0b1c30] text-[10px] px-2 py-0.5 rounded-full font-bold">
                        {[job.day, job.time].filter(Boolean).join(', ')}
                      </span>

                      <span className="text-[10px] text-[#006c49] font-semibold flex items-center gap-0.5">

                        <span className="w-1.5 h-1.5 rounded-full bg-[#00ae78]" />

                        {job.status}
                      </span>

                      {clashingJobIds.has(job.id) && (
                        <span className="text-[10px] bg-red-50 text-red-500 px-1.5 py-0.5 rounded-full font-bold">
                          Clash
                        </span>
                      )}
                    </div>

                    <h4 className="font-bold text-xs text-[#0b1c30] mt-1 truncate">
                      {job.title}
                    </h4>

                    <p className="text-[11px] text-slate-500 truncate">
                      Customer: {job.customer} • {job.address}
                    </p>
                  </div>
                </div>

                <span className="font-extrabold text-xs text-[#a14000] shrink-0">
                  ₹{job.price}
                </span>
              </div>
            ))}
          </div>
        </section>
          </>
        )}

        {partnerTab === 'services' && (
          <>
        <section className="space-y-2 pt-1">

          <div className="flex items-center justify-between px-1">

            <div>
              <h2 className="text-sm font-bold text-[#0b1c30]">
                My Services
              </h2>

              <p className="text-[10px] text-slate-400 mt-0.5">
                Services you currently offer
              </p>
            </div>

            <button
              onClick={openAddServiceModal}
              className="flex items-center gap-1 px-3 py-1.5 rounded-full bg-[#ff6a00] hover:bg-[#a14000] text-white text-xs font-bold active:scale-95 transition-all shadow-sm"
            >
              <span className="material-symbols-outlined text-[15px]">
                add
              </span>

              Add Service
            </button>
          </div>

          {servicesLoading ? (
            <div className="bg-white rounded-2xl p-5 shadow-xs border border-slate-100 flex items-center justify-center">

              <div className="flex items-center gap-2 text-xs text-slate-500">

                <span className="material-symbols-outlined text-[18px] animate-spin">
                  progress_activity
                </span>

                Loading your services...
              </div>
            </div>
          ) : partnerServices.length === 0 ? (
            <div className="bg-white rounded-2xl p-5 shadow-xs border border-slate-100 text-center">

              <div className="w-11 h-11 mx-auto rounded-full bg-[#eff4ff] text-[#a14000] flex items-center justify-center mb-2">

                <span className="material-symbols-outlined text-[22px]">
                  handyman
                </span>
              </div>

              <p className="text-sm font-bold text-[#0b1c30]">
                No services added yet
              </p>

              <p className="text-[11px] text-slate-500 mt-1">
                Add the services you provide to start receiving matching jobs.
              </p>

              <button
                onClick={openAddServiceModal}
                className="mt-3 px-4 py-2 rounded-full bg-[#eff4ff] text-[#a14000] text-xs font-bold border border-slate-200 active:scale-95 transition-all"
              >
                Add Your First Service
              </button>
            </div>
          ) : (
            <div className="space-y-2">

              {partnerServices.map(
                (partnerService) => {

                  const service =
                    getServiceDetails(
                      partnerService.service_id
                    );

                  const title =
                    service?.title ||
                    'Unknown Service';

                  const category =
                    service?.category ||
                    'General';

                  const price =
                    getServicePrice(
                      partnerService
                    );

                  return (
                    <div
                      key={partnerService.id}
                      className="bg-white rounded-2xl p-3.5 shadow-xs border border-slate-100"
                    >

                      <div className="flex items-start justify-between gap-3">

                        <div className="flex items-start gap-3 min-w-0">

                          <ServiceThumb
                            title={title}
                            icon={service?.icon || 'handyman'}
                          />

                          <div className="min-w-0">

                            <div className="flex items-center gap-1.5">

                              <h3 className="text-xs font-bold text-[#0b1c30] truncate">
                                {title}
                              </h3>

                              {partnerService.is_active && (
                                <span className="text-[9px] px-1.5 py-0.5 rounded-full bg-[#00ae78]/15 text-[#006c49] font-bold shrink-0">
                                  ACTIVE
                                </span>
                              )}
                            </div>

                            <p className="text-[10px] text-slate-400 mt-0.5">
                              {category}
                            </p>

                            <div className="flex items-center gap-3 mt-2">

                              <span className="flex items-center gap-1 text-[10px] text-slate-500">

                                <span className="material-symbols-outlined text-[13px]">
                                  work_history
                                </span>

                                {partnerService.experience_years}{' '}
                                {partnerService.experience_years ===
                                1
                                  ? 'year'
                                  : 'years'}
                              </span>

                              <span className="flex items-center gap-1 text-[10px] font-bold text-[#a14000]">

                                <span className="material-symbols-outlined text-[13px]">
                                  currency_rupee
                                </span>

                                ₹{price}
                              </span>
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center gap-1 shrink-0">

                          <button
                            onClick={() =>
                              openEditServiceModal(
                                partnerService
                              )
                            }
                            className="w-8 h-8 rounded-full bg-[#eff4ff] text-[#4e5c92] flex items-center justify-center hover:bg-[#dce9ff] active:scale-95 transition-all"
                            title="Edit service"
                          >
                            <span className="material-symbols-outlined text-[16px]">
                              edit
                            </span>
                          </button>

                          <button
                            onClick={() =>
                              handleRemoveService(
                                partnerService
                              )
                            }
                            className="w-8 h-8 rounded-full bg-red-50 text-red-500 flex items-center justify-center hover:bg-red-100 active:scale-95 transition-all"
                            title="Remove service"
                          >
                            <span className="material-symbols-outlined text-[16px]">
                              delete
                            </span>
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                }
              )}
            </div>
          )}
        </section>
          </>
        )}

        {partnerTab === 'earnings' && (
          <>
        <section className="space-y-2">

          <div className="flex items-center justify-between px-1">

            <h2 className="text-sm font-bold text-[#0b1c30]">
              Earnings & Overview
            </h2>

            <button
              type="button"
              onClick={refreshEarnings}
              disabled={earningsRefreshing}
              aria-label="Refresh earnings"
              title="Refresh earnings"
              className="flex items-center gap-0.5 px-2.5 py-1 rounded-full bg-[#eff4ff] hover:bg-[#dce9ff] text-[11px] font-bold text-[#a14000] disabled:opacity-60 active:scale-95 transition-all"
            >
              <span className={`material-symbols-outlined text-[15px] ${earningsRefreshing ? 'animate-spin' : ''}`}>
                refresh
              </span>
              {earningsRefreshing ? 'Refreshing' : 'Refresh'}
            </button>
          </div>

          <div className="grid grid-cols-2 gap-2.5">

            <div className="bg-white rounded-2xl p-3.5 shadow-xs border border-slate-100 flex flex-col justify-between">

              <div className="flex items-center justify-between text-slate-400">

                <span className="text-[11px] font-semibold text-slate-500">
                  Today's Earnings
                </span>

                <div className="w-7 h-7 rounded-full bg-[#ffdbcc] flex items-center justify-center text-[#a14000]">

                  <span className="material-symbols-outlined text-[16px]">
                    currency_rupee
                  </span>
                </div>
              </div>

              <div className="mt-2">

                <span className="text-2xl font-extrabold text-[#0b1c30] leading-none">
                  ₹{partnerStats.todayEarnings}
                </span>

                <p className="text-[11px] text-[#006c49] font-medium mt-1 flex items-center gap-1">

                  <span className="material-symbols-outlined text-[13px]">
                    task_alt
                  </span>

                  {partnerStats.completedJobs}{' '}
                  jobs completed
                </p>
              </div>
            </div>

            <div className="bg-white rounded-2xl p-3.5 shadow-xs border border-slate-100 flex flex-col justify-between">

              <div className="flex items-center justify-between text-slate-400">

                <span className="text-[11px] font-semibold text-slate-500">
                  Rating & Trust
                </span>

                <div className="w-7 h-7 rounded-full bg-amber-100 flex items-center justify-center text-amber-600">

                  <span
                    className="material-symbols-outlined text-[16px]"
                    style={{
                      fontVariationSettings:
                        "'FILL' 1"
                    }}
                  >
                    star
                  </span>
                </div>
              </div>

              <div className="mt-2">

                <div className="flex items-baseline gap-1">

                  <span className="text-2xl font-extrabold text-[#0b1c30] leading-none">
                    {partnerStats.rating}
                  </span>

                  <span
                    className="material-symbols-outlined text-[#ff6a00] text-[16px]"
                    style={{
                      fontVariationSettings:
                        "'FILL' 1"
                    }}
                  >
                    star
                  </span>
                </div>

                <p className="text-[11px] text-slate-400 mt-1 truncate">
                  {partnerStats.reviews} reviews
                </p>
              </div>
            </div>

            <div className="col-span-2 bg-[#1b2a5e] text-white rounded-2xl p-4 shadow-sm flex items-center justify-between border border-slate-700">

              <div className="min-w-0">

                <p className="text-[11px] text-[#dce1ff] opacity-90">
                  This Week's Earnings
                </p>

                <div className="flex items-baseline gap-2 mt-0.5">

                  <span className="text-xl font-bold tracking-tight">
                    ₹{partnerStats.weeklyBalance}
                  </span>

                  <span className="text-[10px] text-[#dce1ff]/80">
                    Withdraw it from Payouts below
                  </span>
                </div>
              </div>

              <button
                onClick={() =>
                  setPayoutSetupOpen(true)
                }
                className="bg-[#ff6a00] hover:bg-[#a14000] text-white px-3.5 py-2 rounded-full text-xs font-bold active:scale-95 transition-all shrink-0 flex items-center gap-1 shadow-md"
              >
                <span className="material-symbols-outlined text-[15px]">
                  account_balance
                </span>

                Bank account
              </button>
            </div>
          </div>
        </section>

        <PartnerPayouts
          setupOpen={payoutSetupOpen}
          onSetupOpenChange={setPayoutSetupOpen}
          refreshKey={earningsRefreshKey}
        />
          </>
        )}

        {partnerTab === 'profile' && (
          <>
        {/* ========================================= */}
        {/* PARTNER PROFILE */}
        {/* ========================================= */}

        <div className="bg-white rounded-2xl p-4 shadow-xs border border-slate-100 flex items-center gap-3">
          <Avatar
            src={partnerProfile?.avatar}
            name={partnerProfile?.name || 'Partner'}
            className="w-16 h-16 rounded-2xl shrink-0"
            textClassName="text-2xl"
          />

          <div className="min-w-0 flex-1">
            <h2 className="text-sm font-bold text-[#0b1c30] truncate">
              {partnerProfile?.name || 'Partner'}
            </h2>

            <p className="text-xs text-slate-500 truncate">
              {partnerProfile?.email}
            </p>

            <p className="text-xs text-slate-500 truncate">
              {partnerProfile?.phone}
            </p>

            <span className="inline-block mt-1 text-[10px] font-bold text-[#a14000] bg-[#eff4ff] px-2 py-0.5 rounded-full">
              Service Partner
            </span>
          </div>

          <button
            aria-label="Edit Profile"
            onClick={() => navigateTo('editProfile', 'profile')}
            className="w-9 h-9 shrink-0 flex items-center justify-center rounded-full bg-[#eff4ff] hover:bg-[#dce9ff] text-[#a14000] active:scale-95 transition-all"
          >
            <span className="material-symbols-outlined text-[18px]">
              edit
            </span>
          </button>
        </div>

        {/* ========================================= */}
        {/* VERIFICATION & DOCUMENTS */}
        {/* ========================================= */}

        <section className="space-y-2">
          <div className="px-1">
            <h2 className="text-sm font-bold text-[#0b1c30]">
              Verification & Documents
            </h2>
          </div>

          <div className="bg-white rounded-2xl shadow-xs border border-slate-100 divide-y divide-slate-100 overflow-hidden">
            <div className="p-3.5 space-y-2.5">
              <div className="flex items-center gap-3">
                <div
                  className={`w-9 h-9 rounded-full flex items-center justify-center shrink-0 ${idStatusInfo.tone}`}
                >
                  <span
                    className="material-symbols-outlined text-[18px]"
                    style={{
                      fontVariationSettings:
                        "'FILL' 1"
                    }}
                  >
                    {idStatusInfo.icon}
                  </span>
                </div>

                <div className="min-w-0 flex-1">
                  <p className="text-xs font-bold text-[#0b1c30]">
                    ID Verification
                  </p>

                  <p className="text-[11px] text-slate-500">
                    {idStatusInfo.label}
                    {idCheck.status === 'REJECTED' &&
                      idCheck.rejection_reason &&
                      `: ${idCheck.rejection_reason}`}
                  </p>
                </div>
              </div>

              <input
                ref={idFileInputRef}
                type="file"
                accept="application/pdf,image/jpeg,image/png,image/webp"
                onChange={handleIdDocumentSelected}
                className="hidden"
              />

              <div className="pl-12 space-y-1.5">
                {ID_DOCUMENTS.map(({ kind, label }) => {
                  const uploaded = idCheck.documents?.[kind];
                  // A missing one can always be added; one already sent
                  // is only replaced before or after a rejection
                  const canUpload = !uploaded || idStatusInfo.canReplace;

                  return (
                    <div key={kind} className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-1.5 min-w-0 text-[11px]">
                        <span
                          className={`material-symbols-outlined text-[15px] ${
                            uploaded ? 'text-[#00ae78]' : 'text-slate-300'
                          }`}
                        >
                          {uploaded ? 'check_circle' : 'radio_button_unchecked'}
                        </span>
                        <span className="font-semibold text-[#0b1c30] truncate">
                          {label}
                        </span>
                      </span>

                      {canUpload && (
                        <button
                          type="button"
                          onClick={() => pickIdDocument(kind)}
                          disabled={Boolean(uploadingIdKind)}
                          className="shrink-0 px-3 py-1 rounded-full bg-[#eff4ff] hover:bg-[#dce9ff] disabled:opacity-50 text-[#a14000] text-[11px] font-bold active:scale-95 transition-all"
                        >
                          {uploadingIdKind === kind
                            ? 'Uploading…'
                            : uploaded
                            ? 'Replace'
                            : 'Upload'}
                        </button>
                      )}
                    </div>
                  );
                })}

                <p className="text-[10px] text-slate-400">
                  Only GigEzee staff see these documents. They are never shown to customers.
                </p>
              </div>
            </div>

            <div className="flex items-center gap-3 p-3.5">
              <div
                className={`w-9 h-9 rounded-full flex items-center justify-center shrink-0 ${policeStatusInfo.tone}`}
              >
                <span className="material-symbols-outlined text-[18px]">
                  local_police
                </span>
              </div>

              <div className="min-w-0 flex-1">
                <p className="text-xs font-bold text-[#0b1c30]">
                  Police Verification
                </p>

                <p className="text-[11px] text-slate-500">
                  {policeStatusInfo.label}
                  {policeVerification.status === 'REJECTED' &&
                    policeVerification.rejection_reason &&
                    `: ${policeVerification.rejection_reason}`}
                </p>
              </div>

              <input
                ref={policeFileInputRef}
                type="file"
                accept="application/pdf,image/jpeg,image/png"
                onChange={handlePoliceCertificateSelected}
                className="hidden"
              />

              {policeStatusInfo.canUpload ? (
                <button
                  onClick={() => policeFileInputRef.current?.click()}
                  disabled={isUploadingPolice}
                  className="shrink-0 px-3 py-1.5 rounded-full bg-[#eff4ff] hover:bg-[#dce9ff] disabled:opacity-50 text-[#a14000] text-[11px] font-bold active:scale-95 transition-all"
                >
                  {isUploadingPolice
                    ? 'Uploading…'
                    : policeVerification.status === 'REJECTED'
                    ? 'Re-upload'
                    : 'Upload'}
                </button>
              ) : (
                <span
                  className={`shrink-0 px-3 py-1.5 rounded-full text-[11px] font-bold ${policeStatusInfo.tone}`}
                >
                  {policeVerification.status === 'VERIFIED'
                    ? 'Approved'
                    : 'Pending approval'}
                </span>
              )}
            </div>
          </div>
        </section>

        <section className="space-y-2 pt-1">

          <div className="flex items-center justify-between px-1">

            <h2 className="text-sm font-bold text-[#0b1c30]">
              Recent Reviews
            </h2>

            <span className="text-[10px] text-slate-400 font-medium">
              {reviews.length} total
            </span>
          </div>

          {reviews.length === 0 ? (
            <div className="bg-white rounded-2xl p-4 shadow-xs border border-slate-100 text-center">

              <p className="text-xs text-slate-400">
                No reviews yet. They'll show up here once a customer rates a completed job.
              </p>
            </div>
          ) : (
            <div className="space-y-2">

              {(showAllReviews ? reviews : reviews.slice(0, 3)).map(r => (
                <div
                  key={r.id}
                  className="bg-white rounded-2xl p-3.5 shadow-xs border border-slate-100"
                >

                  <div className="flex items-center justify-between gap-2">

                    <div className="flex items-center gap-0.5">

                      {[1, 2, 3, 4, 5].map(i => (
                        <span
                          key={i}
                          className={`material-symbols-outlined text-[15px] ${
                            i <= r.stars
                              ? 'text-[#ff6a00]'
                              : 'text-slate-200'
                          }`}
                          style={{
                            fontVariationSettings:
                              "'FILL' 1"
                          }}
                        >
                          star
                        </span>
                      ))}
                    </div>

                    <span className="text-[10px] text-slate-400 shrink-0">
                      {r.time}
                    </span>
                  </div>

                  <p className="text-xs font-bold text-[#0b1c30] mt-1.5 truncate">
                    {r.serviceTitle}
                  </p>

                  {r.feedback && (
                    <p className="text-[11px] text-slate-500 mt-0.5">
                      "{r.feedback}"
                    </p>
                  )}
                </div>
              ))}

              {reviews.length > 3 && (
                <button
                  onClick={() => setShowAllReviews(prev => !prev)}
                  className="w-full py-2.5 rounded-full bg-white border border-slate-100 shadow-xs text-xs font-bold text-[#a14000] flex items-center justify-center gap-1 active:scale-95 transition-all"
                >
                  {showAllReviews ? 'Show less' : 'View more'}
                  <span className="material-symbols-outlined text-[16px]">
                    {showAllReviews ? 'expand_less' : 'expand_more'}
                  </span>
                </button>
              )}
            </div>
          )}
        </section>

        {/* ========================================= */}
        {/* SETTINGS */}
        {/* ========================================= */}

        <section className="space-y-2 pt-1">
          <div className="px-1">
            <h2 className="text-sm font-bold text-[#0b1c30]">
              Settings
            </h2>
          </div>

          <div className="bg-white rounded-2xl shadow-xs border border-slate-100 divide-y divide-slate-100 overflow-hidden">
            <button
              onClick={() => navigateTo('settings', 'profile')}
              className="w-full flex items-center gap-3 p-3.5 text-left hover:bg-slate-50 active:bg-slate-100 transition-colors"
            >
              <div className="w-9 h-9 rounded-full bg-[#eff4ff] text-[#a14000] flex items-center justify-center shrink-0">
                <span className="material-symbols-outlined text-[18px]">
                  settings
                </span>
              </div>

              <div className="min-w-0 flex-1">
                <p className="text-xs font-bold text-[#0b1c30]">
                  Settings
                </p>

                <p className="text-[11px] text-slate-500 truncate">
                  Notifications, language & location
                </p>
              </div>

              <span className="material-symbols-outlined text-[18px] text-slate-300 shrink-0">
                chevron_right
              </span>
            </button>

            <button
              onClick={() => navigateTo('resetPassword', 'profile')}
              className="w-full flex items-center gap-3 p-3.5 text-left hover:bg-slate-50 active:bg-slate-100 transition-colors"
            >
              <div className="w-9 h-9 rounded-full bg-[#eff4ff] text-[#a14000] flex items-center justify-center shrink-0">
                <span className="material-symbols-outlined text-[18px]">
                  lock_reset
                </span>
              </div>

              <div className="min-w-0 flex-1">
                <p className="text-xs font-bold text-[#0b1c30]">
                  Reset Password
                </p>

                <p className="text-[11px] text-slate-500 truncate">
                  Update your account password
                </p>
              </div>

              <span className="material-symbols-outlined text-[18px] text-slate-300 shrink-0">
                chevron_right
              </span>
            </button>

            <button
              onClick={() => navigateTo('faq', 'profile')}
              className="w-full flex items-center gap-3 p-3.5 text-left hover:bg-slate-50 active:bg-slate-100 transition-colors"
            >
              <div className="w-9 h-9 rounded-full bg-[#eff4ff] text-[#a14000] flex items-center justify-center shrink-0">
                <span className="material-symbols-outlined text-[18px]">
                  help
                </span>
              </div>

              <div className="min-w-0 flex-1">
                <p className="text-xs font-bold text-[#0b1c30]">
                  FAQ
                </p>

                <p className="text-[11px] text-slate-500 truncate">
                  Answers to common questions
                </p>
              </div>

              <span className="material-symbols-outlined text-[18px] text-slate-300 shrink-0">
                chevron_right
              </span>
            </button>

            <button
              onClick={() => navigateTo('terms', 'profile')}
              className="w-full flex items-center gap-3 p-3.5 text-left hover:bg-slate-50 active:bg-slate-100 transition-colors"
            >
              <div className="w-9 h-9 rounded-full bg-[#eff4ff] text-[#a14000] flex items-center justify-center shrink-0">
                <span className="material-symbols-outlined text-[18px]">
                  policy
                </span>
              </div>

              <div className="min-w-0 flex-1">
                <p className="text-xs font-bold text-[#0b1c30]">
                  Terms & Policy
                </p>

                <p className="text-[11px] text-slate-500 truncate">
                  Terms of service & privacy policy
                </p>
              </div>

              <span className="material-symbols-outlined text-[18px] text-slate-300 shrink-0">
                chevron_right
              </span>
            </button>

          </div>
        </section>

        <button
          onClick={logout}
          className="w-full flex items-center gap-3 p-3.5 bg-white rounded-2xl shadow-xs border border-red-100 hover:bg-red-50 active:bg-red-100 transition-colors text-left"
        >
          <div className="w-9 h-9 rounded-full bg-red-50 flex items-center justify-center text-red-500 shrink-0">
            <span className="material-symbols-outlined text-[18px]">
              logout
            </span>
          </div>

          <p className="text-xs font-bold text-red-500">
            Log Out
          </p>
        </button>
          </>
        )}
      </main>

      {/* ========================================= */}
      {/* PARTNER BOTTOM NAVIGATION */}
      {/* ========================================= */}

      <nav className="sticky bottom-0 inset-x-0 z-40 bg-[#f8f9ff]/95 backdrop-blur-xl shadow-[0_-2px_12px_rgba(27,42,94,0.06)] border-t border-slate-100 pb-safe">
        <div className="flex justify-around items-center h-18 px-2 max-w-lg mx-auto py-1">
          {partnerNavItems.map(item => {
            const isActive = partnerTab === item.id;

            return (
              <button
                key={item.id}
                aria-label={item.label}
                onClick={() => switchPartnerTab(item.id)}
                className={`flex flex-col items-center justify-center min-w-[56px] min-h-[44px] gap-1 transition-all ${
                  isActive
                    ? 'text-[#a14000] font-bold'
                    : 'text-slate-500 hover:text-slate-800'
                }`}
              >
                <div
                  className={`w-11 h-7 rounded-full flex items-center justify-center relative transition-colors ${
                    isActive
                      ? 'bg-[#ffdbcc] text-[#a14000]'
                      : 'text-slate-600'
                  }`}
                >
                  <span
                    className="material-symbols-outlined text-[22px]"
                    style={{
                      fontVariationSettings: isActive
                        ? "'FILL' 1"
                        : "'FILL' 0"
                    }}
                  >
                    {item.icon}
                  </span>

                  {item.badge && (
                    <span className="absolute top-0 right-1 w-2.5 h-2.5 rounded-full bg-[#ff6a00] ring-2 ring-[#f8f9ff] animate-pulse" />
                  )}
                </div>

                <span className="text-[11px] font-medium leading-none">
                  {item.label}
                </span>
              </button>
            );
          })}
        </div>
      </nav>

      {/* ========================================= */}
      {/* ADD / EDIT SERVICE MODAL */}
      {/* ========================================= */}

      {serviceModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4">

          <div className="w-full max-w-sm max-h-full overflow-y-auto bg-white rounded-3xl p-5 shadow-2xl border border-slate-100 animate-in zoom-in-95 duration-150">

            <div className="flex items-center justify-between mb-4">

              <div className="flex items-center gap-2">

                <div className="w-9 h-9 rounded-full bg-[#ffdbcc] text-[#a14000] flex items-center justify-center">

                  <span className="material-symbols-outlined text-[18px]">
                    handyman
                  </span>
                </div>

                <div>
                  <h3 className="font-bold text-[#0b1c30] text-base">
                    {editingService
                      ? 'Edit Service'
                      : 'Add Service'}
                  </h3>

                  <p className="text-[10px] text-slate-400">
                    {editingService
                      ? 'Update your service details'
                      : 'Add a service you provide'}
                  </p>
                </div>
              </div>

              <button
                onClick={closeServiceModal}
                disabled={serviceSaving}
                className="w-7 h-7 rounded-full bg-slate-100 flex items-center justify-center text-slate-500 disabled:opacity-50"
              >
                ✕
              </button>
            </div>

            {/* SERVICE: the same photo cards customers see on Home. The
                grid scrolls on its own so the price and the buttons
                stay on screen on a small phone. */}

            <div className="space-y-1.5 mb-3">

              <p className="text-[11px] font-bold text-[#0b1c30]">
                Service
              </p>

              {editingService ? (
                <>
                  <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 p-2">
                    <ServiceThumb
                      title={getServiceTitle(selectedServiceId)}
                      icon={getServiceDetails(selectedServiceId)?.icon}
                    />

                    <span className="text-sm font-bold text-[#0b1c30] truncate">
                      {getServiceTitle(selectedServiceId)}
                    </span>
                  </div>

                  <p className="text-[9px] text-slate-400">
                    Service type cannot be changed while editing.
                  </p>
                </>
              ) : (
                <div className="grid grid-cols-3 gap-2 max-h-[42vh] supports-[height:1dvh]:max-h-[42dvh] overflow-y-auto p-0.5">
                  {availableServices.map(service => (
                    <ServiceCard
                      key={service.id}
                      service={service}
                      selected={selectedServiceId === service.id}
                      disabled={serviceSaving}
                      onClick={() => setSelectedServiceId(service.id)}
                    />
                  ))}
                </div>
              )}
            </div>

            {/* EXPERIENCE */}

            <div className="space-y-1.5 mb-3">

              <label className="text-[11px] font-bold text-[#0b1c30]">
                Experience
              </label>

              <div className="relative">

                <input
                  type="number"
                  min="0"
                  step="1"
                  value={serviceExperience}
                  onChange={(e) =>
                    setServiceExperience(
                      e.target.value
                    )
                  }
                  disabled={serviceSaving}
                  placeholder="e.g. 3"
                  className="w-full rounded-xl border border-slate-200 bg-[#f8f9ff] px-3 py-2.5 pr-16 text-sm text-[#0b1c30] focus:outline-none focus:ring-2 focus:ring-[#ff6a00]/40 disabled:opacity-50"
                />

                <span className="absolute right-3 top-1/2 -translate-y-1/2 text-[10px] text-slate-400 font-medium">
                  years
                </span>
              </div>
            </div>

            {/* PRICE */}

            <div className="space-y-1.5 mb-4">

              <label className="text-[11px] font-bold text-[#0b1c30]">
                Your Price
              </label>

              <div className="relative">

                <span className="absolute left-3 top-1/2 -translate-y-1/2 text-sm font-bold text-[#a14000]">
                  ₹
                </span>

                <input
                  type="number"
                  min="0"
                  step="1"
                  value={servicePrice}
                  onChange={(e) =>
                    setServicePrice(
                      e.target.value
                    )
                  }
                  disabled={serviceSaving}
                  placeholder={
                    selectedServiceId
                      ? String(
                          getServiceDetails(
                            selectedServiceId
                          )?.price || ''
                        )
                      : 'Enter price'
                  }
                  className="w-full rounded-xl border border-slate-200 bg-[#f8f9ff] pl-8 pr-3 py-2.5 text-sm text-[#0b1c30] focus:outline-none focus:ring-2 focus:ring-[#ff6a00]/40 disabled:opacity-50"
                />
              </div>

              <p className="text-[9px] text-slate-400">
                Leave empty to use the service's default price.
              </p>
            </div>

            {/* ACTIONS */}

            <div className="flex gap-2">

              <button
                onClick={closeServiceModal}
                disabled={serviceSaving}
                className="flex-1 py-2.5 rounded-full bg-slate-100 hover:bg-slate-200 text-slate-600 text-xs font-bold active:scale-95 transition-all disabled:opacity-50"
              >
                Cancel
              </button>

              <button
                onClick={handleSaveService}
                disabled={
                  serviceSaving ||
                  !selectedServiceId
                }
                className="flex-[2] py-2.5 rounded-full bg-[#ff6a00] hover:bg-[#a14000] disabled:bg-slate-200 disabled:text-slate-400 text-white text-xs font-bold active:scale-95 transition-all flex items-center justify-center gap-1.5"
              >

                {serviceSaving ? (
                  <>
                    <span className="material-symbols-outlined text-[16px] animate-spin">
                      progress_activity
                    </span>

                    Saving...
                  </>
                ) : (
                  <>
                    <span className="material-symbols-outlined text-[16px]">
                      check
                    </span>

                    {editingService
                      ? 'Update Service'
                      : 'Add Service'}
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ========================================= */}
      {/* CALENDAR MODAL */}
      {/* ========================================= */}

      {calendarOpen && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4">

          <div className="w-full max-w-sm max-h-[90vh] supports-[height:1dvh]:max-h-[90dvh] overflow-y-auto bg-white rounded-3xl p-5 shadow-2xl border border-slate-100 animate-in zoom-in-95 duration-150">

            <div className="flex items-center justify-between mb-3">

              <div className="flex items-center gap-2">

                <div className="w-8 h-8 rounded-full bg-[#ffdbcc] text-[#a14000] flex items-center justify-center">
                  <span className="material-symbols-outlined text-base">
                    calendar_month
                  </span>
                </div>

                <h3 className="font-bold text-[#0b1c30] text-base">
                  My Calendar
                </h3>
              </div>

              <button
                onClick={() => setCalendarOpen(false)}
                aria-label="Close calendar"
                className="w-7 h-7 rounded-full bg-slate-100 flex items-center justify-center text-slate-500"
              >
                ✕
              </button>
            </div>

            {/* Month switcher */}
            <div className="flex items-center justify-between mb-2">

              <button
                onClick={() => shiftCalendarMonth(-1)}
                aria-label="Previous month"
                className="w-8 h-8 rounded-full hover:bg-slate-100 flex items-center justify-center text-slate-500"
              >
                <span className="material-symbols-outlined text-[20px]">chevron_left</span>
              </button>

              <span className="text-sm font-bold text-[#0b1c30]">
                {calendarMonth.toLocaleDateString('en-IN', {
                  month: 'long',
                  year: 'numeric'
                })}
              </span>

              <button
                onClick={() => shiftCalendarMonth(1)}
                aria-label="Next month"
                className="w-8 h-8 rounded-full hover:bg-slate-100 flex items-center justify-center text-slate-500"
              >
                <span className="material-symbols-outlined text-[20px]">chevron_right</span>
              </button>
            </div>

            {/* Month grid */}
            <div className="grid grid-cols-7 gap-1 text-center">

              {['S', 'M', 'T', 'W', 'T', 'F', 'S'].map((day, index) => (
                <span
                  key={`${day}-${index}`}
                  className="text-[10px] font-bold text-slate-400 py-1"
                >
                  {day}
                </span>
              ))}

              {calendarCells.map((date, index) => {
                if (!date) {
                  return <span key={`blank-${index}`} />;
                }

                const dayString = date.toDateString();
                const dayJobs = jobsOnDay(dayString);
                const hasClash = dayJobs.some(job => clashingJobIds.has(job.id));
                const isSelected = dayString === calendarDay;
                const isToday = dayString === new Date().toDateString();

                return (
                  <button
                    key={dayString}
                    onClick={() => setCalendarDay(dayString)}
                    className={`h-10 rounded-xl flex flex-col items-center justify-center text-xs font-semibold transition-all ${
                      isSelected
                        ? 'bg-[#ff6a00] text-white'
                        : isToday
                          ? 'bg-[#eff4ff] text-[#a14000]'
                          : 'text-[#0b1c30] hover:bg-slate-50'
                    }`}
                  >
                    {date.getDate()}

                    {dayJobs.length > 0 && (
                      <span
                        className={`w-1.5 h-1.5 rounded-full mt-0.5 ${
                          hasClash
                            ? 'bg-red-500'
                            : isSelected
                              ? 'bg-white'
                              : 'bg-[#00ae78]'
                        }`}
                      />
                    )}
                  </button>
                );
              })}
            </div>

            <div className="flex items-center gap-3 mt-2 text-[10px] text-slate-400">
              <span className="flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-[#00ae78]" />
                Booked
              </span>
              <span className="flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-red-500" />
                Clash
              </span>
            </div>

            {/* Jobs on the selected day */}
            <div className="mt-4 pt-3 border-t border-slate-100 space-y-2">

              <h4 className="text-xs font-bold text-[#0b1c30]">
                {new Date(calendarDay).toLocaleDateString('en-IN', {
                  weekday: 'long',
                  day: 'numeric',
                  month: 'long'
                })}
              </h4>

              {selectedDayJobs.length === 0 ? (
                <p className="text-xs text-slate-400">
                  No jobs booked. You're free all day.
                </p>
              ) : (
                selectedDayJobs.map(job => {
                  const endTime = new Date(job.startMs + job.minutes * 60 * 1000)
                    .toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' });
                  const isClash = clashingJobIds.has(job.id);

                  return (
                    <div
                      key={job.id}
                      className={`rounded-2xl p-3 border flex items-start justify-between gap-3 ${
                        isClash
                          ? 'bg-red-50 border-red-100'
                          : 'bg-[#f8f9ff] border-slate-100'
                      }`}
                    >
                      <div className="min-w-0">
                        <p className="text-[11px] font-bold text-[#a14000]">
                          {job.time} – {endTime}
                        </p>

                        <p className="text-xs font-bold text-[#0b1c30] truncate">
                          {job.title}
                        </p>

                        <p className="text-[11px] text-slate-500 truncate">
                          {job.customer} • {job.address}
                        </p>

                        {isClash && (
                          <p className="text-[10px] text-red-500 font-bold mt-0.5">
                            Overlaps another job. Contact one customer to reschedule.
                          </p>
                        )}
                      </div>

                      <span className="font-extrabold text-xs text-[#a14000] shrink-0">
                        ₹{job.price}
                      </span>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      )}

    </div>
  );
};