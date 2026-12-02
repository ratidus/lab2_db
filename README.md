# Лабораторна робота №2: Об'єктно-реляційне відображення (SQLAlchemy ORM), індексація та тригери PostgreSQL

**Дисципліна:** Бази даних і засоби управління  
**Студент:** Кученьов Ілля Дмитрович, група КВ-42  
**Варіант:** 9 (`B-tree, BRIN`; тригер `BEFORE DELETE, UPDATE`)  
**Посилання на звіт у Google Docs:** (https://docs.google.com/document/d/1Jk3Wmzgjobddha1Yrd8ySoQ2lzTABbtE/edit?usp=sharing&ouid=110918865181166170565&rtpof=true&sd=true)

## Короткий опис завдання

1. **Реалізація ORM-версії компонента `Model` (`orm_models.py`, `model.py`)** засобами **SQLAlchemy 2.x** (`DeclarativeBase`, `Mapped`, `mapped_column`, `relationship`, `Session`, `select()`, `add()`, `delete()`, `commit()`, `rollback()`) зі збереженням повного контракту методів, завдяки чому `controller.py`, `view.py` та `main.py` працюють без змін.
2. **Дослідження індексів PostgreSQL (`indexes.sql`)** для варіанта 9 (`B-tree` та `BRIN`) на 100 000+ записів таблиць `vacancies` та `applications` із використанням `ANALYZE` та `EXPLAIN (ANALYZE, BUFFERS)`, включно з аналізом випадку відсутності прискорення.
3. **Розроблення тригерної функції PL/pgSQL та тригера (`trigger.sql`)** для подій `BEFORE DELETE, UPDATE` на таблиці `public.vacancies` із використанням `NEW`, `OLD`, `TG_OP`, `IF`/`CASE`, явного курсора (`CURSOR` + `LOOP`) та блоку обробки винятків `EXCEPTION`.

## Структура файлів

```text
├── README.md                        # Опис ЛР №2 та інструкція запуску
├── requirements.txt                 # SQLAlchemy>=2.0.30, psycopg[binary]>=3.2.0, python-dotenv
├── .env.example                     # Шаблон параметрів підключення до PostgreSQL
├── main.py                          # Точка входу (без змін з РГР)
├── controller.py                    # Controller MVC (без змін з РГР)
├── view.py                          # View MVC (без змін з РГР)
├── orm_models.py                    # Декларативні ORM-класи SQLAlchemy 2.x для 5 таблиць
├── model.py                         # Реалізація Model на SQLAlchemy 2.x ORM
├── indexes.sql                      # DDL індексів B-tree / BRIN та 5 запитів EXPLAIN (ANALYZE, BUFFERS)
├── trigger.sql                      # Тригерна функція PL/pgSQL (BEFORE DELETE, UPDATE) та 4 тести
└── Кученьов_Ілля_КВ-42_ЛР2_БД.pdf  # Звіт з Лабораторної роботи №2
```

## Запуск програми

```bash
pip install -r requirements.txt
cp .env.example .env
# Вкажіть свій DB_PASSWORD та DB_PORT у файлі .env
python main.py
```
