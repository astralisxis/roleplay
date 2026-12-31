CREATE INDEX generation_holds ON token_reservations(user_id) WHERE status='reserved';
CREATE INDEX refund_holds ON payment_orders(user_id) WHERE status='refunding';
CREATE INDEX unfinished_media ON media_assets(created_at) WHERE status='processing';
