-- 011: единый бонус за подозрительные символы (тире, многоточие, стрелки,
-- маркеры, неразрывный пробел). Значение переносим из ai_dash_bonus, если было.

insert into mts_training.app_settings (key, value)
select 'ai_suspicious_bonus', value
from mts_training.app_settings
where key = 'ai_dash_bonus'
on conflict (key) do nothing;

insert into mts_training.app_settings (key, value) values ('ai_suspicious_bonus', '0.20')
on conflict (key) do nothing;
