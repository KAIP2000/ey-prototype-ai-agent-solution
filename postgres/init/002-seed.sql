INSERT INTO customers (id, name, account_tier, owner) VALUES
  (1, 'Client X', 'Enterprise', 'Avery Stone'),
  (2, 'Client Y', 'Pro', 'Jordan Lee'),
  (3, 'Client Z', 'Enterprise', 'Morgan Reed');

INSERT INTO customer_contacts (id, customer_id, name, email, role, is_primary) VALUES
  (1, 1, 'Jane Smith', 'jane.smith@clientx.example', 'CTO', true),
  (2, 1, 'Priya Patel', 'priya.patel@clientx.example', 'Procurement', false),
  (3, 2, 'Luis Romero', 'luis.romero@clienty.example', 'Lead Admin', true),
  (4, 3, 'Nora Chen', 'nora.chen@clientz.example', 'VP Engineering', false);

INSERT INTO subscriptions (id, customer_id, arr_usd, renewal_date, churn_risk) VALUES
  (1, 1, 450000.00, '2026-08-07', 'medium'),
  (2, 2, 180000.00, '2027-01-15', 'low'),
  (3, 3, 300000.00, '2026-09-30', 'high');

INSERT INTO products (id, name, category, current_version) VALUES
  (1, 'Billing API', 'Billing API', '3.4'),
  (2, 'Cloud Infrastructure', 'Cloud Infrastructure', '2026.7'),
  (3, 'Payments Gateway', 'Payments', '5.2');

INSERT INTO customer_products (id, customer_id, product_id, environment, sla_tier) VALUES
  (1, 1, 1, 'production', 'platinum_24x7'),
  (2, 1, 2, 'production', 'gold'),
  (3, 2, 3, 'production', 'standard'),
  (4, 3, 2, 'production', 'platinum_24x7');

INSERT INTO issues (id, customer_id, title, category, status, priority, created_at) VALUES
  (1, 1, 'Billing invoice discrepancy', 'Billing', 'open', 'high', '2026-07-10T00:00:00Z'),
  (2, 1, 'Regional service outage', 'Outage', 'in_progress', 'critical', '2026-07-12T00:00:00Z'),
  (3, 2, 'Payment retry failure', 'Payment', 'open', 'medium', '2026-07-14T00:00:00Z'),
  (4, 3, 'Contract renewal terms', 'Contract', 'open', 'high', '2026-07-08T00:00:00Z'),
  (5, 3, 'Support response delay', 'Support', 'resolved', 'low', '2026-07-05T00:00:00Z');

INSERT INTO issue_updates (id, issue_id, update_text, updated_by, created_at) VALUES
  (1, 1, 'Finance is reconciling the invoice line items.', 'support.demo', '2026-07-11T00:00:00Z'),
  (2, 2, 'Mitigation deployed; root-cause analysis remains open.', 'support.demo', '2026-07-13T00:00:00Z'),
  (3, 3, 'Payment gateway logs requested from the customer.', 'support.demo', '2026-07-15T00:00:00Z'),
  (4, 4, 'Legal review is awaiting the customer''s redlines.', 'admin.demo', '2026-07-09T00:00:00Z'),
  (5, 5, 'Response-time target restored and customer notified.', 'support.demo', '2026-07-06T00:00:00Z');

INSERT INTO next_actions (id, issue_id, recommendation, created_by, created_at) VALUES
  (1, 2, 'Assign a senior reliability engineer and publish the RCA timeline.', 'operations.demo', '2026-07-13T12:00:00Z');

INSERT INTO user_roles (username, role) VALUES
  ('sales.demo', 'sales_user'),
  ('support.demo', 'support_user'),
  ('operations.demo', 'operations_user'),
  ('admin.demo', 'admin');

SELECT setval('customers_id_seq', 3, true);
SELECT setval('customer_contacts_id_seq', 4, true);
SELECT setval('subscriptions_id_seq', 3, true);
SELECT setval('products_id_seq', 3, true);
SELECT setval('customer_products_id_seq', 4, true);
SELECT setval('issues_id_seq', 5, true);
SELECT setval('issue_updates_id_seq', 5, true);
SELECT setval('next_actions_id_seq', 1, true);
