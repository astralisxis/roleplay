CREATE OR REPLACE VIEW reconciliation AS
SELECT a.user_id,a.balance,a.reserved,
 coalesce((SELECT sum(amount) FROM token_transactions t WHERE t.user_id=a.user_id),0) AS ledger,
 (SELECT count(*) FROM token_reservations r WHERE r.user_id=a.user_id AND r.status='reserved') +
 coalesce((SELECT sum(tokens) FROM payment_orders o WHERE o.user_id=a.user_id AND o.status='refunding'),0) AS held
FROM token_accounts a;
CREATE INDEX pending_generation ON generation_jobs(created_at) WHERE status='pending';
CREATE INDEX pending_reservations ON token_reservations(expires) WHERE status='reserved';
