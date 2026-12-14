-- =====================================================================
-- 003  Marketplace upgrade: job verification, evidence, payments,
--      ledger, refunds, disputes, notifications, admin sessions.
--
-- Additive and safe to re-run. It adds tables, columns, indexes, a
-- trigger and access rules. It drops no column and rewrites no row; the
-- one constraint it relaxes is none (partner complaints have their own
-- table).
--
-- The backend applies this file at startup (app/schema_upgrade.py), the
-- same way it already applies its ALTERs. It can also be pasted into the
-- Supabase SQL editor. Tables match the SQLAlchemy models in
-- backend/app/models/.
-- =====================================================================


-- ---------------------------------------------------------------------
-- 1. New columns on existing tables
-- ---------------------------------------------------------------------

ALTER TABLE users
    ADD COLUMN IF NOT EXISTS account_status VARCHAR NOT NULL DEFAULT 'ACTIVE',
    ADD COLUMN IF NOT EXISTS suspended_at TIMESTAMP,
    ADD COLUMN IF NOT EXISTS suspension_reason VARCHAR,
    ADD COLUMN IF NOT EXISTS suspended_by VARCHAR;

ALTER TABLE booking_details
    ADD COLUMN IF NOT EXISTS lifecycle_status VARCHAR,
    ADD COLUMN IF NOT EXISTS verification_mode VARCHAR;

ALTER TABLE complaints
    ADD COLUMN IF NOT EXISTS category VARCHAR,
    ADD COLUMN IF NOT EXISTS priority VARCHAR NOT NULL DEFAULT 'NORMAL',
    ADD COLUMN IF NOT EXISTS assigned_to VARCHAR,
    ADD COLUMN IF NOT EXISTS resolution_notes TEXT;

ALTER TABLE partners
    ADD COLUMN IF NOT EXISTS review_started_at TIMESTAMP,
    ADD COLUMN IF NOT EXISTS review_started_by VARCHAR;

CREATE INDEX IF NOT EXISTS ix_booking_details_lifecycle_status ON booking_details (lifecycle_status);
CREATE INDEX IF NOT EXISTS ix_users_account_status ON users (account_status);

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_users_account_status') THEN
        ALTER TABLE users ADD CONSTRAINT ck_users_account_status
            CHECK (account_status IN ('ACTIVE', 'SUSPENDED'));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_complaints_priority') THEN
        ALTER TABLE complaints ADD CONSTRAINT ck_complaints_priority
            CHECK (priority IN ('LOW', 'NORMAL', 'HIGH', 'URGENT'));
    END IF;
END $$;

-- Existing complaints get a category from their reason
UPDATE complaints SET category = CASE reason
        WHEN 'NO_SHOW' THEN 'POOR_SERVICE'
        WHEN 'LATE' THEN 'POOR_SERVICE'
        WHEN 'POOR_WORK' THEN 'POOR_SERVICE'
        WHEN 'OVERCHARGED' THEN 'INCORRECT_PRICING'
        WHEN 'BEHAVIOUR' THEN 'PARTNER_MISCONDUCT'
        ELSE 'OTHER' END
 WHERE category IS NULL;


-- ---------------------------------------------------------------------
-- 2. Admin portal sessions
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS admin_sessions (
    id UUID PRIMARY KEY,
    token_hash VARCHAR(64) NOT NULL UNIQUE,
    staff_email VARCHAR NOT NULL,
    user_id UUID NOT NULL REFERENCES users(id),
    created_at TIMESTAMP NOT NULL,
    last_seen_at TIMESTAMP NOT NULL,
    expires_at TIMESTAMP NOT NULL,
    revoked_at TIMESTAMP,
    revoked_by VARCHAR,
    revoke_reason VARCHAR,
    ip_address VARCHAR,
    user_agent VARCHAR
);
CREATE INDEX IF NOT EXISTS ix_admin_sessions_staff_email ON admin_sessions (staff_email);
CREATE INDEX IF NOT EXISTS ix_admin_sessions_user_id ON admin_sessions (user_id);


-- ---------------------------------------------------------------------
-- 3. Job verification
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS booking_verifications (
    id UUID PRIMARY KEY,
    booking_id UUID NOT NULL REFERENCES bookings(id),
    stage VARCHAR NOT NULL CHECK (stage IN ('ARRIVAL', 'COMPLETION')),
    code_hash VARCHAR(64) NOT NULL,
    salt VARCHAR(32) NOT NULL,
    status VARCHAR NOT NULL CHECK (status IN ('ACTIVE', 'VERIFIED', 'EXPIRED', 'SUPERSEDED', 'LOCKED', 'OVERRIDDEN')),
    issued_by_user_id UUID REFERENCES users(id),
    issued_by_role VARCHAR,
    delivery JSON,
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    expires_at TIMESTAMP NOT NULL,
    verified_at TIMESTAMP,
    verified_by_user_id UUID REFERENCES users(id),
    override_by VARCHAR,
    override_reason TEXT,
    created_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_booking_verifications_booking_stage ON booking_verifications (booking_id, stage);
CREATE INDEX IF NOT EXISTS ix_booking_verifications_status ON booking_verifications (status);

-- A stage can be completed only once
CREATE UNIQUE INDEX IF NOT EXISTS uq_booking_verifications_done
    ON booking_verifications (booking_id, stage)
 WHERE status IN ('VERIFIED', 'OVERRIDDEN');

CREATE TABLE IF NOT EXISTS verification_attempts (
    id UUID PRIMARY KEY,
    booking_id UUID NOT NULL REFERENCES bookings(id),
    verification_id UUID REFERENCES booking_verifications(id),
    stage VARCHAR NOT NULL,
    action VARCHAR NOT NULL,
    outcome VARCHAR NOT NULL,
    actor_user_id UUID REFERENCES users(id),
    actor_role VARCHAR,
    actor_email VARCHAR,
    ip_address VARCHAR,
    detail VARCHAR,
    created_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_verification_attempts_booking_id ON verification_attempts (booking_id);
CREATE INDEX IF NOT EXISTS ix_verification_attempts_outcome ON verification_attempts (outcome);
CREATE INDEX IF NOT EXISTS ix_verification_attempts_created_at ON verification_attempts (created_at);

CREATE TABLE IF NOT EXISTS booking_service_reports (
    booking_id UUID PRIMARY KEY REFERENCES bookings(id),
    problem_description TEXT,
    problem_described_at TIMESTAMP,
    inspection_notes TEXT,
    completion_notes TEXT,
    arrival_requested_at TIMESTAMP,
    arrival_verified_at TIMESTAMP,
    arrival_verified_by UUID,
    started_at TIMESTAMP,
    completion_requested_at TIMESTAMP,
    completion_verified_at TIMESTAMP,
    completion_verified_by UUID,
    customer_confirmed_at TIMESTAMP,
    evidence_status VARCHAR NOT NULL DEFAULT 'NONE',
    evidence_review_note TEXT,
    evidence_reviewed_by VARCHAR,
    evidence_reviewed_at TIMESTAMP,
    under_investigation BOOLEAN NOT NULL DEFAULT false,
    investigation_reason TEXT,
    investigation_opened_by VARCHAR,
    investigation_opened_at TIMESTAMP,
    investigation_closed_by VARCHAR,
    investigation_closed_at TIMESTAMP,
    investigation_outcome TEXT,
    updated_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_booking_service_reports_investigation
    ON booking_service_reports (under_investigation) WHERE under_investigation;

CREATE TABLE IF NOT EXISTS booking_status_history (
    id UUID PRIMARY KEY,
    booking_id UUID NOT NULL REFERENCES bookings(id),
    from_status VARCHAR,
    to_status VARCHAR NOT NULL,
    source VARCHAR NOT NULL,
    actor_user_id UUID,
    actor_email VARCHAR,
    actor_role VARCHAR,
    reason TEXT,
    created_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_booking_status_history_booking_id ON booking_status_history (booking_id);
CREATE INDEX IF NOT EXISTS ix_booking_status_history_created_at ON booking_status_history (created_at);


-- ---------------------------------------------------------------------
-- 4. Evidence
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS service_evidence (
    id UUID PRIMARY KEY,
    booking_id UUID NOT NULL REFERENCES bookings(id),
    customer_id UUID NOT NULL REFERENCES users(id),
    partner_id UUID REFERENCES partners(id),
    uploaded_by_user_id UUID NOT NULL REFERENCES users(id),
    uploader_role VARCHAR NOT NULL CHECK (uploader_role IN ('PARTNER', 'CUSTOMER', 'ADMIN')),
    stage VARCHAR NOT NULL CHECK (stage IN ('BEFORE', 'DURING', 'AFTER', 'COMPLAINT', 'ADMIN_REVIEW')),
    category VARCHAR NOT NULL,
    storage_backend VARCHAR NOT NULL,
    bucket VARCHAR,
    storage_path VARCHAR NOT NULL UNIQUE,
    file_type VARCHAR NOT NULL CHECK (file_type IN ('IMAGE', 'VIDEO')),
    content_type VARCHAR NOT NULL,
    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
    sha256 VARCHAR(64) NOT NULL,
    notes TEXT,
    latitude DOUBLE PRECISION CHECK (latitude BETWEEN -90 AND 90),
    longitude DOUBLE PRECISION CHECK (longitude BETWEEN -180 AND 180),
    location_accuracy_m DOUBLE PRECISION,
    captured_at TIMESTAMP,
    status VARCHAR NOT NULL CHECK (status IN ('PENDING_REVIEW', 'APPROVED', 'REJECTED', 'MORE_REQUESTED', 'FLAGGED')),
    review_note TEXT,
    reviewed_by VARCHAR,
    reviewed_at TIMESTAMP,
    complaint_id UUID REFERENCES complaints(id),
    retain_until TIMESTAMP,
    purged_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_service_evidence_booking_id ON service_evidence (booking_id);
CREATE INDEX IF NOT EXISTS ix_service_evidence_stage ON service_evidence (stage);
CREATE INDEX IF NOT EXISTS ix_service_evidence_status ON service_evidence (status);
CREATE INDEX IF NOT EXISTS ix_service_evidence_retain_until ON service_evidence (retain_until);
CREATE INDEX IF NOT EXISTS ix_service_evidence_created_at ON service_evidence (created_at);

-- The uploader may relabel a file or take it back while its stage is open
-- and it is unreviewed (app/routers/jobs.py). A file taken back is kept.
ALTER TABLE service_evidence
    ADD COLUMN IF NOT EXISTS edited_at TIMESTAMP,
    ADD COLUMN IF NOT EXISTS withdrawn_at TIMESTAMP;

-- Only used when Supabase Storage isn't configured (local development)
CREATE TABLE IF NOT EXISTS evidence_blobs (
    evidence_id UUID PRIMARY KEY REFERENCES service_evidence(id),
    data BYTEA NOT NULL
);


-- ---------------------------------------------------------------------
-- 5. Money
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS payments (
    id UUID PRIMARY KEY,
    transaction_ref VARCHAR NOT NULL UNIQUE,
    booking_id UUID NOT NULL REFERENCES bookings(id),
    customer_id UUID REFERENCES users(id),
    partner_id UUID REFERENCES partners(id),
    service_title VARCHAR,
    channel VARCHAR NOT NULL CHECK (channel IN ('ONLINE', 'CASH')),
    payment_method VARCHAR,
    razorpay_order_id VARCHAR UNIQUE,
    razorpay_payment_id VARCHAR UNIQUE,
    currency VARCHAR NOT NULL DEFAULT 'INR',
    service_amount NUMERIC(14, 2) NOT NULL DEFAULT 0,
    extras_amount NUMERIC(14, 2) NOT NULL DEFAULT 0,
    discount_amount NUMERIC(14, 2) NOT NULL DEFAULT 0,
    trust_fee NUMERIC(14, 2) NOT NULL DEFAULT 0,
    tax_amount NUMERIC(14, 2) NOT NULL DEFAULT 0,
    total_amount NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (total_amount >= 0),
    commission_amount NUMERIC(14, 2) NOT NULL DEFAULT 0,
    partner_amount NUMERIC(14, 2) NOT NULL DEFAULT 0,
    amount_refunded NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (amount_refunded >= 0),
    status VARCHAR NOT NULL CHECK (status IN ('CREATED', 'AUTHORIZED', 'CAPTURED', 'FAILED')),
    refund_status VARCHAR NOT NULL DEFAULT 'NONE' CHECK (refund_status IN ('NONE', 'PARTIAL', 'FULL')),
    failure_code VARCHAR,
    failure_reason VARCHAR,
    recorded_via VARCHAR,
    captured_at TIMESTAMP,
    failed_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_payments_booking_id ON payments (booking_id);
CREATE INDEX IF NOT EXISTS ix_payments_customer_id ON payments (customer_id);
CREATE INDEX IF NOT EXISTS ix_payments_partner_id ON payments (partner_id);
CREATE INDEX IF NOT EXISTS ix_payments_status ON payments (status);
CREATE INDEX IF NOT EXISTS ix_payments_captured_at ON payments (captured_at);
CREATE INDEX IF NOT EXISTS ix_payments_created_at ON payments (created_at);

CREATE TABLE IF NOT EXISTS payment_webhook_events (
    id UUID PRIMARY KEY,
    event_id VARCHAR NOT NULL UNIQUE,
    event_type VARCHAR,
    signature_valid BOOLEAN NOT NULL DEFAULT false,
    entity_id VARCHAR,
    payload JSON,
    processed BOOLEAN NOT NULL DEFAULT false,
    outcome VARCHAR,
    error TEXT,
    received_at TIMESTAMP NOT NULL,
    processed_at TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_payment_webhook_events_event_type ON payment_webhook_events (event_type);
CREATE INDEX IF NOT EXISTS ix_payment_webhook_events_entity_id ON payment_webhook_events (entity_id);
CREATE INDEX IF NOT EXISTS ix_payment_webhook_events_received_at ON payment_webhook_events (received_at);

CREATE TABLE IF NOT EXISTS refunds (
    id UUID PRIMARY KEY,
    refund_ref VARCHAR NOT NULL UNIQUE,
    booking_id UUID NOT NULL REFERENCES bookings(id),
    payment_id UUID REFERENCES payments(id),
    razorpay_payment_id VARCHAR,
    razorpay_refund_id VARCHAR UNIQUE,
    amount NUMERIC(14, 2) NOT NULL CHECK (amount > 0),
    recover_from_partner NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (recover_from_partner >= 0),
    recovery_withdrawal_id UUID REFERENCES partner_withdrawals(id),
    reason TEXT NOT NULL,
    method VARCHAR NOT NULL CHECK (method IN ('RAZORPAY', 'MANUAL')),
    manual_reference VARCHAR,
    status VARCHAR NOT NULL CHECK (status IN ('REQUESTED', 'PROCESSING', 'PROCESSED', 'FAILED', 'REJECTED')),
    failure_reason TEXT,
    requested_by VARCHAR NOT NULL,
    decided_by VARCHAR,
    decision_note TEXT,
    created_at TIMESTAMP NOT NULL,
    decided_at TIMESTAMP,
    processed_at TIMESTAMP,
    updated_at TIMESTAMP NOT NULL,
    CHECK (recover_from_partner <= amount)
);
CREATE INDEX IF NOT EXISTS ix_refunds_booking_id ON refunds (booking_id);
CREATE INDEX IF NOT EXISTS ix_refunds_status ON refunds (status);
CREATE INDEX IF NOT EXISTS ix_refunds_created_at ON refunds (created_at);
CREATE INDEX IF NOT EXISTS ix_refunds_recovery_withdrawal_id ON refunds (recovery_withdrawal_id);

CREATE TABLE IF NOT EXISTS financial_ledger (
    id UUID PRIMARY KEY,
    journal_ref VARCHAR NOT NULL,
    entry_ref VARCHAR NOT NULL UNIQUE,
    entry_type VARCHAR NOT NULL,
    account VARCHAR NOT NULL CHECK (account IN (
        'GATEWAY', 'PLATFORM_COMMISSION', 'PLATFORM_TRUST_FEE', 'GST_PAYABLE', 'PARTNER_PAYABLE', 'REFUNDS'
    )),
    debit NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (debit >= 0),
    credit NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (credit >= 0),
    booking_id UUID REFERENCES bookings(id),
    payment_id UUID REFERENCES payments(id),
    refund_id UUID REFERENCES refunds(id),
    withdrawal_id UUID REFERENCES partner_withdrawals(id),
    partner_id UUID REFERENCES partners(id),
    customer_id UUID REFERENCES users(id),
    description TEXT,
    created_by VARCHAR NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL,
    CHECK (debit = 0 OR credit = 0)
);
CREATE INDEX IF NOT EXISTS ix_financial_ledger_journal_ref ON financial_ledger (journal_ref);
CREATE INDEX IF NOT EXISTS ix_financial_ledger_entry_type ON financial_ledger (entry_type);
CREATE INDEX IF NOT EXISTS ix_financial_ledger_account ON financial_ledger (account);
CREATE INDEX IF NOT EXISTS ix_financial_ledger_booking_id ON financial_ledger (booking_id);
CREATE INDEX IF NOT EXISTS ix_financial_ledger_partner_id ON financial_ledger (partner_id);
CREATE INDEX IF NOT EXISTS ix_financial_ledger_created_at ON financial_ledger (created_at);

-- The ledger is append-only. A wrong entry is corrected with a new
-- ADJUSTMENT journal, never by editing or deleting a line.
-- search_path is pinned (security audit, 6 Dec 2026) so the function can
-- never pick up a same-named object someone creates in another schema;
-- Supabase's linter flags functions without it. The body names no table.
CREATE OR REPLACE FUNCTION gigezee_ledger_is_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'financial_ledger is append-only: post an adjustment instead of %', TG_OP;
END;
$$ LANGUAGE plpgsql SET search_path = '';

DROP TRIGGER IF EXISTS financial_ledger_append_only ON financial_ledger;
CREATE TRIGGER financial_ledger_append_only
    BEFORE UPDATE OR DELETE ON financial_ledger
    FOR EACH ROW EXECUTE FUNCTION gigezee_ledger_is_append_only();


-- ---------------------------------------------------------------------
-- 6. Complaints and notifications
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS partner_complaints (
    id UUID PRIMARY KEY,
    booking_id UUID NOT NULL REFERENCES bookings(id),
    partner_id UUID NOT NULL REFERENCES partners(id),
    customer_id UUID NOT NULL REFERENCES users(id),
    category VARCHAR NOT NULL,
    description TEXT NOT NULL,
    status VARCHAR NOT NULL CHECK (status IN ('OPEN', 'INVESTIGATING', 'RESOLVED', 'DISMISSED')),
    priority VARCHAR NOT NULL DEFAULT 'NORMAL' CHECK (priority IN ('LOW', 'NORMAL', 'HIGH', 'URGENT')),
    assigned_to VARCHAR,
    resolution_notes TEXT,
    created_at TIMESTAMP NOT NULL,
    closed_at TIMESTAMP,
    CONSTRAINT uq_partner_complaint_booking UNIQUE (booking_id, partner_id)
);
CREATE INDEX IF NOT EXISTS ix_partner_complaints_booking_id ON partner_complaints (booking_id);
CREATE INDEX IF NOT EXISTS ix_partner_complaints_partner_id ON partner_complaints (partner_id);
CREATE INDEX IF NOT EXISTS ix_partner_complaints_customer_id ON partner_complaints (customer_id);
CREATE INDEX IF NOT EXISTS ix_partner_complaints_status ON partner_complaints (status);
CREATE INDEX IF NOT EXISTS ix_partner_complaints_created_at ON partner_complaints (created_at);

CREATE TABLE IF NOT EXISTS dispute_history (
    id UUID PRIMARY KEY,
    complaint_kind VARCHAR NOT NULL CHECK (complaint_kind IN ('CUSTOMER', 'PARTNER')),
    complaint_id UUID NOT NULL,
    booking_id UUID NOT NULL REFERENCES bookings(id),
    actor_type VARCHAR NOT NULL,
    actor_email VARCHAR,
    actor_user_id UUID,
    action VARCHAR NOT NULL,
    from_status VARCHAR,
    to_status VARCHAR,
    note TEXT,
    created_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_dispute_history_complaint_id ON dispute_history (complaint_id);
CREATE INDEX IF NOT EXISTS ix_dispute_history_booking_id ON dispute_history (booking_id);
CREATE INDEX IF NOT EXISTS ix_dispute_history_created_at ON dispute_history (created_at);

CREATE TABLE IF NOT EXISTS notification_deliveries (
    id UUID PRIMARY KEY,
    user_id UUID REFERENCES users(id),
    booking_id UUID,
    channel VARCHAR NOT NULL CHECK (channel IN ('SMS', 'EMAIL')),
    template VARCHAR NOT NULL,
    destination VARCHAR,
    status VARCHAR NOT NULL CHECK (status IN ('SENT', 'FAILED', 'SKIPPED')),
    provider VARCHAR,
    provider_ref VARCHAR,
    error VARCHAR,
    created_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_notification_deliveries_user_id ON notification_deliveries (user_id);
CREATE INDEX IF NOT EXISTS ix_notification_deliveries_booking_id ON notification_deliveries (booking_id);
CREATE INDEX IF NOT EXISTS ix_notification_deliveries_template ON notification_deliveries (template);
CREATE INDEX IF NOT EXISTS ix_notification_deliveries_status ON notification_deliveries (status);
CREATE INDEX IF NOT EXISTS ix_notification_deliveries_created_at ON notification_deliveries (created_at);


-- ---------------------------------------------------------------------
-- 7. Close every new table to Supabase's public REST API
--
-- The backend connects as the owner, which bypasses RLS. Turning RLS on
-- with no policy, and revoking the browser roles' grants, means the anon
-- key (which ships in the app) can read none of this.
-- ---------------------------------------------------------------------

DO $$
DECLARE t text; r text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'admin_sessions', 'booking_verifications', 'verification_attempts',
        'booking_service_reports', 'booking_status_history', 'service_evidence',
        'evidence_blobs', 'payments', 'payment_webhook_events', 'refunds',
        'financial_ledger', 'partner_complaints', 'dispute_history',
        'notification_deliveries'
    ] LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
        FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                EXECUTE format('REVOKE ALL ON public.%I FROM %I', t, r);
            END IF;
        END LOOP;
    END LOOP;
END $$;


-- ---------------------------------------------------------------------
-- 8. The private evidence bucket (Supabase only)
--
-- Not public: files are shown only through signed URLs the backend issues
-- after checking who is asking. A restrictive policy denies the browser
-- roles any access to this bucket, whatever other storage policies say.
-- The service role (the backend) bypasses RLS.
-- ---------------------------------------------------------------------

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'storage' AND table_name = 'buckets') THEN
        BEGIN
            EXECUTE $sql$
                INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
                VALUES ('gigezee-evidence', 'gigezee-evidence', false, 41943040,
                        ARRAY['image/jpeg', 'image/png', 'image/webp', 'video/mp4', 'video/webm', 'video/quicktime'])
                ON CONFLICT (id) DO UPDATE SET public = false
            $sql$;
        EXCEPTION WHEN others THEN
            RAISE NOTICE 'Evidence bucket not created here (%); the backend creates it on first upload.', SQLERRM;
        END;

        BEGIN
            EXECUTE 'DROP POLICY IF EXISTS "evidence is server only" ON storage.objects';
            EXECUTE $sql$
                CREATE POLICY "evidence is server only" ON storage.objects
                    AS RESTRICTIVE FOR ALL TO anon, authenticated
                    USING (bucket_id <> 'gigezee-evidence')
                    WITH CHECK (bucket_id <> 'gigezee-evidence')
            $sql$;
        EXCEPTION WHEN others THEN
            RAISE NOTICE 'Storage policy not created (%). Run this section in the Supabase SQL editor.', SQLERRM;
        END;
    END IF;
END $$;
