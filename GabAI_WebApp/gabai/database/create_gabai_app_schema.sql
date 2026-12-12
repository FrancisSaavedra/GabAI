-- GabAI application schema isolation. Run in the EXISTING GabAI database
-- while connected as the database owner/admin. This does not alter schema gabai.
CREATE SCHEMA IF NOT EXISTS gabai_app AUTHORIZATION CURRENT_USER;
GRANT USAGE, CREATE ON SCHEMA gabai_app TO CURRENT_USER;

-- Confirm separation before starting the application.
SELECT current_database() AS database_name,
       current_user AS setup_user,
       schema_name
FROM information_schema.schemata
WHERE schema_name IN ('gabai', 'gabai_app')
ORDER BY schema_name;
