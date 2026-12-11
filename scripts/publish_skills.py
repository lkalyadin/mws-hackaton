#!/usr/bin/env python3
"""Опубликовать все скиллы из skills/*/skill.yaml.

Что делает:
  * валидирует структуру (единая для всех скиллов) и падает с понятной ошибкой;
  * создаёт/обновляет продукт (skills/<slug> -> products: имя и схема каталога);
  * создаёт/обновляет навык (title, default_product_id);
  * публикует новую версию навыка, если изменился content_hash
    (начатые попытки остаются на старой версии).

Запуск: .venv/bin/python scripts/publish_skills.py
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import sys

import psycopg
import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402

REQUIRED_OUTCOME_FIELDS = {"id", "task"}
REQUIRED_QUESTION_FIELDS = {"key", "outcome", "prompt", "reference", "criteria"}
REQUIRED_CRITERION_FIELDS = {"key", "label", "required"}


class SkillError(Exception):
    pass


def validate(definition: dict, source: str) -> None:
    try:
        assert definition["slug"], "пустой slug"
        assert definition["title"], "пустой title"
        product = definition["product"]
        assert product.get("slug") and product.get("name") and product.get("schema"), "product: нужны slug, name, schema"

        outcome = definition["outcome"]
        assert isinstance(outcome, list) and outcome, "outcome: нужен непустой список"
        outcome_ids = set()
        for item in outcome:
            assert REQUIRED_OUTCOME_FIELDS <= set(item), f"outcome {item}: нужны id и task"
            assert item["id"] not in outcome_ids, f"повтор outcome id {item['id']}"
            outcome_ids.add(item["id"])

        exam = definition["exam"]
        questions = exam["questions"]
        assert isinstance(questions, list) and questions, "exam.questions: нужен непустой список"
        keys = set()
        for question in questions:
            missing = REQUIRED_QUESTION_FIELDS - set(question)
            assert not missing, f"вопрос {question.get('key')}: нет полей {missing}"
            assert question["key"] not in keys, f"повтор ключа вопроса {question['key']}"
            keys.add(question["key"])
            assert question["outcome"] in outcome_ids, \
                f"вопрос {question['key']}: outcome {question['outcome']} не объявлен"
            has_generator = "generator" in question
            has_variants = "variants" in question
            assert has_generator or has_variants, \
                f"вопрос {question['key']}: нужны variants или generator"
            assert not (has_generator and has_variants), \
                f"вопрос {question['key']}: либо variants, либо generator"
            if has_generator:
                from app.generators import GENERATORS

                generator = GENERATORS.get(question["generator"])
                assert generator is not None, \
                    f"вопрос {question['key']}: неизвестный генератор {question['generator']!r}"
                sample = generator(1, question["key"])
                try:
                    question["prompt"].format(**sample)
                    question["reference"].format(**sample)
                except (KeyError, IndexError, ValueError) as exc:
                    raise SkillError(
                        f"{source}, вопрос {question['key']}: генератор не заполняет плейсхолдеры ({exc})"
                    )
                variants = [sample]
            else:
                variants = question["variants"]
                assert isinstance(variants, list) and variants, \
                    f"вопрос {question['key']}: нужен хотя бы один вариант"
            for variant in variants:
                assert isinstance(variant, dict), f"вопрос {question['key']}: вариант должен быть словарём"
                try:
                    question["prompt"].format(**variant)
                    question["reference"].format(**variant)
                except (KeyError, IndexError, ValueError) as exc:
                    raise SkillError(
                        f"{source}, вопрос {question['key']}: плейсхолдеры не сходятся с вариантом {variant} ({exc})"
                    )
                image = variant.get("image")
                if image:
                    image_path = pathlib.Path(source).parent / "assets" / image
                    assert image_path.is_file(), \
                        f"вопрос {question['key']}: нет файла картинки {image_path}"
                chart = variant.get("chart")
                if chart:
                    assert isinstance(chart, dict) and chart.get("type") in {"bar", "line", "pie"}, \
                        f"вопрос {question['key']}: chart должен быть словарём с type bar/line/pie"
                    assert isinstance(chart.get("labels"), list) and chart["labels"], \
                        f"вопрос {question['key']}: chart.labels должен быть непустым списком"
                    if chart["type"] == "line":
                        series = chart.get("series")
                        assert isinstance(series, list) and series, \
                            f"вопрос {question['key']}: chart.series нужен для line"
                        for item in series:
                            assert len(item.get("values", [])) == len(chart["labels"]), \
                                f"вопрос {question['key']}: длина series не совпадает с labels"
                    else:
                        values = chart.get("values")
                        assert isinstance(values, list) and len(values) == len(chart["labels"]), \
                            f"вопрос {question['key']}: chart.values не совпадает с labels"
            criteria = question["criteria"]
            assert isinstance(criteria, list) and criteria, \
                f"вопрос {question['key']}: нужны критерии"
            required_any = False
            for criterion in criteria:
                assert REQUIRED_CRITERION_FIELDS <= set(criterion), \
                    f"вопрос {question['key']}: у критерия нужны key, label, required"
                assert criterion.get("outcome", question["outcome"]) in outcome_ids, \
                    f"вопрос {question['key']}: у критерия неизвестный outcome"
                required_any = required_any or criterion["required"]
            assert required_any, f"вопрос {question['key']}: нет ни одного обязательного критерия"
    except SkillError:
        raise
    except (KeyError, AssertionError, TypeError) as exc:
        raise SkillError(f"{source}: структура некорректна — {exc}")


def ensure_product(conn: psycopg.Connection, definition: dict) -> int:
    product = definition["product"]
    row = conn.execute(
        "select id from mts_training.products where slug = %s", (product["slug"],)
    ).fetchone()
    if row:
        conn.execute(
            "update mts_training.products set name = %s, catalog_schema = %s where id = %s",
            (product["name"], product["schema"], row[0]),
        )
        return row[0]
    return conn.execute(
        """insert into mts_training.products (slug, name, catalog_schema)
           values (%s, %s, %s) returning id""",
        (product["slug"], product["name"], product["schema"]),
    ).fetchone()[0]


def ensure_skill(conn: psycopg.Connection, definition: dict, product_id: int) -> int:
    row = conn.execute(
        "select id from mts_training.skills where slug = %s", (definition["slug"],)
    ).fetchone()
    if row:
        conn.execute(
            "update mts_training.skills set title = %s, default_product_id = %s where id = %s",
            (definition["title"], product_id, row[0]),
        )
        return row[0]
    return conn.execute(
        """insert into mts_training.skills (slug, title, default_product_id)
           values (%s, %s, %s) returning id""",
        (definition["slug"], definition["title"], product_id),
    ).fetchone()[0]


def publish_version(conn: psycopg.Connection, skill_id: int, raw: str, definition: dict) -> None:
    content_hash = hashlib.sha256(raw.encode()).hexdigest()
    last = conn.execute(
        "select version, content_hash from mts_training.skill_versions "
        "where skill_id = %s order by version desc limit 1",
        (skill_id,),
    ).fetchone()
    if last and last[1] == content_hash:
        print(f"  {definition['slug']}: версия v{last[0]} актуальна")
        return
    version = (last[0] + 1) if last else 1
    conn.execute(
        """insert into mts_training.skill_versions (skill_id, version, content_hash, definition)
           values (%s, %s, %s, %s)""",
        (skill_id, version, content_hash, json.dumps(definition, ensure_ascii=False)),
    )
    print(f"  {definition['slug']}: опубликована версия v{version}")


def main() -> int:
    skill_dirs = sorted(p for p in (ROOT / "skills").iterdir() if (p / "skill.yaml").exists())
    if not skill_dirs:
        print("skills/ пуст", file=sys.stderr)
        return 1
    with psycopg.connect(settings.db_dsn, autocommit=True) as conn:
        for directory in skill_dirs:
            path = directory / "skill.yaml"
            raw = path.read_text()
            definition = yaml.safe_load(raw)
            try:
                validate(definition, str(path))
            except SkillError as exc:
                print(f"ОШИБКА: {exc}", file=sys.stderr)
                return 1
            product_id = ensure_product(conn, definition)
            skill_id = ensure_skill(conn, definition, product_id)
            publish_version(conn, skill_id, raw, definition)
    print("все скиллы опубликованы")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
