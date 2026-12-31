from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from .auth import audit, owner

router = APIRouter()


class DailyCost(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    day: date
    amount: Decimal = Field(ge=0, max_digits=16, decimal_places=6, allow_inf_nan=False)
    reason: str = Field(min_length=3, max_length=240)
    revision: int = Field(ge=0, le=2147483646)


@router.put("/admin/analytics/infrastructure")
def infrastructure(body: DailyCost, request: Request, actor=Depends(owner)):
    if not date(1970, 1, 1) <= body.day <= datetime.now(timezone.utc).date():
        raise HTTPException(422, "invalid_period")
    with request.app.state.pool.connection() as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(1579,%s)", (body.day.toordinal(),))
        last = db.execute(
            "SELECT revision,amount,reason FROM infrastructure_costs WHERE day=%s ORDER BY revision DESC LIMIT 1",
            (body.day,),
        ).fetchone()
        if last and body.amount == last["amount"] and body.reason == last["reason"]:
            return last
        if body.revision != (last["revision"] if last else 0):
            raise HTTPException(409, "version_conflict")
        row = db.execute(
            """INSERT INTO infrastructure_costs(day,revision,amount,reason) VALUES(%s,%s,%s,%s)
            RETURNING revision,amount,reason""",
            (body.day, body.revision + 1, body.amount, body.reason),
        ).fetchone()
        audit(
            db,
            "infrastructure.updated",
            f"{body.day} v{row['revision']} USD {body.amount}",
            body.reason,
        )
        return row


SUMMARY = """
WITH activity AS (
    SELECT user_id,created_at FROM analytics_events
    WHERE user_id IS NOT NULL AND created_at>=least(%(a)s,%(end)s-interval '30 days') AND created_at<%(end)s
    AND event IN ('message_sent','branch_started','response_saved')
), gaps AS (
    SELECT *,created_at-lag(created_at) OVER(PARTITION BY user_id ORDER BY created_at) AS gap
    FROM activity WHERE created_at>=%(a)s
), sessions AS (
    SELECT user_id,session_id,extract(epoch FROM max(created_at)-min(created_at)) AS duration
    FROM (SELECT *,sum((gap IS NULL OR gap>=make_interval(mins=>%(gap)s))::int)
        OVER(PARTITION BY user_id ORDER BY created_at) AS session_id FROM gaps) s
    GROUP BY user_id,session_id
), cohort AS (
    SELECT id,created_at FROM users WHERE created_at>=%(a)s AND created_at<%(end)s
), retention AS (
    SELECT day, round(100*avg((EXISTS(SELECT 1 FROM activity e WHERE e.user_id=u.id
        AND e.created_at::date=u.created_at::date+day))::int),2) AS rate
    FROM cohort u CROSS JOIN (VALUES(1),(7),(30)) AS d(day)
    WHERE u.created_at::date+day<%(end)s::date GROUP BY day
), orders AS (
    SELECT * FROM payment_orders WHERE paid_at>=%(a)s AND paid_at<%(end)s
), ledger AS (
    SELECT * FROM token_transactions WHERE created_at>=%(a)s AND created_at<%(end)s AND status='confirmed'
), bonus AS (
    SELECT user_id,min(created_at) AS first_bonus FROM ledger WHERE kind IN ('promo','bonus') GROUP BY user_id
), jobs AS (
    SELECT * FROM generation_metrics WHERE finished_at>=%(a)s AND finished_at<%(end)s
)
SELECT (SELECT count(*) FROM users WHERE created_at<%(end)s) AS total_users,
(SELECT count(*) FROM cohort) AS registrations,
(SELECT count(*) FROM messages WHERE role='user' AND created_at>=%(a)s AND created_at<%(end)s) AS messages,
(SELECT count(*) FROM chats WHERE created_at>=%(a)s AND created_at<%(end)s) AS chats,
(SELECT count(*) FROM story_branches WHERE created_at>=%(a)s AND created_at<%(end)s) AS branches,
(SELECT count(DISTINCT user_id) FROM activity WHERE created_at>=%(end)s-interval '1 day') AS dau,
(SELECT count(DISTINCT user_id) FROM activity WHERE created_at>=%(end)s-interval '7 days') AS wau,
(SELECT count(DISTINCT user_id) FROM activity WHERE created_at>=%(end)s-interval '30 days') AS mau,
(SELECT count(DISTINCT user_id) FROM gaps) AS active_users,
(SELECT count(*) FROM sessions) AS sessions,
(SELECT round(avg(duration),2) FROM sessions) AS session_seconds,
(SELECT rate FROM retention WHERE day=1) AS d1,
(SELECT rate FROM retention WHERE day=7) AS d7,
(SELECT rate FROM retention WHERE day=30) AS d30,
(SELECT round(avg((EXISTS(SELECT 1 FROM chats c WHERE c.user_id=u.id AND c.created_at<%(end)s))::int)*100,2) FROM cohort u) AS first_chat,
(SELECT round(avg((EXISTS(SELECT 1 FROM orders p WHERE p.user_id=b.user_id AND p.paid_at>b.first_bonus))::int)*100,2)
 FROM bonus b WHERE NOT EXISTS(SELECT 1 FROM payment_orders p WHERE p.user_id=b.user_id AND p.paid_at<=b.first_bonus)) AS first_purchase,
(SELECT coalesce(sum(amount),0) FROM orders) AS gross_xtr,
(SELECT coalesce(sum(amount),0) FROM payment_orders WHERE refunded_at>=%(a)s AND refunded_at<%(end)s) AS refunds_xtr,
(SELECT count(DISTINCT user_id) FROM orders) AS paying_users,
(SELECT coalesce(sum(tokens),0) FROM orders) AS tokens_purchased,
(SELECT coalesce(-sum(amount),0) FROM ledger WHERE kind='spend') AS spent,
(SELECT coalesce(-sum(amount),0) FROM ledger WHERE kind='refund') AS tokens_refunded,
(SELECT coalesce(sum(amount),0) FROM ledger WHERE kind IN ('bonus','promo','adjustment') AND amount>0) AS granted,
(SELECT sum(cost) FROM media_assets WHERE created_at>=%(a)s AND created_at<%(end)s) AS media_cost,
(SELECT sum(cost) FROM service_usage WHERE created_at>=%(a)s AND created_at<%(end)s) AS service_cost,
(SELECT count(*) FROM service_usage WHERE created_at>=%(a)s AND created_at<%(end)s AND cost IS NULL) AS unpriced_services,
(SELECT count(*) FROM media_assets WHERE created_at>=%(a)s AND created_at<%(end)s AND provider IS NOT NULL AND cost IS NULL) AS unpriced_media,
count(*) FILTER(WHERE cost IS NULL) AS unpriced_jobs,
count(*) FILTER(WHERE success) AS answers,count(*) FILTER(WHERE status='failed') AS failures,
count(*) FILTER(WHERE status='cancelled') AS cancelled,
round(avg(success::int) FILTER(WHERE status<>'cancelled')*100,2) AS success_pct,
round(avg(extract(epoch FROM finished_at-created_at)) FILTER(WHERE success),2) AS avg_generation_seconds,
sum(cost) AS ai_model_cost,
count(*) FILTER(WHERE cost IS NULL AND success) AS missing_cost,
CASE WHEN count(*) FILTER(WHERE cost IS NULL)=0 THEN
    round(sum(cost)/nullif(count(*) FILTER(WHERE success),0),9) END AS cost_per_answer
FROM jobs
"""

SERIES = """
WITH days AS (SELECT generate_series(%(a)s::date,%(b)s::date,interval '1 day')::date AS day),
registrations AS (SELECT created_at::date AS day,count(*) AS signups FROM users WHERE created_at>=%(a)s AND created_at<%(end)s GROUP BY 1),
activity AS (SELECT created_at::date AS day,count(DISTINCT user_id) AS active FROM analytics_events WHERE created_at>=%(a)s AND created_at<%(end)s AND event IN ('message_sent','branch_started','response_saved') GROUP BY 1),
messages_by_day AS (SELECT created_at::date AS day,count(*) AS sent FROM messages WHERE role='user' AND created_at>=%(a)s AND created_at<%(end)s GROUP BY 1),
payments AS (SELECT paid_at::date AS day,count(*) AS purchases,sum(amount) AS gross FROM payment_orders WHERE paid_at>=%(a)s AND paid_at<%(end)s GROUP BY 1),
refunds AS (SELECT refunded_at::date AS day,sum(amount) AS refunded FROM payment_orders WHERE refunded_at>=%(a)s AND refunded_at<%(end)s GROUP BY 1),
session_starts AS (SELECT created_at::date AS day,count(*) AS sessions FROM (
    SELECT created_at,created_at-lag(created_at) OVER(PARTITION BY user_id ORDER BY created_at) AS gap
    FROM analytics_events WHERE user_id IS NOT NULL AND created_at>=%(a)s AND created_at<%(end)s
    AND event IN ('message_sent','branch_started','response_saved')) e
    WHERE gap IS NULL OR gap>=make_interval(mins=>%(gap)s) GROUP BY 1),
media AS (SELECT created_at::date AS day,sum(cost) AS media_cost,count(*) FILTER(WHERE provider IS NOT NULL AND cost IS NULL) AS unpriced_media
    FROM media_assets WHERE created_at>=%(a)s AND created_at<%(end)s GROUP BY 1),
services AS (SELECT created_at::date AS day,sum(cost) AS service_cost,count(*) FILTER(WHERE cost IS NULL) AS unpriced_services
    FROM service_usage WHERE created_at>=%(a)s AND created_at<%(end)s GROUP BY 1),
expenses AS (SELECT finished_at::date AS day,sum(cost) AS cost,count(*) FILTER(WHERE cost IS NULL) AS unpriced_jobs FROM generation_metrics WHERE finished_at>=%(a)s AND finished_at<%(end)s GROUP BY 1)
SELECT day,coalesce(signups,0) AS registrations,coalesce(active,0) AS active,coalesce(sent,0) AS messages,coalesce(purchases,0) AS purchases,coalesce(gross,0) AS gross_xtr,cost,
    coalesce(refunded,0) AS refunds_xtr,coalesce(sessions,0) AS sessions,media_cost,unpriced_jobs,unpriced_media,service_cost,coalesce(unpriced_services,0) AS unpriced_services
FROM days LEFT JOIN registrations USING(day) LEFT JOIN activity USING(day) LEFT JOIN messages_by_day USING(day)
LEFT JOIN session_starts USING(day) LEFT JOIN refunds USING(day) LEFT JOIN media USING(day)
LEFT JOIN services USING(day)
LEFT JOIN payments USING(day) LEFT JOIN expenses USING(day) ORDER BY day
"""


def contribution(row, rate):
    net = row["gross_xtr"] - row["refunds_xtr"]
    row["net_xtr"] = net
    revenue = net * rate if rate else None
    row["net_usd"] = revenue
    known = not (
        row["unpriced_jobs"] or row["unpriced_media"] or row["unpriced_services"]
    )
    expense = (
        (row.get("ai_model_cost", row.get("cost")) or 0)
        + (row["media_cost"] or 0)
        + (row["service_cost"] or 0)
        + (row["infrastructure_cost"] or 0)
    )
    row["margin_usd"] = revenue - expense if known and revenue is not None else None


@router.get("/admin/analytics")
def summary(
    request: Request,
    days: int = Query(7, ge=1, le=366),
    since: date | None = None,
    until: date | None = None,
    detail: bool = False,
    actor=Depends(owner),
):
    now = datetime.now(timezone.utc)
    last = until or now.date()
    if last > now.date() or last < date(1970, 1, 1):
        raise HTTPException(422, "invalid_period")
    first = since or last - timedelta(days=days - 1)
    if not 0 <= (last - first).days < 366:
        raise HTTPException(422, "invalid_period")
    end = min(now, datetime.combine(last + timedelta(days=1), time.min, timezone.utc))
    params = {
        "a": datetime.combine(first, time.min, timezone.utc),
        "b": last,
        "end": end,
        "gap": request.app.state.config.session_gap_minutes,
    }
    with request.app.state.pool.connection() as db, db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        db.execute("SET LOCAL TIME ZONE 'UTC'")
        stats = db.execute(SUMMARY, params).fetchone()
        stats["messages_per_user"] = (
            round(stats["messages"] / stats["active_users"], 2)
            if stats["active_users"]
            else None
        )
        rate = Decimal(str(request.app.state.config.net_usd_per_star))
        entries = db.execute(
            """SELECT DISTINCT ON (day) day,revision,amount,reason FROM infrastructure_costs
            WHERE day BETWEEN %s AND %s ORDER BY day,revision DESC""",
            (first, last),
        ).fetchall()
        by_day = {entry["day"]: entry["amount"] for entry in entries}
        stats["infrastructure_cost"] = sum(by_day.values()) if entries else None
        stats["infrastructure_days"] = len(entries)
        contribution(stats, rate)
        if not detail:
            return stats
        models = db.execute(
            """SELECT m.id,m.name,g.provider,count(*) FILTER(WHERE success) AS answers,
            count(*) FILTER(WHERE g.status='failed') AS failures,sum(g.cost) AS cost,
            count(*) FILTER(WHERE g.cost_source='tariff') AS estimated,
            count(*) FILTER(WHERE g.kind='retry') AS retries,
            count(*) FILTER(WHERE g.cost IS NULL) AS unpriced,
            count(*) FILTER(WHERE g.success AND g.cost IS NULL) AS missing
            FROM generation_metrics g JOIN ai_models m ON m.id=g.model_id
            WHERE g.finished_at>=%(a)s AND g.finished_at<%(end)s GROUP BY m.id,g.provider ORDER BY answers DESC,m.id""",
            params,
        ).fetchall()
        for model in models:
            model["margin_usd"] = None
            if stats["answers"] and rate and not model["unpriced"]:
                share = stats["net_usd"] * model["answers"] / stats["answers"]
                model["margin_usd"] = round(share - model["cost"], 9)
        series = db.execute(SERIES, params).fetchall()
        for row in series:
            row["infrastructure_cost"] = by_day.get(row["day"])
            contribution(row, rate)
        services = db.execute(
            """SELECT service,model,count(*) AS requests,sum(cost) AS cost,
            count(*) FILTER(WHERE failed) AS failures,round(avg(elapsed_ms)) AS latency_ms,
            count(*) FILTER(WHERE source='tariff') AS estimated,
            count(*) FILTER(WHERE cost IS NULL) AS unpriced FROM service_usage
            WHERE created_at>=%(a)s AND created_at<%(end)s GROUP BY service,model ORDER BY 1,2""",
            params,
        ).fetchall()
        media = db.execute(
            """SELECT kind,provider,count(*) AS requests,sum(cost) AS cost FROM media_assets
            WHERE provider IS NOT NULL AND created_at>=%(a)s AND created_at<%(end)s GROUP BY kind,provider ORDER BY 1,2""",
            params,
        ).fetchall()
        popular = db.execute(
            """WITH counts AS (SELECT character_id,count(*) AS launches FROM story_branches
            WHERE created_at>=%(a)s AND created_at<%(end)s GROUP BY character_id)
            (SELECT 'character' AS kind,c.name||' #'||c.id AS name,n.launches FROM counts n JOIN characters c ON c.id=n.character_id ORDER BY launches DESC,name LIMIT 10)
            UNION ALL
            (SELECT 'genre',t.tag,sum(n.launches) AS launches FROM counts n JOIN character_tags t USING(character_id)
            WHERE t.kind='genres' GROUP BY t.tag ORDER BY launches DESC,t.tag LIMIT 10)""",
            params,
        ).fetchall()
        return {
            "metrics": stats,
            "infrastructure": entries,
            "series": series,
            "net_usd_per_star": rate or None,
            "models": models,
            "media": media,
            "services": services,
            "popular": popular,
        }
