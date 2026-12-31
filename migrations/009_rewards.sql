ALTER TABLE promo_codes ADD COLUMN enabled boolean NOT NULL DEFAULT true;
ALTER TABLE promo_codes ADD COLUMN activation_limit int;
UPDATE promo_codes p SET activation_limit=remaining+(
    SELECT count(*) FROM token_transactions t WHERE t.kind='promo' AND t.reference=p.code
);
ALTER TABLE promo_codes ALTER COLUMN activation_limit SET NOT NULL;
ALTER TABLE promo_codes ADD CHECK (remaining<=activation_limit);
CREATE INDEX account_history ON token_transactions(user_id, id DESC);
CREATE INDEX order_history ON payment_orders(user_id, created_at DESC);
CREATE INDEX user_activity ON analytics_events(user_id,created_at);
