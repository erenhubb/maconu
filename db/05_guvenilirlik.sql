-- maconu: guvenilirlik sistemi
--  * Zamanlayici: her sabah GitHub'daki veri cekme isini tetikler (GitHub'in kendi zamanlayicisi yedek)
--  * Alarm: veri guncellenmezse / hata olursa / etkinlik sonucu girilmezse telefona bildirim (ntfy)
-- Gizli bilgiler (GitHub token, ntfy konu adi) Vault'ta durur, kodda yazmaz.
create extension if not exists pg_cron;
create extension if not exists pg_net;

create schema if not exists private;
revoke all on schema private from public, anon, authenticated;

create table if not exists private.alarm_state (k text primary key, v text, at timestamptz not null default now());
alter table private.alarm_state enable row level security;

-- Telefona bildirim gonder
create or replace function private.notify(title text, msg text, prio int default 4)
returns void language plpgsql security definer set search_path = '' as $$
declare topic text;
begin
  select decrypted_secret into topic from vault.decrypted_secrets where name = 'ntfy_topic';
  if topic is null then return; end if;
  perform net.http_post(url := 'https://ntfy.sh',
    body := jsonb_build_object('topic', topic, 'title', title, 'message', msg, 'priority', prio,
                               'tags', jsonb_build_array('soccer')),
    headers := '{"Content-Type":"application/json"}'::jsonb);
end $$;

-- GitHub'daki "Veri guncelle" isini baslat
create or replace function private.gh_dispatch()
returns void language plpgsql security definer set search_path = '' as $$
declare tok text; rid bigint;
begin
  select decrypted_secret into tok from vault.decrypted_secrets where name = 'gh_token';
  if tok is null then
    if not exists (select 1 from private.alarm_state where k = 'no_token' and at > now() - interval '3 days') then
      perform private.notify('maconu: zamanlayici beklemede', 'GitHub anahtari (gh_token) Vault''a eklenmemis. Veri sadece GitHub''in kendi zamanlayicisiyla cekiliyor.', 3);
      insert into private.alarm_state(k, v) values ('no_token', '1') on conflict (k) do update set at = now();
    end if;
    return;
  end if;
  select net.http_post(
    url := 'https://api.github.com/repos/erenhubb/maconu/actions/workflows/veri.yml/dispatches',
    body := '{"ref":"main"}'::jsonb,
    headers := jsonb_build_object('Authorization', 'Bearer ' || tok, 'Accept', 'application/vnd.github+json',
                                  'User-Agent', 'maconu-cron', 'X-GitHub-Api-Version', '2022-11-28')) into rid;
  insert into private.alarm_state(k, v) values ('dispatch_req', rid::text)
    on conflict (k) do update set v = excluded.v, at = now();
end $$;

-- Durum dosyasini iste (cevap birkac saniye sonra gelir)
create or replace function private.status_fetch()
returns void language plpgsql security definer set search_path = '' as $$
declare rid bigint;
begin
  select net.http_get('https://raw.githubusercontent.com/erenhubb/maconu/main/data/status.json?t=' || extract(epoch from now())::bigint) into rid;
  insert into private.alarm_state(k, v) values ('status_req', rid::text)
    on conflict (k) do update set v = excluded.v, at = now();
end $$;

-- Gelen cevabi degerlendir, sorun varsa bildir
create or replace function private.status_check()
returns text language plpgsql security definer set search_path = '' as $$
declare r record; d jsonb; rid bigint; did bigint; res text := 'ok';
begin
  -- 1) GitHub tetiklemesi basarili mi? (204 beklenir)
  select v::bigint into did from private.alarm_state where k = 'dispatch_req' and at > now() - interval '20 hours';
  if did is not null then
    select status_code, content into r from net._http_response where id = did;
    if found and coalesce(r.status_code, 0) <> 204 then
      perform private.notify('maconu: GitHub tetiklenemedi',
        'Kod ' || coalesce(r.status_code::text, 'yok') || '. GitHub anahtarinin suresi dolmus olabilir. Claude''a sor.', 4);
      res := 'dispatch_fail';
    end if;
  end if;
  -- 2) Veri bugun guncellendi mi, hatasiz mi?
  select v::bigint into rid from private.alarm_state where k = 'status_req';
  select status_code, content into r from net._http_response where id = rid;
  if not found or r.status_code <> 200 then
    perform private.notify('maconu: durum okunamadi', 'status.json okunamadi (kod ' || coalesce(r.status_code::text, 'yok') || ').', 4);
    return 'status_unreadable';
  end if;
  d := r.content::jsonb;
  if left(d->>'updated', 10) <> to_char(now() at time zone 'utc', 'YYYY-MM-DD') then
    perform private.notify('maconu: veri guncellenmedi',
      'Bugun veri cekilmedi. Son guncelleme: ' || coalesce(d->>'updated', '?') || '. Ogleden sonra yedek calisma tekrar deneyecek.', 4);
    return 'stale';
  end if;
  if not (d->>'ok')::boolean then
    perform private.notify('maconu: veri cekme hatasi', 'Calisma hata ile durdu: ' || coalesce(d->>'stop', '?'), 5);
    return 'fetch_error';
  end if;
  if coalesce((d->>'teams')::int, 0) < 40 then
    perform private.notify('maconu: eksik veri', 'Sadece ' || coalesce(d->>'teams', '0') || ' takim var (50 bekleniyor).', 4);
    return 'few_teams';
  end if;
  return res;
end $$;

-- Etkinlik maci bitti ama sonuc girilmedi mi? (her olay icin bir kez bildir)
create or replace function private.event_check()
returns int language plpgsql security definer set search_path = '' as $$
declare e record; n int := 0;
begin
  for e in select ev.id, ev.home, ev.away from public.events ev
           where ev.settled_at is null and ev.kickoff < now() - interval '3 hours'
             and not exists (select 1 from private.alarm_state a where a.k = 'ev:' || ev.id) loop
    perform private.notify('maconu: sonuc bekleniyor',
      e.home || ' - ' || e.away || ' maci bitti ama sonuc girilmedi. Kullanicilar puan bekliyor.', 4);
    insert into private.alarm_state(k, v) values ('ev:' || e.id, 'notified');
    n := n + 1;
  end loop;
  return n;
end $$;

revoke all on all functions in schema private from public, anon, authenticated;

-- Zamanlamalar (UTC). TR = UTC+3
select cron.unschedule(jobname) from cron.job where jobname like 'maconu-%';
select cron.schedule('maconu-veri-sabah', '30 3 * * *',  'select private.gh_dispatch()');   -- 06:30 TR
select cron.schedule('maconu-veri-ogle',  '50 10 * * *', 'select private.gh_dispatch()');   -- 13:50 TR (bugun basariliysa is kendini atlar)
select cron.schedule('maconu-durum-iste', '30 5 * * *',  'select private.status_fetch()');  -- 08:30 TR
select cron.schedule('maconu-durum-kontrol', '32 5 * * *', 'select private.status_check()');-- 08:32 TR
select cron.schedule('maconu-etkinlik', '7 * * * *', 'select private.event_check()');       -- her saat
select jobname, schedule from cron.job where jobname like 'maconu-%' order by 1;

-- ntfy konu adi Vault'a ayrica eklendi (gizli tutulur, buraya yazilmaz):
-- select vault.create_secret('<konu-adi>', 'ntfy_topic');
-- GitHub anahtari Yusuf tarafindan Vault arayuzunden eklenir: isim gh_token
