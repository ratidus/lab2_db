"""
Альтернативна реалізація компонента Model засобами SQLAlchemy 2.x ORM.
Зберігає 100% сумісність інтерфейсу (назви методів, параметри, формати повернення)
із попередньою SQL-версією, завдяки чому controller.py, view.py та main.py працюють без змін.
Лабораторна робота №2 | Студент: Кученьов Ілля Дмитрович, група КВ-42, варіант 9.
"""

from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from psycopg import errors as pg_errors
from sqlalchemy import URL, create_engine, distinct, func, select, text
from sqlalchemy.exc import DataError, IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from orm_models import Application, Base, Candidate, Company, Resume, Vacancy

try:
    from dotenv import load_dotenv

    base_dir = Path(__file__).resolve().parent
    if (base_dir / ".env").exists():
        load_dotenv(base_dir / ".env")
    elif (base_dir / ".env.example").exists():
        load_dotenv(base_dir / ".env.example")
except ImportError:
    pass


class Model:
    """Компонент Model на основі SQLAlchemy 2.x ORM (драйвер psycopg 3)."""

    def __init__(self) -> None:
        dbname = os.getenv("DB_NAME", "lab1")
        user = os.getenv("DB_USER", "postgres")
        password = os.getenv("DB_PASSWORD", "postgres")
        host = os.getenv("DB_HOST", "localhost")
        port = int(os.getenv("DB_PORT", "5432"))

        db_url = URL.create(
            drivername="postgresql+psycopg",
            username=user,
            password=password,
            host=host,
            port=port,
            database=dbname,
        )

        try:
            self.engine = create_engine(db_url, echo=False, pool_pre_ping=True)
            self.SessionLocal = sessionmaker(bind=self.engine, expire_on_commit=False)
            # Перевірка реального підключення до сервера PostgreSQL
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            self.create_tables()
        except OperationalError:
            print(
                f"\n[ПОМИЛКА ПІДКЛЮЧЕННЯ ДО БД] Не вдалося підключитися до PostgreSQL через SQLAlchemy "
                f"(host={host}, port={port}, dbname={dbname}, user={user}).\n"
                "Перевірте пароль та порт у .env або model.py."
            )
            sys.exit(1)

    def create_tables(self) -> None:
        """Створює відсутні таблиці через Base.metadata.create_all() та синхронізує обмеження."""
        Base.metadata.create_all(self.engine)
        with self.SessionLocal() as session:
            session.execute(
                text(
                    """
                    ALTER TABLE public.vacancies
                        ADD COLUMN IF NOT EXISTS is_remote BOOLEAN NOT NULL DEFAULT FALSE;

                    SELECT setval(pg_get_serial_sequence('public.companies', 'company_id'),
                                  COALESCE((SELECT MAX(company_id) FROM public.companies), 1));
                    SELECT setval(pg_get_serial_sequence('public.candidates', 'candidate_id'),
                                  COALESCE((SELECT MAX(candidate_id) FROM public.candidates), 1));
                    SELECT setval(pg_get_serial_sequence('public.vacancies', 'vacancy_id'),
                                  COALESCE((SELECT MAX(vacancy_id) FROM public.vacancies), 1));
                    SELECT setval(pg_get_serial_sequence('public.resumes', 'resume_id'),
                                  COALESCE((SELECT MAX(resume_id) FROM public.resumes), 1));
                    SELECT setval(pg_get_serial_sequence('public.applications', 'application_id'),
                                  COALESCE((SELECT MAX(application_id) FROM public.applications), 1));
                    """
                )
            )
            session.commit()

    def _explain_error(self, session: Session, err: Exception) -> str:
        """Виконує session.rollback() і формує зрозуміле повідомлення без системного трасування."""
        session.rollback()
        orig = getattr(err, "orig", err)

        if isinstance(orig, pg_errors.UniqueViolation):
            return (
                "Помилка унікальності (UNIQUE): запис із таким email, телефоном "
                "або парою (resume_id, vacancy_id) вже існує."
            )
        if isinstance(orig, pg_errors.ForeignKeyViolation):
            return (
                "Помилка зовнішнього ключа (FOREIGN KEY): вказаний ID пов'язаного запису не існує "
                "або видалення заборонено правилом ON DELETE RESTRICT (є залежні записи)."
            )
        if isinstance(orig, pg_errors.CheckViolation):
            return (
                "Помилка перевірки обмеження (CHECK): зарплата має бути > 0, "
                "а статус — одним зі значень: Submitted, Interview, Offer, Rejected."
            )
        if isinstance(orig, pg_errors.NotNullViolation):
            return "Помилка NOT NULL: обов'язкове поле не може бути порожнім."
        if isinstance(orig, pg_errors.RaiseException):
            # Повідомлення від користувацького тригера PostgreSQL (RAISE EXCEPTION)
            diag = getattr(orig, "diag", None)
            msg = getattr(diag, "message_primary", None) if diag else None
            return f"Операцію заблоковано тригером БД: {msg or 'порушення бізнес-правила.'}"
        if isinstance(err, DataError) or isinstance(orig, pg_errors.DataError):
            return "Помилка формату даних: введене значення не відповідає типу стовпця або перевищує довжину."
        if isinstance(err, IntegrityError):
            return "Операцію відхилено через порушення обмежень цілісності бази даних."
        return "Операцію відхилено базою даних через помилку виконання."

    # =========================================================================
    # 1. Таблиця companies (CRUD засобами SQLAlchemy 2.x ORM)
    # =========================================================================
    def get_companies(self, limit: int = 20):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                stmt = select(Company).order_by(Company.company_id).limit(limit)
                companies = session.scalars(stmt).all()
                rows = [
                    (c.company_id, c.company_name, c.city, c.contact_email)
                    for c in companies
                ]
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, ["company_id", "company_name", "city", "contact_email"], rows, elapsed_ms, None
            except SQLAlchemyError as err:
                return False, [], [], 0.0, self._explain_error(session, err)

    def add_company(self, name: str, city: str, email: str):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                obj = Company(company_name=name, city=city, contact_email=email)
                session.add(obj)
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, f"Операцію виконано успішно за {elapsed_ms:.2f} мс (додано company_id={obj.company_id})."
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    def update_company(self, company_id: int, name: str, city: str, email: str):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                obj = session.get(Company, company_id)
                if obj is None:
                    return False, f"Запис із company_id={company_id} не знайдено."
                obj.company_name = name
                obj.city = city
                obj.contact_email = email
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, f"Операцію виконано успішно за {elapsed_ms:.2f} мс (оновлено company_id={company_id})."
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    def delete_company(self, company_id: int):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                obj = session.get(Company, company_id)
                if obj is None:
                    return False, f"Запис із company_id={company_id} не знайдено."
                session.delete(obj)
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, f"Операцію виконано успішно за {elapsed_ms:.2f} мс (видалено company_id={company_id})."
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    # =========================================================================
    # 2. Таблиця candidates (CRUD засобами SQLAlchemy 2.x ORM)
    # =========================================================================
    def get_candidates(self, limit: int = 20):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                stmt = select(Candidate).order_by(Candidate.candidate_id).limit(limit)
                candidates = session.scalars(stmt).all()
                rows = [
                    (c.candidate_id, c.full_name, c.email, c.phone)
                    for c in candidates
                ]
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, ["candidate_id", "full_name", "email", "phone"], rows, elapsed_ms, None
            except SQLAlchemyError as err:
                return False, [], [], 0.0, self._explain_error(session, err)

    def add_candidate(self, full_name: str, email: str, phone: str):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                obj = Candidate(full_name=full_name, email=email, phone=phone)
                session.add(obj)
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, f"Операцію виконано успішно за {elapsed_ms:.2f} мс (додано candidate_id={obj.candidate_id})."
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    def update_candidate(self, candidate_id: int, full_name: str, email: str, phone: str):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                obj = session.get(Candidate, candidate_id)
                if obj is None:
                    return False, f"Запис із candidate_id={candidate_id} не знайдено."
                obj.full_name = full_name
                obj.email = email
                obj.phone = phone
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, f"Операцію виконано успішно за {elapsed_ms:.2f} мс (оновлено candidate_id={candidate_id})."
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    def delete_candidate(self, candidate_id: int):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                obj = session.get(Candidate, candidate_id)
                if obj is None:
                    return False, f"Запис із candidate_id={candidate_id} не знайдено."
                session.delete(obj)
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, f"Операцію виконано успішно за {elapsed_ms:.2f} мс (видалено candidate_id={candidate_id})."
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    # =========================================================================
    # 3. Таблиця vacancies (CRUD засобами SQLAlchemy 2.x ORM)
    # =========================================================================
    def get_vacancies(self, limit: int = 20):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                stmt = (
                    select(
                        Vacancy.vacancy_id,
                        Vacancy.company_id,
                        Company.company_name,
                        Vacancy.title,
                        Vacancy.salary,
                        Vacancy.is_remote,
                    )
                    .join(Vacancy.company)
                    .order_by(Vacancy.vacancy_id)
                    .limit(limit)
                )
                rows = [tuple(r) for r in session.execute(stmt).all()]
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                cols = ["vacancy_id", "company_id", "company_name", "title", "salary", "is_remote"]
                return True, cols, rows, elapsed_ms, None
            except SQLAlchemyError as err:
                return False, [], [], 0.0, self._explain_error(session, err)

    def add_vacancy(self, company_id: int, title: str, salary: float, description: str, is_remote: bool):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                obj = Vacancy(
                    company_id=company_id,
                    title=title,
                    salary=salary,
                    description=description,
                    is_remote=is_remote,
                )
                session.add(obj)
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, f"Операцію виконано успішно за {elapsed_ms:.2f} мс (додано vacancy_id={obj.vacancy_id})."
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    def update_vacancy(
        self,
        vacancy_id: int,
        company_id: int,
        title: str,
        salary: float,
        description: str,
        is_remote: bool,
    ):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                obj = session.get(Vacancy, vacancy_id)
                if obj is None:
                    return False, f"Запис із vacancy_id={vacancy_id} не знайдено."
                obj.company_id = company_id
                obj.title = title
                obj.salary = salary
                obj.description = description
                obj.is_remote = is_remote
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, f"Операцію виконано успішно за {elapsed_ms:.2f} мс (оновлено vacancy_id={vacancy_id})."
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    def delete_vacancy(self, vacancy_id: int):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                obj = session.get(Vacancy, vacancy_id)
                if obj is None:
                    return False, f"Запис із vacancy_id={vacancy_id} не знайдено."
                cascaded = session.scalar(
                    select(func.count(Application.application_id)).where(
                        Application.vacancy_id == vacancy_id
                    )
                ) or 0
                session.delete(obj)
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return (
                    True,
                    f"Операцію виконано успішно за {elapsed_ms:.2f} мс (видалено vacancy_id={vacancy_id}). "
                    f"Каскадно видалено пов'язаних відгуків (ON DELETE CASCADE): {cascaded}.",
                )
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    # =========================================================================
    # 4. Таблиця resumes (CRUD засобами SQLAlchemy 2.x ORM)
    # =========================================================================
    def get_resumes(self, limit: int = 20):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                stmt = (
                    select(
                        Resume.resume_id,
                        Resume.candidate_id,
                        Candidate.full_name,
                        Resume.title,
                        Resume.expected_salary,
                        Resume.skills,
                    )
                    .join(Resume.candidate)
                    .order_by(Resume.resume_id)
                    .limit(limit)
                )
                rows = [tuple(r) for r in session.execute(stmt).all()]
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                cols = ["resume_id", "candidate_id", "full_name", "title", "expected_salary", "skills"]
                return True, cols, rows, elapsed_ms, None
            except SQLAlchemyError as err:
                return False, [], [], 0.0, self._explain_error(session, err)

    def add_resume(self, candidate_id: int, title: str, skills: str, expected_salary: float):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                obj = Resume(
                    candidate_id=candidate_id,
                    title=title,
                    skills=skills,
                    expected_salary=expected_salary,
                )
                session.add(obj)
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, f"Операцію виконано успішно за {elapsed_ms:.2f} мс (додано resume_id={obj.resume_id})."
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    def update_resume(
        self, resume_id: int, candidate_id: int, title: str, skills: str, expected_salary: float
    ):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                obj = session.get(Resume, resume_id)
                if obj is None:
                    return False, f"Запис із resume_id={resume_id} не знайдено."
                obj.candidate_id = candidate_id
                obj.title = title
                obj.skills = skills
                obj.expected_salary = expected_salary
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, f"Операцію виконано успішно за {elapsed_ms:.2f} мс (оновлено resume_id={resume_id})."
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    def delete_resume(self, resume_id: int):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                obj = session.get(Resume, resume_id)
                if obj is None:
                    return False, f"Запис із resume_id={resume_id} не знайдено."
                cascaded = session.scalar(
                    select(func.count(Application.application_id)).where(
                        Application.resume_id == resume_id
                    )
                ) or 0
                session.delete(obj)
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return (
                    True,
                    f"Операцію виконано успішно за {elapsed_ms:.2f} мс (видалено resume_id={resume_id}). "
                    f"Каскадно видалено пов'язаних відгуків (ON DELETE CASCADE): {cascaded}.",
                )
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    # =========================================================================
    # 5. Таблиця applications (CRUD засобами SQLAlchemy 2.x ORM)
    # =========================================================================
    def get_applications(self, limit: int = 20):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                stmt = (
                    select(
                        Application.application_id,
                        Application.resume_id,
                        Application.vacancy_id,
                        func.to_char(Application.apply_date, "YYYY-MM-DD HH24:MI").label("apply_date"),
                        Application.status,
                    )
                    .order_by(Application.application_id)
                    .limit(limit)
                )
                rows = [tuple(r) for r in session.execute(stmt).all()]
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                cols = ["application_id", "resume_id", "vacancy_id", "apply_date", "status"]
                return True, cols, rows, elapsed_ms, None
            except SQLAlchemyError as err:
                return False, [], [], 0.0, self._explain_error(session, err)

    def add_application(self, resume_id: int, vacancy_id: int, status: str):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                obj = Application(resume_id=resume_id, vacancy_id=vacancy_id, status=status)
                session.add(obj)
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, f"Операцію виконано успішно за {elapsed_ms:.2f} мс (додано application_id={obj.application_id})."
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    def update_application(self, application_id: int, status: str):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                obj = session.get(Application, application_id)
                if obj is None:
                    return False, f"Запис із application_id={application_id} не знайдено."
                obj.status = status
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, f"Операцію виконано успішно за {elapsed_ms:.2f} мс (оновлено application_id={application_id})."
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    def delete_application(self, application_id: int):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                obj = session.get(Application, application_id)
                if obj is None:
                    return False, f"Запис із application_id={application_id} не знайдено."
                session.delete(obj)
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, f"Операцію виконано успішно за {elapsed_ms:.2f} мс (видалено application_id={application_id})."
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    # =========================================================================
    # 6. Пакетна SQL-генерація 100 000 записів (залишається нативним SQL)
    # =========================================================================
    def _execute_sql_batch(self, sql_str: str, params: dict | None = None):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                res = session.execute(text(sql_str), params or {})
                affected = res.rowcount
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, f"Операцію виконано успішно за {elapsed_ms:.2f} мс (змінено рядків: {affected})."
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    def reset_generated_data(self):
        sql = """
            DELETE FROM public.applications WHERE application_id > 5;
            DELETE FROM public.vacancies WHERE vacancy_id > 5;
            DELETE FROM public.resumes WHERE resume_id > 4;
            DELETE FROM public.candidates WHERE candidate_id > 4;
            DELETE FROM public.companies WHERE company_id > 4;
            SELECT setval(pg_get_serial_sequence('public.companies', 'company_id'), COALESCE((SELECT MAX(company_id) FROM public.companies), 1));
            SELECT setval(pg_get_serial_sequence('public.candidates', 'candidate_id'), COALESCE((SELECT MAX(candidate_id) FROM public.candidates), 1));
            SELECT setval(pg_get_serial_sequence('public.vacancies', 'vacancy_id'), COALESCE((SELECT MAX(vacancy_id) FROM public.vacancies), 1));
            SELECT setval(pg_get_serial_sequence('public.resumes', 'resume_id'), COALESCE((SELECT MAX(resume_id) FROM public.resumes), 1));
            SELECT setval(pg_get_serial_sequence('public.applications', 'application_id'), COALESCE((SELECT MAX(application_id) FROM public.applications), 1));
        """
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                session.execute(text(sql))
                session.commit()
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return True, f"Попередні згенеровані записи очищено за {elapsed_ms:.2f} мс."
            except SQLAlchemyError as err:
                return False, self._explain_error(session, err)

    def generate_companies(self, count: int):
        sql = """
            WITH base AS (SELECT COALESCE(MAX(company_id), 0) AS max_id FROM public.companies)
            INSERT INTO public.companies (company_name, city, contact_email)
            SELECT
                (ARRAY['Soft', 'Tech', 'Cyber', 'Data', 'Cloud', 'Nova', 'Smart', 'Global'])[1 + trunc(random() * 8)::int]
                || ' ' ||
                (ARRAY['Systems', 'Solutions', 'Labs', 'Dynamics', 'Group', 'Hub', 'Vision', 'Works'])[1 + trunc(random() * 8)::int]
                || ' #' || (base.max_id + gs)::text,
                (ARRAY['Київ', 'Львів', 'Харків', 'Дніпро', 'Одеса', 'Вінниця'])[1 + trunc(random() * 6)::int],
                'hr.' || lower(chr(trunc(65 + random() * 25)::int) || chr(trunc(65 + random() * 25)::int))
                || '.' || (base.max_id + gs)::text || '@company.ua'
            FROM generate_series(1, :cnt) AS gs CROSS JOIN base;
        """
        return self._execute_sql_batch(sql, {"cnt": count})

    def generate_candidates(self, count: int):
        sql = """
            WITH base AS (SELECT COALESCE(MAX(candidate_id), 0) AS max_id FROM public.candidates)
            INSERT INTO public.candidates (full_name, email, phone)
            SELECT
                (ARRAY['Олександр', 'Ілля', 'Дмитро', 'Максим', 'Артем', 'Марія', 'Анна', 'Софія'])[1 + trunc(random() * 8)::int]
                || ' ' ||
                (ARRAY['Мельник', 'Шевченко', 'Коваленко', 'Бондаренко', 'Бойко', 'Ткаченко', 'Кравченко', 'Коваль'])[1 + trunc(random() * 8)::int],
                'cand.' || lower(chr(trunc(65 + random() * 25)::int) || chr(trunc(65 + random() * 25)::int))
                || '.' || (base.max_id + gs)::text || '@gmail.com',
                '+380' || lpad((500000000 + base.max_id + gs)::text, 9, '0')
            FROM generate_series(1, :cnt) AS gs CROSS JOIN base;
        """
        return self._execute_sql_batch(sql, {"cnt": count})

    def generate_vacancies(self, count: int):
        sql = """
            WITH comp AS (SELECT array_agg(company_id) AS ids, count(*)::int AS cnt FROM public.companies)
            INSERT INTO public.vacancies (company_id, title, salary, description, is_remote)
            SELECT
                comp.ids[1 + trunc(random() * comp.cnt)::int],
                (ARRAY['Junior', 'Middle', 'Senior', 'Lead'])[1 + trunc(random() * 4)::int]
                || ' ' ||
                (ARRAY['Python Engineer', 'Golang Developer', 'C++ CV Engineer', 'Data Analyst', 'DevOps Engineer', 'DBA'])[1 + trunc(random() * 6)::int],
                round((20000 + random() * 160000)::numeric, 2),
                'Розробка ПЗ, робота з PostgreSQL та оптимізація запитів.',
                (random() >= 0.45)
            FROM generate_series(1, :cnt) AS gs CROSS JOIN comp
            WHERE comp.cnt > 0;
        """
        return self._execute_sql_batch(sql, {"cnt": count})

    def generate_resumes(self, count: int):
        sql = """
            WITH cand AS (SELECT array_agg(candidate_id) AS ids, count(*)::int AS cnt FROM public.candidates)
            INSERT INTO public.resumes (candidate_id, title, skills, expected_salary)
            SELECT
                cand.ids[1 + trunc(random() * cand.cnt)::int],
                (ARRAY['Python / Backend Developer', 'Golang Developer', 'Computer Vision Engineer', 'Data Analyst', 'DevOps Engineer'])[1 + trunc(random() * 5)::int],
                (ARRAY['Python, PostgreSQL, Docker, Git', 'Golang, PostgreSQL, Redis, gRPC', 'C++, Python, OpenCV, PyTorch, SQL', 'SQL, Python, Pandas, PowerBI'])[1 + trunc(random() * 4)::int],
                round((18000 + random() * 142000)::numeric, 2)
            FROM generate_series(1, :cnt) AS gs CROSS JOIN cand
            WHERE cand.cnt > 0;
        """
        return self._execute_sql_batch(sql, {"cnt": count})

    def generate_applications(self, count: int):
        sql = """
            WITH r_pool AS (SELECT array_agg(resume_id ORDER BY resume_id) AS ids, count(*)::bigint AS cnt FROM public.resumes),
                 v_pool AS (SELECT array_agg(vacancy_id ORDER BY vacancy_id) AS ids, count(*)::bigint AS cnt FROM public.vacancies),
                 offset_base AS (SELECT COUNT(*)::bigint AS off FROM public.applications)
            INSERT INTO public.applications (resume_id, vacancy_id, apply_date, status)
            SELECT
                r_pool.ids[1 + (((gs + offset_base.off - 1) / v_pool.cnt) % r_pool.cnt)::int],
                v_pool.ids[1 + ((gs + offset_base.off - 1) % v_pool.cnt)::int],
                timestamptz '2025-01-01 08:00:00+02' +
                    random() * (timestamptz '2026-11-14 20:00:00+02' - timestamptz '2025-01-01 08:00:00+02'),
                (ARRAY['Submitted', 'Interview', 'Offer', 'Rejected'])[1 + trunc(random() * 4)::int]
            FROM generate_series(1, :cnt) AS gs
            CROSS JOIN r_pool CROSS JOIN v_pool CROSS JOIN offset_base
            WHERE r_pool.cnt > 0 AND v_pool.cnt > 0
            ON CONFLICT DO NOTHING;
        """
        return self._execute_sql_batch(sql, {"cnt": count})

    # =========================================================================
    # 7. Три параметризовані пошукові запити через SQLAlchemy 2.x ORM select()
    # =========================================================================
    @staticmethod
    def _parse_dt(value: str, end_of_day: bool = False) -> datetime:
        """Перетворює рядок дати 'YYYY-MM-DD' на об'єкт datetime із часовою зоною для SQLAlchemy DateTime."""
        tz = timezone(timedelta(hours=2))
        s = value.strip()
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(s, fmt)
                if fmt == "%Y-%m-%d" and end_of_day:
                    dt = dt.replace(hour=23, minute=59, second=59)
                return dt.replace(tzinfo=tz)
            except ValueError:
                continue
        return datetime.fromisoformat(s)

    def search_vacancies(self, min_salary, max_salary, title_like, city_like, is_remote):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                stmt = (
                    select(
                        Vacancy.vacancy_id,
                        Company.company_name,
                        Company.city,
                        Vacancy.title,
                        Vacancy.salary,
                        Vacancy.is_remote,
                        Company.contact_email,
                    )
                    .join(Vacancy.company)
                    .where(
                        Vacancy.salary.between(min_salary, max_salary),
                        Vacancy.title.ilike(title_like),
                        Company.city.ilike(city_like),
                        Vacancy.is_remote == is_remote,
                    )
                    .order_by(Vacancy.salary.desc())
                    .limit(20)
                )
                rows = [tuple(r) for r in session.execute(stmt).all()]
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                cols = ["vacancy_id", "company_name", "city", "title", "salary", "is_remote", "contact_email"]
                return True, cols, rows, elapsed_ms, None
            except SQLAlchemyError as err:
                return False, [], [], 0.0, self._explain_error(session, err)

    def search_applications(self, date_from, date_to, min_exp, max_exp, skills_like, status_like, is_remote):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                dt_from = self._parse_dt(date_from, end_of_day=False)
                dt_to = self._parse_dt(date_to, end_of_day=True)
                stmt = (
                    select(
                        Application.application_id,
                        Candidate.full_name,
                        Resume.title.label("resume_title"),
                        Resume.expected_salary,
                        Company.company_name,
                        Vacancy.title.label("vacancy_title"),
                        func.to_char(Application.apply_date, "YYYY-MM-DD HH24:MI").label("apply_date"),
                        Application.status,
                    )
                    .select_from(Application)
                    .join(Resume, Application.resume_id == Resume.resume_id)
                    .join(Candidate, Resume.candidate_id == Candidate.candidate_id)
                    .join(Vacancy, Application.vacancy_id == Vacancy.vacancy_id)
                    .join(Company, Vacancy.company_id == Company.company_id)
                    .where(
                        Application.apply_date.between(dt_from, dt_to),
                        Resume.expected_salary.between(min_exp, max_exp),
                        Resume.skills.ilike(skills_like),
                        Application.status.like(status_like),
                        Vacancy.is_remote == is_remote,
                    )
                    .order_by(Application.apply_date.desc())
                    .limit(20)
                )
                rows = [tuple(r) for r in session.execute(stmt).all()]
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                cols = [
                    "application_id",
                    "full_name",
                    "resume_title",
                    "expected_salary",
                    "company_name",
                    "vacancy_title",
                    "apply_date",
                    "status",
                ]
                return True, cols, rows, elapsed_ms, None
            except SQLAlchemyError as err:
                return False, [], [], 0.0, self._explain_error(session, err)

    def search_company_stats(
        self, city_like, title_like, is_remote, date_from, date_to, min_apps, min_avg, max_avg
    ):
        start = time.perf_counter()
        with self.SessionLocal() as session:
            try:
                dt_from = self._parse_dt(date_from, end_of_day=False)
                dt_to = self._parse_dt(date_to, end_of_day=True)
                total_apps = func.count(Application.application_id).label("total_applications")
                offers_cnt = (
                    func.count(Application.application_id)
                    .filter(Application.status == "Offer")
                    .label("offers_count")
                )
                avg_sal = func.round(func.avg(Vacancy.salary), 2).label("avg_salary")

                stmt = (
                    select(
                        Company.company_id,
                        Company.company_name,
                        Company.city,
                        func.count(distinct(Vacancy.vacancy_id)).label("vacancies_count"),
                        total_apps,
                        offers_cnt,
                        avg_sal,
                        func.max(Vacancy.salary).label("max_salary"),
                    )
                    .join(Vacancy, Company.company_id == Vacancy.company_id)
                    .outerjoin(
                        Application,
                        (Vacancy.vacancy_id == Application.vacancy_id)
                        & Application.apply_date.between(dt_from, dt_to),
                    )
                    .where(
                        Company.city.ilike(city_like),
                        Vacancy.title.ilike(title_like),
                        Vacancy.is_remote == is_remote,
                    )
                    .group_by(Company.company_id, Company.company_name, Company.city)
                    .having(
                        func.count(Application.application_id) >= min_apps,
                        func.avg(Vacancy.salary).between(min_avg, max_avg),
                    )
                    .order_by(total_apps.desc(), avg_sal.desc())
                    .limit(20)
                )
                rows = [tuple(r) for r in session.execute(stmt).all()]
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                cols = [
                    "company_id",
                    "company_name",
                    "city",
                    "vacancies_count",
                    "total_applications",
                    "offers_count",
                    "avg_salary",
                    "max_salary",
                ]
                return True, cols, rows, elapsed_ms, None
            except SQLAlchemyError as err:
                return False, [], [], 0.0, self._explain_error(session, err)