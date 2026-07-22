INSERT INTO customers (id, name, account_tier, owner) VALUES
  (1, 'Client X', 'enterprise', 'Avery Stone'),
  (2, 'Client Y', 'business', 'Jordan Lee'),
  (3, 'Client Z', 'enterprise', 'Morgan Reed');
INSERT INTO issues (id, customer_id, title, category, status, priority, created_at) VALUES
  (1, 1, 'Billing invoice discrepancy', 'Billing', 'open', 'high', '2026-07-10T00:00:00Z'),
  (2, 1, 'Regional service outage', 'Outage', 'in_progress', 'critical', '2026-07-12T00:00:00Z'),
  (3, 2, 'Payment retry failure', 'Payment', 'open', 'medium', '2026-07-14T00:00:00Z'),
  (4, 3, 'Contract renewal terms', 'Contract', 'open', 'high', '2026-07-08T00:00:00Z'),
  (5, 3, 'Support response delay', 'Support', 'resolved', 'low', '2026-07-05T00:00:00Z');
INSERT INTO issue_updates (issue_id, update_text, updated_by, created_at) VALUES
  (1, 'Finance is reconciling the invoice line items.', 'support.demo', '2026-07-11T00:00:00Z'),
  (2, 'Mitigation deployed; root-cause analysis remains open.', 'support.demo', '2026-07-13T00:00:00Z'),
  (3, 'Payment gateway logs requested from the customer.', 'support.demo', '2026-07-15T00:00:00Z'),
  (4, 'Legal review is awaiting the customer''s redlines.', 'admin.demo', '2026-07-09T00:00:00Z'),
  (5, 'Response-time target restored and customer notified.', 'support.demo', '2026-07-06T00:00:00Z');
INSERT INTO user_roles (username, role) VALUES
  ('sales.demo', 'sales_user'), ('support.demo', 'support_user'), ('admin.demo', 'admin');
SELECT setval('customers_id_seq', 3, true);
SELECT setval('issues_id_seq', 5, true);

