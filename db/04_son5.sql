-- maconu: liderlikte son 5 tahmin noktalari (2=sonucu bildi, 1=sadece kornerden puan, 0=puan yok)
drop function if exists public.leaderboard(text);
create or replace function public.leaderboard(period text default 'all')
returns table (rnk bigint, user_id uuid, username text, avatar_url text, points bigint, exact bigint, played bigint, last5 smallint[])
language sql stable security definer set search_path = '' as $$
  with s as (
    select p.user_id, sum(p.points)::bigint as points,
           count(*) filter (where p.home_goals = e.home_goals and p.away_goals = e.away_goals)::bigint as exact,
           count(*)::bigint as played
    from public.predictions p join public.events e on e.id = p.event_id
    where p.points is not null
      and (period <> 'week' or e.kickoff >= date_trunc('week', now() at time zone 'Europe/Istanbul') at time zone 'Europe/Istanbul')
    group by p.user_id
  ), r as (
    select rank() over (order by s.points desc, s.exact desc, pr.created_at asc) as rnk,
           s.user_id, pr.username, pr.avatar_url, s.points, s.exact, s.played
    from s join public.profiles pr on pr.id = s.user_id
    where pr.username is not null
  )
  select r.*,
    (select array_agg(x.c order by x.k) from (
       select (case when sign(p.home_goals - p.away_goals) = sign(e.home_goals - e.away_goals) then 2
                    when p.points > 0 then 1 else 0 end)::smallint as c, e.kickoff as k
       from public.predictions p join public.events e on e.id = p.event_id
       where p.user_id = r.user_id and p.points is not null
       order by e.kickoff desc limit 5) x) as last5
  from r where r.rnk <= 100 or r.user_id = (select auth.uid()) order by r.rnk limit 101;
$$;
revoke all on function public.leaderboard(text) from public;
grant execute on function public.leaderboard(text) to anon, authenticated;
select 'ok' as sonuc;
