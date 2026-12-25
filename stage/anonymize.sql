-- Anonimizza e neutralizza una copia del DB LIVE. La esegue `stage.sh reset-db`
-- in una sola transazione: se il controllo finale fallisce, la copia si scarta.
-- Variabili psql richieste: admin_user, admin_hash.

-- Indirizzi che alla fine non devono comparire in nessuna colonna
CREATE TEMP TABLE email_reali AS
  SELECT lower(email) AS email FROM auth_user WHERE email LIKE '%@%'
  UNION SELECT lower(email) FROM booking_appointment WHERE email LIKE '%@%'
  UNION SELECT lower(email) FROM domiciliazioni_domiciliazionisubmission WHERE email LIKE '%@%'
  UNION SELECT lower(email_host_user) FROM sld_project_sitesettings WHERE email_host_user LIKE '%@%';

-- Dati di clienti: si eliminano. wagtailcore_modellogentry riporta i nomi dei
-- clienti nelle etichette e le vecchie impostazioni nei dati. Senza CASCADE:
-- se una nuova tabella dipende da queste, meglio un errore.
TRUNCATE
  django_session,
  django_admin_log,
  wagtailforms_formsubmission,
  wagtailcore_modellogentry,
  booking_appointmentattachment,
  booking_appointment,
  booking_googlecalendarevent,
  domiciliazioni_domiciliazionidocument,
  domiciliazioni_domiciliazionisubmission;

-- Utenti: restano come autori delle pagine, ma senza dati reali né accesso
UPDATE auth_user SET
  username = 'utente' || id,
  first_name = 'Utente',
  last_name = id::text,
  email = 'utente' || id || '@stage.invalid',
  password = '!stage';
UPDATE wagtailusers_userprofile SET avatar = '';

INSERT INTO auth_user
  (username, password, email, first_name, last_name, is_superuser, is_staff, is_active, date_joined)
VALUES
  (:'admin_user', :'admin_hash', 'admin@stage.invalid', 'Admin', 'Stage', true, true, true, now());

-- Impostazioni nel DB che possono inviare email o dati di navigazione
UPDATE sld_project_sitesettings SET
  email = 'studio@stage.invalid',
  email_pec = 'pec@stage.invalid',
  email_host = '',
  email_host_user = '',
  email_host_password = '',
  email_from_address = 'studio@stage.invalid',
  ga4_measurement_id = '',
  matomo_url = '',
  matomo_site_id = '';

-- Chi riceve gli avvisi. Nei backup più vecchi queste colonne mancano; quelle vuote restano vuote
DO $$ DECLARE col text; BEGIN
  FOR col IN SELECT column_name FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'sld_project_sitesettings'
               AND column_name IN ('alert_email', 'bookings_email', 'domiciliazioni_email') LOOP
    EXECUTE format('UPDATE sld_project_sitesettings SET %I = %L WHERE %I <> %L',
                   col, col || '@stage.invalid', col, '');
  END LOOP;
END $$;
UPDATE contact_contactpage
  SET to_address = 'studio@stage.invalid', from_address = 'studio@stage.invalid';
UPDATE domiciliazioni_domiciliazionipage
  SET to_address = 'studio@stage.invalid', from_address = 'studio@stage.invalid';
-- Anche nelle revisioni, altrimenti ripubblicare una pagina le ripristina
UPDATE wagtailcore_revision
  SET content = content || '{"to_address": "studio@stage.invalid", "from_address": "studio@stage.invalid"}'
  WHERE content ? 'to_address';

UPDATE wagtailcore_site SET hostname = 'localhost', port = 8010 WHERE is_default_site;

DO $$
DECLARE
  c record;
  righe bigint;
BEGIN
  FOR c IN
    SELECT table_name, column_name FROM information_schema.columns
    WHERE table_schema = 'public'
      AND data_type IN ('character varying', 'text', 'jsonb', 'tsvector')
  LOOP
    EXECUTE format(
      'SELECT count(*) FROM %I t WHERE EXISTS (SELECT FROM email_reali e WHERE position(e.email IN lower(t.%I::text)) > 0)',
      c.table_name, c.column_name) INTO righe;
    IF righe > 0 THEN
      RAISE EXCEPTION 'email reali ancora presenti in %.% (% righe)', c.table_name, c.column_name, righe;
    END IF;
  END LOOP;
END $$;
