-- Removes the STM32 room readings table and every stored reading.
BEGIN;
SET LOCAL lock_timeout = '5s';
DROP TABLE app.environment;
COMMIT;
