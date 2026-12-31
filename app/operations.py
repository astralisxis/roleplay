"""Owner diagnostics. Read-only snapshots; never replay a payment during reconciliation."""

from fastapi import APIRouter, Depends, Request

from .auth import owner

router = APIRouter()


@router.get("/admin/queues")
def queues(request: Request, actor=Depends(owner)):
    with request.app.state.pool.connection() as db:
        rows = db.execute("""
            SELECT queue, count(*) FILTER(WHERE status='pending') AS pending,
            count(*) FILTER(WHERE status='running') AS running,
            count(*) FILTER(WHERE status='running' AND deadline<=now()) AS expired,
            count(*) FILTER(WHERE status='failed') AS failed
            FROM (
                SELECT 'generation' AS queue,status,lease_until AS deadline FROM generation_jobs WHERE status IN ('pending','running','failed')
                UNION ALL SELECT 'memory',status,retry_at FROM memory_jobs WHERE status IN ('pending','running','failed')
                UNION ALL SELECT 'moderation',status,retry_at FROM moderation_jobs WHERE status IN ('pending','running','failed')
                UNION ALL SELECT 'media',CASE WHEN status='processing' THEN 'running' ELSE status END,created_at+interval '10 minutes'
                    FROM media_assets WHERE status IN ('processing','failed')
            ) work GROUP BY queue""").fetchall()
    return {row.pop("queue"): row for row in rows}


@router.get("/admin/payments/reconciliation")
def reconciliation(request: Request, actor=Depends(owner)):
    with request.app.state.pool.connection() as db, db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        db.execute("SET LOCAL statement_timeout='10s'")
        result = db.execute("""
            WITH entries AS (
                SELECT user_id, reference,
                    count(*) FILTER(WHERE kind='purchase') AS purchases,
                    count(*) FILTER(WHERE kind='refund') AS refunds,
                    sum(amount) FILTER(WHERE kind='purchase') AS credit,
                    sum(amount) FILTER(WHERE kind='refund') AS debit
                FROM token_transactions WHERE kind IN ('purchase','refund') AND status='confirmed'
                GROUP BY user_id,reference
            ), problems AS (
                SELECT coalesce(o.id::text,e.reference) AS ref FROM payment_orders o
                FULL JOIN entries e ON o.user_id=e.user_id AND o.id::text=e.reference
                WHERE o.id IS NULL OR o.status NOT IN ('created','paid','refunding','refunded')
                OR (o.status<>'created') IS DISTINCT FROM (o.charge_id IS NOT NULL AND o.paid_at IS NOT NULL)
                OR (o.status='refunded') IS DISTINCT FROM (o.refunded_at IS NOT NULL)
                OR coalesce(e.purchases,0)<>(o.status<>'created')::int
                OR coalesce(e.refunds,0)<>(o.status='refunded')::int
                OR (e.purchases>0 AND e.credit<>o.tokens) OR (e.refunds>0 AND e.debit<>-o.tokens)
            ), accounts AS (
                SELECT user_id FROM reconciliation WHERE balance<>ledger OR reserved<>held
            ), refunds AS (SELECT id FROM payment_orders WHERE status='refunding')
            SELECT now() AS checked_at,
                (SELECT count(*) FROM accounts) AS accounts,
                ARRAY(SELECT user_id FROM accounts ORDER BY user_id LIMIT 20) AS account_ids,
                (SELECT count(*) FROM problems) AS orders,
                ARRAY(SELECT ref FROM problems ORDER BY ref LIMIT 20) AS order_ids,
                (SELECT count(*) FROM refunds) AS pending,
                ARRAY(SELECT id FROM refunds ORDER BY id LIMIT 20) AS refund_ids
        """).fetchone()
    return result
