from app.models.user import User
from app.models.partner import Partner
from app.models.service import Service
from app.models.booking import Booking
from app.models.review import Review
from app.models.emergency import EmergencyRequest
from app.models.partner_service import PartnerService
# Every table, so a database built from any one model (the tests build
# theirs with create_all) has all the tables that model's code touches
from app.models.booking_detail import BookingDetail, BookingExtraCharge, BookingRecipient  # noqa: E402,F401
from app.models.job_request import JobOffer, JobRequest  # noqa: E402,F401
from app.models.payout import PartnerPayoutAccount, BookingPayout, PartnerWithdrawal  # noqa: E402,F401
from app.models.escalation import Complaint, PartnerEscalation  # noqa: E402,F401
from app.models.photo import Photo  # noqa: E402,F401
from app.models.partner_document import PartnerDocument  # noqa: E402,F401
from app.models.notification import Notification, NotificationDelivery  # noqa: E402,F401
from app.models.app_config import AppConfig  # noqa: E402,F401
from app.models.staff import AdminAuditLog, AdminSession, StaffMember, UserSignIn  # noqa: E402,F401
from app.models.verification import (  # noqa: E402,F401
    BookingServiceReport, BookingStatusHistory, BookingVerification, VerificationAttempt,
)
from app.models.evidence import EvidenceBlob, ServiceEvidence  # noqa: E402,F401
from app.models.finance import LedgerEntry, PaymentTransaction, PaymentWebhookEvent, Refund  # noqa: E402,F401
from app.models.dispute import DisputeHistory, PartnerComplaint  # noqa: E402,F401
from app.models.diagnosis import Diagnosis  # noqa: E402,F401
from app.models.client_error import ClientError  # noqa: E402,F401
from app.models.security import SecurityEvent, StaffMfa  # noqa: E402,F401
