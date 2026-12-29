-- psql, local demonstration only. Credentials are read on the server.
\getenv secret_dir VT_SECRETS
BEGIN;
SELECT set_config('volttrace.secrets', :'secret_dir', true);
DO $$
DECLARE
    folder text := current_setting('volttrace.secrets');
BEGIN
    EXECUTE format('CREATE ROLE vt_writer LOGIN PASSWORD %L',
                   trim(pg_read_file(folder || '/writer.password')));
    EXECUTE format('CREATE ROLE vt_reader LOGIN PASSWORD %L',
                   trim(pg_read_file(folder || '/reader.password')));
END $$;
GRANT USAGE ON SCHEMA public TO vt_writer, vt_reader;
GRANT SELECT, INSERT ON telemetry TO vt_writer;
GRANT SELECT ON telemetry TO vt_reader;
COMMIT;
