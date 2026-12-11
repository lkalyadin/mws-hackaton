-- 010: бонус к вероятности ИИ за типографское тире (в долях 0..1).

insert into mts_training.app_settings (key, value) values
    ('ai_dash_bonus', '0.20')
on conflict (key) do nothing;
