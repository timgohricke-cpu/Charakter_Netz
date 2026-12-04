-- =====================================================================
-- Charakter-Netz – Version 2: Datenbank, Rechte (Row Level Security), Bilder
-- Ausführen: Supabase → SQL Editor → „New query“ → diesen Text einfügen → „Run“.
-- Das Skript kann gefahrlos mehrfach ausgeführt werden.
-- =====================================================================

create extension if not exists pgcrypto;

-- Die Domain der Pseudo-E-Mail. Muss mit EMAIL_DOMAIN in config.js übereinstimmen.
create or replace function public.cn_email_domain() returns text
language sql immutable set search_path = '' as $$ select 'users.charakter-netz.app'::text $$;

-- ---------------------------------------------------------------------
-- Tabellen
-- ---------------------------------------------------------------------
create table if not exists public.profiles (
  id         uuid primary key references auth.users (id) on delete cascade,
  username   text not null,
  created_at timestamptz not null default now()
);
create unique index if not exists profiles_username_lower_idx on public.profiles (lower(username));

create table if not exists public.boards (
  id          uuid primary key default gen_random_uuid(),
  owner_id    uuid not null default auth.uid() references public.profiles (id) on delete cascade,
  name        text not null check (char_length(name) between 1 and 100),
  map_path    text check (map_path is null or char_length(map_path) <= 200),
  map_w       integer check (map_w is null or map_w between 1 and 8192),
  map_h       integer check (map_h is null or map_h between 1 and 8192),
  share_token uuid not null default gen_random_uuid(),
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);
create index if not exists boards_owner_idx on public.boards (owner_id);
-- Titelbild des Boards (seit 2.10): Datei im eigenen Bild-Ordner des Boards, "<board-id>/cover-<uuid>.jpg"
alter table public.boards add column if not exists cover_path text;
alter table public.boards drop constraint if exists boards_cover_path_check;
alter table public.boards add constraint boards_cover_path_check check (
  cover_path is null or cover_path ~ ('^' || id::text || '/cover-[0-9a-f-]{36}\.jpg$'));
create unique index if not exists boards_share_token_idx on public.boards (share_token);
-- Bearbeitungsrechte (seit 2.11): Der Ersteller kann allen Mitgliedern auf einmal Bearbeiten erlauben
alter table public.boards add column if not exists members_can_edit boolean not null default false;

create table if not exists public.characters (
  id         uuid primary key default gen_random_uuid(),
  board_id   uuid not null references public.boards (id) on delete cascade,
  name       text not null check (char_length(name) between 1 and 100),
  short      text not null default '' check (char_length(short) <= 300),
  info       text not null default '' check (char_length(info) <= 20000),
  place      text not null default '' check (char_length(place) <= 2000),
  image_path text check (image_path is null or char_length(image_path) <= 200),
  x          double precision not null default 0 check (x between -1e6 and 1e6),
  y          double precision not null default 0 check (y between -1e6 and 1e6),
  map_x      double precision check (map_x is null or map_x between 0 and 1),
  map_y      double precision check (map_y is null or map_y between 0 and 1),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (board_id, id)
);
create index if not exists characters_board_idx on public.characters (board_id);

-- Fraktionen (je Board, mit Farbe) und Status „verstorben“
create table if not exists public.factions (
  id         uuid primary key default gen_random_uuid(),
  board_id   uuid not null references public.boards (id) on delete cascade,
  name       text not null check (char_length(name) between 1 and 60),
  color      text not null check (color ~ '^#[0-9a-fA-F]{6}$'),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (board_id, id)
);
create index if not exists factions_board_idx on public.factions (board_id);
alter table public.characters add column if not exists dead boolean not null default false;

-- Zuordnung Charakter <-> Fraktionen (keine, eine oder mehrere; beide müssen zum selben Board gehören)
create table if not exists public.character_factions (
  board_id     uuid not null,
  character_id uuid not null,
  faction_id   uuid not null,
  position     smallint not null default 0 check (position between 0 and 20),
  primary key (character_id, faction_id),
  foreign key (board_id, character_id) references public.characters (board_id, id) on delete cascade,
  foreign key (board_id, faction_id) references public.factions (board_id, id) on delete cascade
);
create index if not exists character_factions_board_idx on public.character_factions (board_id);
create index if not exists character_factions_faction_idx on public.character_factions (faction_id);

-- Übergang von der kurzzeitigen Spalte characters.faction_id (nur eine Fraktion) zur Zuordnungstabelle
do $$
begin
  if exists (select 1 from information_schema.columns
             where table_schema = 'public' and table_name = 'characters' and column_name = 'faction_id') then
    insert into public.character_factions (board_id, character_id, faction_id)
      select board_id, id, faction_id from public.characters where faction_id is not null
      on conflict do nothing;
    alter table public.characters drop constraint if exists characters_faction_fkey;
    alter table public.characters drop column faction_id;
  end if;
end $$;

create table if not exists public.links (
  id         uuid primary key default gen_random_uuid(),
  board_id   uuid not null references public.boards (id) on delete cascade,
  a          uuid not null,
  b          uuid not null,
  short      text not null check (char_length(short) between 1 and 120),
  long       text not null default '' check (char_length(long) <= 20000),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (a <> b),
  -- Beide Charaktere müssen zum selben Board gehören
  foreign key (board_id, a) references public.characters (board_id, id) on delete cascade,
  foreign key (board_id, b) references public.characters (board_id, id) on delete cascade
);
create index if not exists links_board_idx on public.links (board_id);

-- Notizzettel an Charakteren (seit 2.11): Vermutungen, Gruppenentscheidungen, Notizen – höchstens 4 je Charakter.
-- Verfasser und Zeitpunkt setzt der Server (Trigger), sie sind nicht fälschbar. Zettel werden nur angeheftet oder entfernt.
create table if not exists public.character_notes (
  id           uuid primary key default gen_random_uuid(),
  board_id     uuid not null references public.boards (id) on delete cascade,
  character_id uuid not null,
  kind         text not null default 'note' check (kind in ('note', 'guess', 'decision')),
  body         text not null check (char_length(body) between 1 and 280 and btrim(body) <> ''),
  author_id    uuid references public.profiles (id) on delete set null,
  author_name  text not null default '' check (char_length(author_name) <= 24),
  created_at   timestamptz not null default now(),
  foreign key (board_id, character_id) references public.characters (board_id, id) on delete cascade
);
create index if not exists character_notes_board_idx on public.character_notes (board_id);
create index if not exists character_notes_char_idx on public.character_notes (character_id);

-- Orte (seit 2.12): örtliche Zusammenfassung von Charakteren. Auf der Weltkarte erscheinen die Mitglieder eines Ortes
-- als ein Punkt an der Position des Ortes (überdeckt ihre eigene Kartenposition, die gespeichert bleibt).
-- Jeder Charakter gehört zu höchstens einem Ort (characters.location_id); Ort und Charakter im selben Board.
create table if not exists public.locations (
  id         uuid primary key default gen_random_uuid(),
  board_id   uuid not null references public.boards (id) on delete cascade,
  name       text not null check (char_length(name) between 1 and 60 and btrim(name) <> ''),
  map_x      double precision check (map_x is null or map_x between 0 and 1),
  map_y      double precision check (map_y is null or map_y between 0 and 1),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check ((map_x is null) = (map_y is null)),
  unique (board_id, id)
);
create index if not exists locations_board_idx on public.locations (board_id);
alter table public.characters add column if not exists location_id uuid;
do $$
begin
  if not exists (select 1 from pg_constraint where conname = 'characters_location_fkey') then
    -- Ort gelöscht -> Charaktere bleiben, nur ohne Ort
    alter table public.characters add constraint characters_location_fkey foreign key (board_id, location_id)
      references public.locations (board_id, id) on delete set null (location_id);
  end if;
end $$;
create index if not exists characters_location_idx on public.characters (location_id);

create table if not exists public.board_visits (
  user_id    uuid not null references public.profiles (id) on delete cascade,
  board_id   uuid not null references public.boards (id) on delete cascade,
  visited_at timestamptz not null default now(),
  primary key (user_id, board_id)
);
create index if not exists board_visits_board_idx on public.board_visits (board_id);
-- Bearbeitungsrecht je Mitglied (seit 2.11), setzt nur der Ersteller
alter table public.board_visits add column if not exists can_edit boolean not null default false;

-- ---------------------------------------------------------------------
-- Hilfsfunktionen für die Rechte
-- Sie liegen im Schema „private“, das die Supabase-API nicht anbietet: Die Rechte-Regeln können sie
-- benutzen, direkt aufrufen kann sie aber niemand.
-- ---------------------------------------------------------------------
create schema if not exists private;
revoke all on schema private from public, anon;
grant usage on schema private to authenticated;
create or replace function private.is_board_owner(bid uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.boards b where b.id = bid and b.owner_id = auth.uid());
$$;

-- Lesen darf: der Ersteller oder wer das Board über den Freigabe-Link besucht hat
create or replace function private.can_read_board(bid uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select auth.uid() is not null and (
    exists (select 1 from public.boards b where b.id = bid and b.owner_id = auth.uid())
    or exists (select 1 from public.board_visits v where v.board_id = bid and v.user_id = auth.uid())
  );
$$;

-- Bearbeiten darf (seit 2.11): der Ersteller oder ein Mitglied mit Bearbeitungsrecht
-- (einzeln vergeben oder „Alle Mitglieder dürfen bearbeiten“ am Board)
create or replace function private.can_edit_board(bid uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select auth.uid() is not null and (
    exists (select 1 from public.boards b where b.id = bid and b.owner_id = auth.uid())
    or exists (select 1 from public.board_visits v join public.boards b on b.id = v.board_id
               where v.board_id = bid and v.user_id = auth.uid() and (v.can_edit or b.members_can_edit))
  );
$$;

-- Benutzernamen: 2–24 Zeichen, Buchstaben/Ziffern . _ - sowie Japanisch (Hiragana, Katakana, Kanji).
-- Gespeichert wird die NFKC-Form (z. B. Halbbreiten-Katakana -> normale Katakana, Vollbreiten-Buchstaben -> ASCII).
create or replace function private.cn_username_ok(u text) returns boolean
language sql immutable set search_path = '' as $$
  select u is not null and u ~ '^[A-Za-z0-9_.\-々-〇ぁ-ゖゝ-ゟァ-ヺー-ヿ㐀-䶿一-鿿]{2,24}$';
$$;
-- Anmelde-Adresse (Pseudo-E-Mail) zu einem Benutzernamen. Muss genau zu emailFor() in app.js passen:
-- reine ASCII-Namen: <name klein>@domain (wie bisher), sonst u+<40 Hex-Zeichen SHA-256>@domain
create or replace function private.cn_email_for(u text) returns text
language sql immutable set search_path = '' as $$
  select case when u ~ '^[A-Za-z0-9_.-]+$' then lower(u)
              else 'u+' || left(encode(pg_catalog.sha256(convert_to(lower(u), 'UTF8')), 'hex'), 40) end
         || '@' || public.cn_email_domain();
$$;
revoke all on function private.cn_username_ok(text), private.cn_email_for(text) from public, anon, authenticated;
-- Prüfregel für Benutzernamen (ersetzt die frühere reine ASCII-Regel)
alter table public.profiles drop constraint if exists profiles_username_check;
alter table public.profiles add constraint profiles_username_check check (private.cn_username_ok(username));

-- Board-ID aus einem Speicherpfad "<board-id>/<datei>" lesen (ungültig -> null)
create or replace function private.board_id_from_path(p text) returns uuid
language plpgsql immutable set search_path = '' as $$
begin
  return split_part(p, '/', 1)::uuid;
exception when others then
  return null;
end;
$$;

-- ---------------------------------------------------------------------
-- Profil automatisch beim Registrieren anlegen (Benutzername prüfen)
-- ---------------------------------------------------------------------
create or replace function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = '' as $$
declare
  uname text := normalize(btrim(new.raw_user_meta_data ->> 'username'), NFKC);
begin
  if not private.cn_username_ok(uname) then
    raise exception 'invalid_username';
  end if;
  -- Die Anmelde-Adresse muss exakt zum Benutzernamen passen
  if lower(new.email) <> private.cn_email_for(uname) then
    raise exception 'email_username_mismatch';
  end if;
  insert into public.profiles (id, username) values (new.id, uname);
  return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users
  for each row execute function public.handle_new_user();

-- ---------------------------------------------------------------------
-- Zeitstempel und Mengen-Grenzen
-- ---------------------------------------------------------------------
create or replace function public.touch_updated_at() returns trigger
language plpgsql set search_path = '' as $$
begin new.updated_at := now(); return new; end;
$$;

create or replace function public.touch_board() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  update public.boards set updated_at = now()
   where id = coalesce(case when tg_op = 'DELETE' then old.board_id else new.board_id end);
  return null;
end;
$$;

create or replace function public.enforce_limits() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if tg_table_name = 'boards' then
    if (select count(*) from public.boards where owner_id = new.owner_id) >= 200 then
      raise exception 'limit_boards';
    end if;
  elsif tg_table_name = 'characters' then
    if (select count(*) from public.characters where board_id = new.board_id) >= 2000 then
      raise exception 'limit_characters';
    end if;
  elsif tg_table_name = 'links' then
    if (select count(*) from public.links where board_id = new.board_id) >= 10000 then
      raise exception 'limit_links';
    end if;
  elsif tg_table_name = 'factions' then
    if (select count(*) from public.factions where board_id = new.board_id) >= 50 then
      raise exception 'limit_factions';
    end if;
  elsif tg_table_name = 'character_factions' then
    if (select count(*) from public.character_factions where character_id = new.character_id) >= 10 then
      raise exception 'limit_char_factions';
    end if;
  elsif tg_table_name = 'character_notes' then
    if (select count(*) from public.character_notes where character_id = new.character_id) >= 4 then
      raise exception 'limit_notes';
    end if;
  elsif tg_table_name = 'locations' then
    if (select count(*) from public.locations where board_id = new.board_id) >= 500 then
      raise exception 'limit_locations';
    end if;
  end if;
  return new;
end;
$$;

-- Besitzer und Freigabe-Token dürfen nicht über normale Updates verändert werden,
-- Kinder-Datensätze nicht in ein anderes Board verschoben werden.
create or replace function public.protect_columns() returns trigger
language plpgsql set search_path = '' as $$
begin
  if tg_table_name = 'boards' then
    if new.created_at <> old.created_at then
      raise exception 'immutable_column';
    end if;
    -- Ersteller wechselt nur über transfer_board_owner() (setzt cn.transfer für diese Transaktion)
    if new.owner_id <> old.owner_id and current_setting('cn.transfer', true) is distinct from 'on' then
      raise exception 'immutable_column';
    end if;
    if new.share_token <> old.share_token and current_setting('cn.rotate', true) is distinct from 'on' then
      raise exception 'immutable_column';
    end if;
    -- Mitglieder mit Bearbeitungsrecht dürfen Inhalte (z. B. die Weltkarte) ändern,
    -- aber nicht Name, Titelbild und Bearbeitungsrechte des Boards
    if auth.uid() is not null and old.owner_id <> auth.uid() and (
         new.name is distinct from old.name or new.cover_path is distinct from old.cover_path
         or new.members_can_edit is distinct from old.members_can_edit) then
      raise exception 'not_owner';
    end if;
  elsif new.board_id <> old.board_id then
    raise exception 'immutable_column';
  end if;
  return new;
end;
$$;

do $$
declare t text;
begin
  foreach t in array array['boards', 'characters', 'links', 'factions', 'locations'] loop
    execute format('drop trigger if exists %1$s_touch on public.%1$s', t);
    execute format('create trigger %1$s_touch before update on public.%1$s for each row execute function public.touch_updated_at()', t);
    execute format('drop trigger if exists %1$s_limits on public.%1$s', t);
    execute format('create trigger %1$s_limits before insert on public.%1$s for each row execute function public.enforce_limits()', t);
    execute format('drop trigger if exists %1$s_protect on public.%1$s', t);
    execute format('create trigger %1$s_protect before update on public.%1$s for each row execute function public.protect_columns()', t);
  end loop;
  foreach t in array array['character_factions', 'character_notes'] loop
    execute format('drop trigger if exists %1$s_limits on public.%1$s', t);
    execute format('create trigger %1$s_limits before insert on public.%1$s for each row execute function public.enforce_limits()', t);
  end loop;
  foreach t in array array['characters', 'links', 'factions', 'character_factions', 'character_notes', 'locations'] loop
    execute format('drop trigger if exists %1$s_touch_board on public.%1$s', t);
    execute format('create trigger %1$s_touch_board after insert or update or delete on public.%1$s for each row execute function public.touch_board()', t);
  end loop;
end $$;

-- Notizzettel: Verfasser und Zeitpunkt setzt immer der Server
create or replace function public.set_note_author() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  new.author_id := auth.uid();
  new.author_name := coalesce((select p.username from public.profiles p where p.id = auth.uid()), '');
  new.created_at := now();
  return new;
end;
$$;
drop trigger if exists character_notes_author on public.character_notes;
create trigger character_notes_author before insert on public.character_notes
  for each row execute function public.set_note_author();

-- Besuche: Bearbeitungsrecht ändert nur der Ersteller; den Besuchszeitpunkt nur das Mitglied selbst
create or replace function public.protect_visits() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if new.user_id <> old.user_id or new.board_id <> old.board_id then
    raise exception 'immutable_column';
  end if;
  if auth.uid() is not null then
    if new.can_edit is distinct from old.can_edit and not private.is_board_owner(old.board_id) then
      raise exception 'not_owner';
    end if;
    if new.visited_at is distinct from old.visited_at and old.user_id <> auth.uid() then
      raise exception 'not_owner';
    end if;
  end if;
  return new;
end;
$$;
drop trigger if exists board_visits_protect on public.board_visits;
create trigger board_visits_protect before update on public.board_visits
  for each row execute function public.protect_visits();

-- ---------------------------------------------------------------------
-- Row Level Security
-- ---------------------------------------------------------------------
alter table public.profiles     enable row level security;
alter table public.boards       enable row level security;
alter table public.characters   enable row level security;
alter table public.links        enable row level security;
alter table public.board_visits enable row level security;
alter table public.factions     enable row level security;
alter table public.character_factions enable row level security;
alter table public.character_notes enable row level security;
alter table public.locations    enable row level security;

-- Nicht angemeldete Besucher bekommen überhaupt keinen Zugriff auf die Tabellen
revoke all on public.profiles, public.boards, public.characters, public.links, public.board_visits, public.factions, public.character_factions, public.character_notes, public.locations from anon;
revoke all on public.profiles, public.boards, public.characters, public.links, public.board_visits, public.factions, public.character_factions, public.character_notes, public.locations from authenticated;
grant select on public.profiles to authenticated;
grant select, insert, delete on public.characters, public.links, public.factions, public.character_factions, public.locations to authenticated;
-- Ändern nur bei Inhaltsspalten (ID, Board und Zeitstempel bleiben unverändert)
grant update (name, short, info, place, image_path, x, y, map_x, map_y, dead, location_id) on public.characters to authenticated;
grant update (short, long) on public.links to authenticated;
grant update (name, color) on public.factions to authenticated;
grant update (position) on public.character_factions to authenticated;
grant update (name, map_x, map_y) on public.locations to authenticated;
-- Notizzettel: anheften und entfernen (nicht ändern); Verfasser/Zeitpunkt setzt der Server
grant select, delete on public.character_notes to authenticated;
grant insert (id, board_id, character_id, kind, body) on public.character_notes to authenticated;
grant select, delete on public.board_visits to authenticated;
grant update (visited_at, can_edit) on public.board_visits to authenticated;
-- Boards nur spaltenweise: Das Freigabe-Token sieht nur der Ersteller (über get_share_token),
-- Besitzer, ID und Zeitstempel kann niemand selbst setzen.
grant select (id, owner_id, name, map_path, map_w, map_h, cover_path, members_can_edit, created_at, updated_at) on public.boards to authenticated;
grant insert (name, map_path, map_w, map_h) on public.boards to authenticated;
grant update (name, map_path, map_w, map_h, cover_path, members_can_edit) on public.boards to authenticated;
grant delete on public.boards to authenticated;

-- Profile: Man sieht nur sich selbst, die Ersteller der Boards, die man ansehen darf,
-- und die Besucher der eigenen Boards – keine Liste aller Nutzer.
create or replace function private.can_see_profile(pid uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select auth.uid() is not null and (
    pid = auth.uid()
    or exists (select 1 from public.board_visits v join public.boards b on b.id = v.board_id
               where v.user_id = auth.uid() and b.owner_id = pid)
    or exists (select 1 from public.board_visits v join public.boards b on b.id = v.board_id
               where v.user_id = pid and b.owner_id = auth.uid())
  );
$$;
revoke all on function private.can_see_profile(uuid) from public, anon;
grant execute on function private.can_see_profile(uuid) to authenticated;
drop policy if exists profiles_select on public.profiles;
create policy profiles_select on public.profiles for select to authenticated using (private.can_see_profile(id));

-- Boards
drop policy if exists boards_select on public.boards;
create policy boards_select on public.boards for select to authenticated
  using (owner_id = auth.uid() or private.can_read_board(id));
drop policy if exists boards_insert on public.boards;
create policy boards_insert on public.boards for insert to authenticated
  with check (owner_id = auth.uid());
drop policy if exists boards_update on public.boards;
-- Ändern: Ersteller und Mitglieder mit Bearbeitungsrecht (Name, Titelbild und Rechte schützt protect_columns)
create policy boards_update on public.boards for update to authenticated
  using (private.can_edit_board(id)) with check (private.can_edit_board(id));
drop policy if exists boards_delete on public.boards;
create policy boards_delete on public.boards for delete to authenticated
  using (owner_id = auth.uid());

-- Charaktere, Verbindungen, Fraktionen, Notizzettel und Orte: lesen mit Leserecht,
-- ändern als Ersteller oder Mitglied mit Bearbeitungsrecht (seit 2.11)
do $$
declare t text;
begin
  foreach t in array array['characters', 'links', 'factions', 'character_factions', 'character_notes', 'locations'] loop
    execute format('drop policy if exists %1$s_select on public.%1$s', t);
    execute format('create policy %1$s_select on public.%1$s for select to authenticated using (private.can_read_board(board_id))', t);
    execute format('drop policy if exists %1$s_insert on public.%1$s', t);
    execute format('create policy %1$s_insert on public.%1$s for insert to authenticated with check (private.can_edit_board(board_id))', t);
    execute format('drop policy if exists %1$s_update on public.%1$s', t);
    execute format('create policy %1$s_update on public.%1$s for update to authenticated using (private.can_edit_board(board_id)) with check (private.can_edit_board(board_id))', t);
    execute format('drop policy if exists %1$s_delete on public.%1$s', t);
    execute format('create policy %1$s_delete on public.%1$s for delete to authenticated using (private.can_edit_board(board_id))', t);
  end loop;
end $$;

-- Besuche: eigene sehen/aktualisieren/entfernen; der Ersteller darf Besucher seines Boards entfernen.
-- Neue Besuche entstehen nur über die Funktion open_shared_board (mit gültigem Link).
drop policy if exists visits_select on public.board_visits;
create policy visits_select on public.board_visits for select to authenticated
  using (user_id = auth.uid() or private.is_board_owner(board_id));
drop policy if exists visits_update on public.board_visits;
-- Aktualisieren: das Mitglied selbst (Besuchszeit) oder der Ersteller (Bearbeitungsrecht) – Feinheiten prüft protect_visits
create policy visits_update on public.board_visits for update to authenticated
  using (user_id = auth.uid() or private.is_board_owner(board_id))
  with check (user_id = auth.uid() or private.is_board_owner(board_id));
drop policy if exists visits_delete on public.board_visits;
create policy visits_delete on public.board_visits for delete to authenticated
  using (user_id = auth.uid() or private.is_board_owner(board_id));

-- ---------------------------------------------------------------------
-- Funktionen für Freigabe-Links und Konto
-- ---------------------------------------------------------------------
-- Freigabe-Link öffnen: gibt die Board-ID zurück und merkt sich den Besuch
create or replace function public.open_shared_board(p_board uuid, p_token uuid) returns uuid
language plpgsql security definer set search_path = '' as $$
declare bid uuid; v_owner uuid;
begin
  if auth.uid() is null then raise exception 'not_authenticated'; end if;
  select id, owner_id into bid, v_owner from public.boards where id = p_board and share_token = p_token;
  if bid is null then return null; end if;
  if v_owner <> auth.uid() then
    insert into public.board_visits (user_id, board_id) values (auth.uid(), bid)
      on conflict (user_id, board_id) do update set visited_at = now();
  end if;
  return bid;
end;
$$;

-- Freigabe-Token lesen (nur Ersteller)
create or replace function public.get_share_token(p_board uuid) returns uuid
language sql stable security definer set search_path = '' as $$
  select share_token from public.boards where id = p_board and owner_id = auth.uid();
$$;

-- Neuen Link erzeugen (alter Link wird ungültig); optional alle bisherigen Besucher entfernen
create or replace function public.reset_share_link(p_board uuid, p_remove_visitors boolean default false) returns uuid
language plpgsql security definer set search_path = '' as $$
declare tok uuid := gen_random_uuid();
begin
  if not private.is_board_owner(p_board) then raise exception 'not_owner'; end if;
  perform set_config('cn.rotate', 'on', true);
  update public.boards set share_token = tok where id = p_board;
  perform set_config('cn.rotate', 'off', true);
  if p_remove_visitors then delete from public.board_visits where board_id = p_board; end if;
  return tok;
end;
$$;

-- Ersteller übertragen (nur der bisherige Ersteller). Der neue Ersteller muss das Board schon über den
-- Freigabe-Link geöffnet haben (Eintrag in board_visits = er hat Zugriff). Danach ist der bisherige Ersteller
-- Besucher (Nur-Lesen, „Mit mir geteilt“); Bilder, Freigabe-Link und alle übrigen Besucher bleiben.
create or replace function public.transfer_board_owner(p_board uuid, p_new_owner uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare v_owner uuid;
begin
  if auth.uid() is null then raise exception 'not_authenticated'; end if;
  select owner_id into v_owner from public.boards where id = p_board for update;
  if v_owner is null or v_owner <> auth.uid() then raise exception 'not_owner'; end if;
  if p_new_owner is null or p_new_owner = v_owner then raise exception 'invalid_new_owner'; end if;
  if not exists (select 1 from public.board_visits v where v.board_id = p_board and v.user_id = p_new_owner) then
    raise exception 'new_owner_no_access';
  end if;
  if (select count(*) from public.boards where owner_id = p_new_owner) >= 200 then
    raise exception 'limit_boards_new_owner';
  end if;
  perform set_config('cn.transfer', 'on', true);
  update public.boards set owner_id = p_new_owner where id = p_board;
  perform set_config('cn.transfer', 'off', true);
  delete from public.board_visits where board_id = p_board and user_id = p_new_owner;
  insert into public.board_visits (user_id, board_id) values (v_owner, p_board)
    on conflict (user_id, board_id) do update set visited_at = now();
end;
$$;

-- Eigenes Konto löschen (Boards, Charaktere, Verbindungen, Besuche werden mitgelöscht;
-- die Bilder löscht die App vorher über die Storage-API)
create or replace function public.delete_my_account() returns void
language plpgsql security definer set search_path = '' as $$
begin
  if auth.uid() is null then raise exception 'not_authenticated'; end if;
  delete from auth.users where id = auth.uid();
end;
$$;

-- Die Anmelde-Adresse (Pseudo-E-Mail) darf nachträglich nicht geändert werden, sonst könnte man
-- fremde Benutzernamen blockieren oder sich selbst aussperren.
create or replace function public.protect_auth_email() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if new.email is distinct from old.email and not exists (
    select 1 from public.profiles p
     where p.id = new.id and lower(new.email) = private.cn_email_for(p.username)) then
    raise exception 'email_change_not_allowed';
  end if;
  return new;
end;
$$;
drop trigger if exists cn_protect_email on auth.users;
create trigger cn_protect_email before update of email on auth.users
  for each row execute function public.protect_auth_email();

-- Höchstzahl an Bildern je Board (schützt den Speicherplatz vor Missbrauch)
create or replace function private.board_image_quota_ok(bid uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select bid is not null and (select count(*) from storage.objects o
    where o.bucket_id = 'board-images' and o.name like bid::text || '/%') < 3000;
$$;

revoke all on function private.is_board_owner(uuid), private.can_read_board(uuid), private.can_edit_board(uuid), private.board_id_from_path(text),
  public.open_shared_board(uuid, uuid), public.get_share_token(uuid), public.reset_share_link(uuid, boolean),
  public.transfer_board_owner(uuid, uuid), public.delete_my_account(), public.handle_new_user(), public.touch_board(), public.enforce_limits(),
  public.protect_columns(), public.touch_updated_at(), public.cn_email_domain(), public.protect_auth_email(),
  public.set_note_author(), public.protect_visits(), private.board_image_quota_ok(uuid) from public, anon;
-- Interne Funktionen (Trigger, Hilfen) braucht niemand direkt aufzurufen
revoke all on function public.handle_new_user(), public.touch_board(), public.enforce_limits(),
  public.protect_columns(), public.touch_updated_at(), public.cn_email_domain(), public.protect_auth_email(),
  public.set_note_author(), public.protect_visits()
  from authenticated;
grant execute on function private.is_board_owner(uuid), private.can_read_board(uuid), private.can_edit_board(uuid), private.board_id_from_path(text),
  public.open_shared_board(uuid, uuid), public.get_share_token(uuid), public.reset_share_link(uuid, boolean),
  public.transfer_board_owner(uuid, uuid), public.delete_my_account(), private.board_image_quota_ok(uuid) to authenticated;

-- ---------------------------------------------------------------------
-- Bilder: privater Storage-Bucket, Pfad "<board-id>/<datei>.jpg"
-- ---------------------------------------------------------------------
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('board-images', 'board-images', false, 10485760, array['image/jpeg', 'image/png', 'image/webp'])
on conflict (id) do update set public = false, file_size_limit = excluded.file_size_limit,
  allowed_mime_types = excluded.allowed_mime_types;

drop policy if exists cn_images_select on storage.objects;
create policy cn_images_select on storage.objects for select to authenticated
  using (bucket_id = 'board-images' and private.can_read_board(private.board_id_from_path(name)));
-- Hochladen/Ändern/Löschen: Ersteller alles; Mitglieder mit Bearbeitungsrecht alles außer dem Titelbild (cover-…)
create or replace function private.can_write_image(p text) returns boolean
language sql stable security definer set search_path = '' as $$
  select private.is_board_owner(private.board_id_from_path(p))
      or (private.can_edit_board(private.board_id_from_path(p)) and split_part(p, '/', 2) not like 'cover-%');
$$;
revoke all on function private.can_write_image(text) from public, anon;
grant execute on function private.can_write_image(text) to authenticated;
drop policy if exists cn_images_insert on storage.objects;
create policy cn_images_insert on storage.objects for insert to authenticated
  with check (bucket_id = 'board-images' and private.can_write_image(name)
              and private.board_image_quota_ok(private.board_id_from_path(name)));
drop policy if exists cn_images_update on storage.objects;
create policy cn_images_update on storage.objects for update to authenticated
  using (bucket_id = 'board-images' and private.can_write_image(name))
  with check (bucket_id = 'board-images' and private.can_write_image(name));
drop policy if exists cn_images_delete on storage.objects;
create policy cn_images_delete on storage.objects for delete to authenticated
  using (bucket_id = 'board-images' and private.can_write_image(name));

-- ---------------------------------------------------------------------
-- Aufräumen: frühere Fassungen der Hilfsfunktionen im öffentlichen Schema entfernen
-- (die Regeln oben verwenden bereits die Fassungen aus „private“)
-- ---------------------------------------------------------------------
drop function if exists public.is_board_owner(uuid);
drop function if exists public.can_read_board(uuid);
drop function if exists public.can_see_profile(uuid);
drop function if exists public.board_image_quota_ok(uuid);
drop function if exists public.board_id_from_path(text);
