-- Guarda o token de acesso do Garmin (vale ~24 h) para a Lambda reaproveitar entre execuções,
-- em vez de pedir um novo a cada hora. Rode uma vez no SQL Editor do Neon, depois da 006.
ALTER TABLE garmin_estado ADD COLUMN IF NOT EXISTS token TEXT;
ALTER TABLE garmin_estado ADD COLUMN IF NOT EXISTS token_expira TIMESTAMPTZ;
