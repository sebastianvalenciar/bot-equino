-- Auditoría de índices / planes de consulta (PostgreSQL).
-- Ejecutar con: psql "$DATABASE_URL" -f scripts/pg_index_audit.sql
--
-- Objetivo: comprobar Index Scan vs Seq Scan en rutas críticas del bot con
-- volúmenes altos (~72k filas en usuario).

EXPLAIN (ANALYZE, BUFFERS)
SELECT * FROM usuario WHERE telefono = '573001234567890';

EXPLAIN (ANALYZE, BUFFERS)
SELECT COUNT(*) FROM prediccion_usuario WHERE categoria_id = 1;

EXPLAIN (ANALYZE, BUFFERS)
SELECT * FROM prediccion_usuario WHERE usuario_id = 1 AND categoria_id = 1;

-- La columna ``telefono`` tiene UNIQUE → índice único implícito.
-- ``uq_pred_usuario_categoria`` cubre (usuario_id, categoria_id).
-- ``ix_prediccion_usuario_categoria_id`` en ``categoria_id`` (models + migración 002).
