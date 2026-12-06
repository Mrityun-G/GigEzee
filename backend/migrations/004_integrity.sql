-- 004: integrity guards from the QA pass (see reports/BUG_REPORT.md).
--
-- Applied automatically at backend start, after 003, and safe to re-run.
-- Nothing here changes or deletes an existing row.

-- One review per booking (BUG-03). Both phones sync the same order, rating
-- included, and two syncs arriving together used to add the review twice;
-- the live database has bookings rated twice. The backend now locks the
-- booking while it checks, and this index makes the database refuse a
-- second review as well.
--
-- It is created only once no booking has two reviews. Existing duplicates
-- are left for a person to decide on (reports/DATABASE_TEST_REPORT.md has
-- the query to list them); a migration never deletes them.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_indexes
        WHERE schemaname = 'public' AND indexname = 'uq_reviews_booking_id'
    ) AND NOT EXISTS (
        SELECT 1 FROM public.reviews GROUP BY booking_id HAVING count(*) > 1
    ) THEN
        CREATE UNIQUE INDEX uq_reviews_booking_id ON public.reviews (booking_id);
    END IF;
END $$;

-- (Extra parts already have uq_booking_extra_charge, from the model.)

-- Row level security on every table (QA pass). The live project has it,
-- because migrations/002_row_level_security.py was run there by hand, but
-- the backend's own start-up only switched it on for the staff and
-- marketplace tables: a fresh database (a new Supabase project, staging)
-- came up with 21 tables readable through the public anon key. Supabase
-- serves every public table on its REST API; the apps never use it (the
-- browser only uses Supabase for Google sign-in), and the backend owns
-- the tables, so it bypasses RLS. On the live project this changes
-- nothing anyone can see: RLS is already on there with no policies; the
-- browser roles' grants are removed as well, as a second lock.
DO $$
DECLARE
    t text;
    r text;
BEGIN
    FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);

        FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                EXECUTE format('REVOKE ALL ON public.%I FROM %I', t, r);
            END IF;
        END LOOP;
    END LOOP;
END $$;

-- Hardening pass (reports/hardening): the ledger's append-only check is a
-- trigger function and is only ever run by its trigger. Supabase's default
-- privileges let the browser roles call public functions over the REST API
-- (/rpc); nothing should call this one, so they can't. The trigger keeps
-- working: firing a trigger doesn't need EXECUTE, and the backend owns it.
DO $$
DECLARE
    r text;
BEGIN
    IF EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'gigezee_ledger_is_append_only') THEN
        REVOKE EXECUTE ON FUNCTION public.gigezee_ledger_is_append_only() FROM PUBLIC;

        FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                EXECUTE format('REVOKE EXECUTE ON FUNCTION public.gigezee_ledger_is_append_only() FROM %I', r);
            END IF;
        END LOOP;
    END IF;
END $$;
