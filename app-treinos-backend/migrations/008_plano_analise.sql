-- Guarda com que plano do dia cada análise foi feita (a semana pode ter sido reorganizada depois de uma falta).
-- Rode uma vez no SQL Editor do Neon, depois da 007.
ALTER TABLE analises_ia ADD COLUMN IF NOT EXISTS meta JSONB;
