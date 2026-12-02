-- Diário (como você está no dia, dores fora do treino, motivo de falta) e a análise de depois do treino.
-- Rode uma vez no SQL Editor do Neon, depois da 005.
CREATE TABLE IF NOT EXISTS diario (
    data           DATE PRIMARY KEY,
    texto          TEXT NOT NULL DEFAULT '',
    dores          JSONB NOT NULL DEFAULT '{}'::jsonb,
    falta          JSONB,                        -- {"motivo": "cansaco", "nota": "..."} quando você não treinou
    atualizado_em  TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE analises_ia DROP CONSTRAINT IF EXISTS analises_ia_tipo_check;
ALTER TABLE analises_ia ADD CONSTRAINT analises_ia_tipo_check
    CHECK (tipo IN ('prontidao', 'pos', 'treino', 'semana', 'musculacao', 'cardio', 'sono'));
