"""
Декларативні ORM-моделі SQLAlchemy 2.x для бази даних «Платформа пошуку роботи» (lab1).
Лабораторна робота №2 | Студент: Кученьов Ілля Дмитрович, група КВ-42, варіант 9.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Базовий клас для всіх декларативних ORM-моделей SQLAlchemy 2.x."""
    pass


class Company(Base):
    """ORM-модель таблиці public.companies (Компанії-роботодавці)."""

    __tablename__ = "companies"
    __table_args__ = {"schema": "public"}

    company_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_name: Mapped[str] = mapped_column(String(100), nullable=False)
    city: Mapped[str] = mapped_column(String(50), nullable=False)
    contact_email: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)

    # Зв'язок 1:M (одна компанія -> багато вакансій)
    vacancies: Mapped[List["Vacancy"]] = relationship(
        back_populates="company",
        passive_deletes=True,
    )

    def __repr__(self) -> str:
        return f"<Company(id={self.company_id}, name={self.company_name!r}, city={self.city!r})>"


class Candidate(Base):
    """ORM-модель таблиці public.candidates (Кандидати / шукачі роботи)."""

    __tablename__ = "candidates"
    __table_args__ = {"schema": "public"}

    candidate_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    full_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    phone: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)

    # Зв'язок 1:M (один кандидат -> багато резюме)
    resumes: Mapped[List["Resume"]] = relationship(
        back_populates="candidate",
        passive_deletes=True,
    )

    def __repr__(self) -> str:
        return f"<Candidate(id={self.candidate_id}, full_name={self.full_name!r})>"


class Vacancy(Base):
    """ORM-модель таблиці public.vacancies (Відкриті вакансії компаній)."""

    __tablename__ = "vacancies"
    __table_args__ = (
        CheckConstraint("salary IS NULL OR salary > 0", name="chk_vacancies_salary_positive"),
        {"schema": "public"},
    )

    vacancy_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("public.companies.company_id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    salary: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_remote: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")

    # Зворотний бік зв'язку 1:M (вакансія -> компанія)
    company: Mapped["Company"] = relationship(back_populates="vacancies")

    # Зв'язок 1:M з асоціативною таблицею applications (ON DELETE CASCADE)
    applications: Mapped[List["Application"]] = relationship(
        back_populates="vacancy",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    # Прямий зв'язок M:N (вакансії <-> резюме через таблицю applications)
    resumes: Mapped[List["Resume"]] = relationship(
        secondary="public.applications",
        back_populates="vacancies",
        viewonly=True,
    )

    def __repr__(self) -> str:
        return f"<Vacancy(id={self.vacancy_id}, title={self.title!r}, salary={self.salary})>"


class Resume(Base):
    """ORM-модель таблиці public.resumes (Резюме кандидатів)."""

    __tablename__ = "resumes"
    __table_args__ = (
        CheckConstraint(
            "expected_salary IS NULL OR expected_salary > 0",
            name="chk_resumes_expected_salary_positive",
        ),
        {"schema": "public"},
    )

    resume_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    candidate_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("public.candidates.candidate_id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    skills: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    expected_salary: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2), nullable=True)

    # Зворотний бік зв'язку 1:M (резюме -> кандидат)
    candidate: Mapped["Candidate"] = relationship(back_populates="resumes")

    # Зв'язок 1:M з асоціативною таблицею applications (ON DELETE CASCADE)
    applications: Mapped[List["Application"]] = relationship(
        back_populates="resume",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    # Прямий зв'язок M:N (резюме <-> вакансії через таблицю applications)
    vacancies: Mapped[List["Vacancy"]] = relationship(
        secondary="public.applications",
        back_populates="resumes",
        viewonly=True,
    )

    def __repr__(self) -> str:
        return f"<Resume(id={self.resume_id}, title={self.title!r})>"


class Application(Base):
    """ORM-модель сполучної таблиці public.applications (Відгуки резюме на вакансії)."""

    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("resume_id", "vacancy_id", name="applications_resume_id_vacancy_id_key"),
        CheckConstraint(
            "status IN ('Submitted', 'Interview', 'Offer', 'Rejected')",
            name="chk_applications_status",
        ),
        {"schema": "public"},
    )

    application_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    resume_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("public.resumes.resume_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    vacancy_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("public.vacancies.vacancy_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    apply_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
    )
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="Submitted",
        server_default="Submitted",
    )

    # Зворотні зв'язки до Resume та Vacancy
    resume: Mapped["Resume"] = relationship(back_populates="applications")
    vacancy: Mapped["Vacancy"] = relationship(back_populates="applications")

    def __repr__(self) -> str:
        return (
            f"<Application(id={self.application_id}, resume_id={self.resume_id}, "
            f"vacancy_id={self.vacancy_id}, status={self.status!r})>"
        )
