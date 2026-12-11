-- 007: детект попыток изменить системный промпт (prompt injection).

alter table mts_training.message_decisions
    add column if not exists prompt_injection numeric(4,3);
