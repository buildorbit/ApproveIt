-- Disposable demo credentials; never use these for a real database.
CREATE ROLE approveit_readonly LOGIN PASSWORD 'approveit_readonly_test';

CREATE TABLE public.monthly_revenue (
    month date PRIMARY KEY,
    revenue_eur numeric(12, 2) NOT NULL,
    orders integer NOT NULL
);
INSERT INTO public.monthly_revenue (month, revenue_eur, orders) VALUES
    ('2026-01-01', 125000.00, 1250),
    ('2026-02-01', 118500.00, 1190),
    ('2026-03-01', 101200.00, 1035);

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE approveit_demo TO approveit_readonly;
GRANT USAGE ON SCHEMA public TO approveit_readonly;
GRANT SELECT ON public.monthly_revenue TO approveit_readonly;
