-- 005: вход по логину без пароля для сотрудников; пароль остаётся только у admin.

alter table mts_training.employees alter column password_hash drop not null;
