"""시트 탭 statement timeout 진단 (읽기 전용). 공개 로그라 이름·연락처는 찍지 않는다 — 건수·시간·실행계획만."""
import os
import time

import psycopg

KINDS = "('tx_14d','complex_14d','tx_spike','complex_cluster')"
SHEET_COLS = ("kind,id,name,phone,email,addr,url,homepage,prio,score,best_rank,n_issues,headline,why,final,seg,contracts,"
              "touch_count,last_contact_at,last_reply_at,sido,sigungu,last_result,last_note,last_call_at")


def q(c, label, sql, show="rows"):
    t = time.time()
    try:
        rows = c.execute(sql).fetchall()
        dt = time.time() - t
        if show == "rows":
            print(f"[{dt:6.2f}s] {label}")
            for r in rows:
                print("     ", " | ".join("" if v is None else str(v) for v in r))
        elif show == "plan":
            print(f"[{dt:6.2f}s] {label}")
            for r in rows:
                print("     ", r[0])
        else:
            print(f"[{dt:6.2f}s] {label}: {len(rows)}행")
    except Exception as e:
        print(f"[{time.time() - t:6.2f}s] {label}: 실패 {type(e).__name__}: {str(e)[:160]}")


with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
    c.execute("set statement_timeout = '75s'")

    print("== 1. 크기")
    q(c, "DB 전체", "select pg_size_pretty(pg_database_size(current_database()))")
    q(c, "표 크기 상위", """select relname, n_live_tup, n_dead_tup, pg_size_pretty(pg_total_relation_size(relid)), last_autovacuum::timestamp(0), last_autoanalyze::timestamp(0)
                          from pg_stat_user_tables order by pg_total_relation_size(relid) desc limit 14""")

    print("== 2. 역할별 시간 제한")
    q(c, "rolconfig", "select rolname, rolconfig from pg_roles where rolname in ('anon','authenticated','service_role','authenticator','postgres') order by 1")

    print("== 3. 지금 돌고 있는 쿼리")
    q(c, "active", """select state, coalesce(wait_event_type,''), round(extract(epoch from now() - query_start)) s, usename,
                            left(regexp_replace(query, '\\s+', ' ', 'g'), 70)
                     from pg_stat_activity where datname = current_database() and state <> 'idle' and pid <> pg_backend_pid()
                     order by query_start limit 15""")

    print("== 4. cron (최근 24시간)")
    q(c, "job", "select jobname, schedule, active from cron.job order by 1")
    q(c, "실행 요약", """select j.jobname, d.status, count(*), round(avg(extract(epoch from d.end_time - d.start_time))::numeric, 1) avg_s,
                              round(max(extract(epoch from d.end_time - d.start_time))::numeric, 1) max_s, max(d.start_time)::timestamp(0)
                       from cron.job_run_details d join cron.job j using (jobid)
                       where d.start_time > now() - interval '24 hours' group by 1, 2 order by 1, 2""")
    q(c, "실패 메시지", """select j.jobname, d.start_time::timestamp(0), left(regexp_replace(coalesce(d.return_message,''), '\\s+', ' ', 'g'), 110)
                        from cron.job_run_details d join cron.job j using (jobid)
                        where d.start_time > now() - interval '24 hours' and d.status <> 'succeeded' order by d.start_time desc limit 8""")

    print("== 5. 이슈 양 (30일 창)")
    q(c, "종류별 30일", f"select kind, count(*) from issues where created_at > now() - interval '30 days' group by 1 order by 2 desc")
    q(c, "issue_leads 30일", f"""select count(*), count(distinct il.lead_id), count(distinct il.issue_id) from issue_leads il join issues i on i.id = il.issue_id
                               where i.created_at > now() - interval '30 days' and i.kind in {KINDS}""")
    q(c, "주별 이슈·연결 수", f"""select date_trunc('week', i.created_at)::date wk, count(distinct i.id) issues, count(il.lead_id) links
                               from issues i left join issue_leads il on il.issue_id = i.id
                               where i.created_at > now() - interval '70 days' and i.kind in {KINDS} group by 1 order by 1""")
    q(c, "events 종류별", "select type, count(*) from events group by 1 order by 2 desc limit 12")
    q(c, "leads 종류별", "select type, count(*) from leads group by 1 order by 2 desc limit 14")

    print("== 6. 뷰별 걸린 시간")
    q(c, "map_leads count", "select count(*) from map_leads")
    q(c, "sheet_rows kind별", "select kind, count(*) from sheet_rows group by 1 order by 1")
    q(c, "시트 1쪽 (앱과 같은 쿼리)", f"select {SHEET_COLS} from sheet_rows order by kind, prio limit 1000 offset 0", show="n")
    q(c, "시트 2쪽", f"select {SHEET_COLS} from sheet_rows order by kind, prio limit 1000 offset 1000", show="n")
    q(c, "listing_rows", "select * from listing_rows order by prio limit 5000", show="n")
    q(c, "basket_rows count", "select count(*) from basket_rows")
    q(c, "feed_open count", "select count(*) from feed_open")

    print("== 7. 인덱스")
    q(c, "indexes", """select tablename, indexname, pg_size_pretty(pg_relation_size(indexname::regclass)) from pg_indexes
                      where schemaname = 'public' and tablename in ('events','issue_leads','issues','email_candidates','enrollments','loan_contacts','loan_verify')
                      order by 1, 2""")

    print("== 8. 실행계획")
    q(c, "map_leads", "explain (analyze, buffers, costs off) select count(*) from map_leads", show="plan")
    q(c, "sheet_rows 1쪽", f"explain (analyze, buffers, costs off) select {SHEET_COLS} from sheet_rows order by kind, prio limit 1000", show="plan")
