-- ============================================================================
-- Лабораторна робота №2: Дослідження індексів PostgreSQL (B-tree та BRIN)
-- Студент: Кученьов Ілля Дмитрович, група КВ-42, варіант 9 (база даних lab1)
-- Типи індексів за варіантом: B-tree, BRIN
-- Таблиці з великим обсягом даних (>100 000 записів): vacancies, applications
-- ============================================================================

-- 0. Очищення попередніх дослідницьких індексів та оновлення статистики
DROP INDEX IF EXISTS public.idx_vacancies_remote_salary_btree;
DROP INDEX IF EXISTS public.idx_applications_status_date_btree;
DROP INDEX IF EXISTS public.idx_applications_id_brin;
DROP INDEX IF EXISTS public.idx_applications_date_brin;

ANALYZE public.companies;
ANALYZE public.vacancies;
ANALYZE public.applications;

-- Перевірка фізичної кореляції стовпців (критично для розуміння роботи BRIN):
-- Для application_id кореляція близька до 1.0 (послідовна вставка SERIAL),
-- а для apply_date (випадкова генерація) кореляція близька до 0.0.
SELECT tablename, attname, correlation
FROM pg_stats
WHERE schemaname = 'public'
  AND (
      (tablename = 'vacancies'    AND attname IN ('vacancy_id', 'salary', 'is_remote'))
   OR (tablename = 'applications' AND attname IN ('application_id', 'apply_date', 'status'))
  );

-- ============================================================================
-- ЧАСТИНА 1. ВИМІРЮВАННЯ ДО СТВОРЕННЯ ІНДЕКСІВ (EXPLAIN (ANALYZE, BUFFERS))
-- Рекомендується виконати кожен запит 2-3 рази для прогріву кешу (shared buffers).
-- ============================================================================

-- Запит 1 (фільтрація діапазону + сортування ORDER BY + LIMIT) — ціль для B-tree
EXPLAIN (ANALYZE, BUFFERS)
SELECT v.vacancy_id, c.company_name, v.title, v.salary, v.is_remote
FROM public.vacancies v
JOIN public.companies c ON v.company_id = c.company_id
WHERE v.is_remote = TRUE
  AND v.salary BETWEEN 175000 AND 180000
ORDER BY v.salary DESC
LIMIT 20;

-- Запит 2 (фільтрація + групування GROUP BY + агрегування COUNT/AVG/MAX) — ціль для B-tree
EXPLAIN (ANALYZE, BUFFERS)
SELECT c.city,
       COUNT(v.vacancy_id) AS vacancies_count,
       ROUND(AVG(v.salary), 2) AS avg_salary,
       MAX(v.salary) AS max_salary
FROM public.vacancies v
JOIN public.companies c ON v.company_id = c.company_id
WHERE v.is_remote = TRUE
  AND v.salary BETWEEN 170000 AND 180000
GROUP BY c.city
ORDER BY avg_salary DESC;

-- Запит 3 (діапазонний пошук + агрегування за висококорельованим полем) — ціль для BRIN (ефективний)
EXPLAIN (ANALYZE, BUFFERS)
SELECT status,
       COUNT(*) AS apps_count,
       MIN(apply_date) AS first_apply,
       MAX(apply_date) AS last_apply
FROM public.applications
WHERE application_id BETWEEN 90000 AND 95000
GROUP BY status
ORDER BY apps_count DESC;

-- Запит 4 (фільтрація по даті подання та статусу) — ціль для B-tree (status, apply_date)
EXPLAIN (ANALYZE, BUFFERS)
SELECT application_id, resume_id, vacancy_id, apply_date, status
FROM public.applications
WHERE status = 'Offer'
  AND apply_date BETWEEN '2026-10-01 00:00:00+03'::timestamptz
                     AND '2026-10-15 23:59:59+03'::timestamptz
ORDER BY apply_date DESC
LIMIT 30;

-- Запит 5 (випадок, коли індекс НЕ використовується або НЕ дає виграшу):
-- а) Низька селективність (вибирається ~70% таблиці) -> Seq Scan швидший за B-tree;
-- б) BRIN на стовпці apply_date із нульовою фізичною кореляцією (випадкові дати).
EXPLAIN (ANALYZE, BUFFERS)
SELECT COUNT(*), ROUND(AVG(salary), 2)
FROM public.vacancies
WHERE salary > 40000;

-- ============================================================================
-- ЧАСТИНА 2. СТВОРЕННЯ ІНДЕКСІВ (B-tree та BRIN) ТА ОНОВЛЕННЯ СТАТИСТИКИ
-- ============================================================================

-- 1. Складений B-tree індекс на vacancies (рівність is_remote + діапазон і сортування salary DESC)
CREATE INDEX idx_vacancies_remote_salary_btree
    ON public.vacancies USING btree (is_remote, salary DESC);

-- 2. Складений B-tree індекс на applications (рівність status + діапазон дат apply_date)
CREATE INDEX idx_applications_status_date_btree
    ON public.applications USING btree (status, apply_date DESC);

-- 3. BRIN-індекс на фізично впорядкованому стовпці application_id (pages_per_range = 32)
CREATE INDEX idx_applications_id_brin
    ON public.applications USING brin (application_id)
    WITH (pages_per_range = 32);

-- 4. BRIN-індекс на невпорядкованому стовпці apply_date (для демонстрації низької ефективності BRIN
--    при відсутності фізичної кореляції значень)
CREATE INDEX idx_applications_date_brin
    ON public.applications USING brin (apply_date)
    WITH (pages_per_range = 32);

ANALYZE public.vacancies;
ANALYZE public.applications;

-- Порівняння розмірів створених індексів на диску (B-tree проти BRIN):
SELECT indexrelname AS index_name,
       pg_size_pretty(pg_relation_size(indexrelid)) AS index_size
FROM pg_stat_user_indexes
WHERE schemaname = 'public'
  AND indexrelname LIKE 'idx_%'
ORDER BY pg_relation_size(indexrelid) DESC;

-- ============================================================================
-- ЧАСТИНА 3. ВИМІРЮВАННЯ ПІСЛЯ СТВОРЕННЯ ІНДЕКСІВ (ТІ САМІ 5 ЗАПИТІВ)
-- ============================================================================

-- Запит 1 (після B-tree): очікується Index Scan Backward / Index Scan по idx_vacancies_remote_salary_btree
EXPLAIN (ANALYZE, BUFFERS)
SELECT v.vacancy_id, c.company_name, v.title, v.salary, v.is_remote
FROM public.vacancies v
JOIN public.companies c ON v.company_id = c.company_id
WHERE v.is_remote = TRUE
  AND v.salary BETWEEN 175000 AND 180000
ORDER BY v.salary DESC
LIMIT 20;

-- Запит 2 (після B-tree): очікується Bitmap Index Scan / Index Scan по idx_vacancies_remote_salary_btree
EXPLAIN (ANALYZE, BUFFERS)
SELECT c.city,
       COUNT(v.vacancy_id) AS vacancies_count,
       ROUND(AVG(v.salary), 2) AS avg_salary,
       MAX(v.salary) AS max_salary
FROM public.vacancies v
JOIN public.companies c ON v.company_id = c.company_id
WHERE v.is_remote = TRUE
  AND v.salary BETWEEN 170000 AND 180000
GROUP BY c.city
ORDER BY avg_salary DESC;

-- Запит 3 (після BRIN): порівняння плану з idx_applications_id_brin (щоб перевірити саме BRIN,
-- а не PK B-tree, можна тимчасово вимкнути PK або порівняти розмір/буфери).
-- Для чистого тесту саме BRIN на неіндексованому раніше полі створимо BRIN на vacancy_id або
-- виконаємо перевірку з BRIN по apply_date:
EXPLAIN (ANALYZE, BUFFERS)
SELECT status,
       COUNT(*) AS apps_count,
       MIN(apply_date) AS first_apply,
       MAX(apply_date) AS last_apply
FROM public.applications
WHERE application_id BETWEEN 90000 AND 95000
GROUP BY status
ORDER BY apps_count DESC;

-- Запит 4 (після B-tree): очікується Index Scan по idx_applications_status_date_btree
EXPLAIN (ANALYZE, BUFFERS)
SELECT application_id, resume_id, vacancy_id, apply_date, status
FROM public.applications
WHERE status = 'Offer'
  AND apply_date BETWEEN '2026-10-01 00:00:00+03'::timestamptz
                     AND '2026-10-15 23:59:59+03'::timestamptz
ORDER BY apply_date DESC
LIMIT 30;

-- Запит 5а (випадок без прискорення — низька селективність > 80% таблиці):
-- Планувальник свідомо обирає Seq Scan замість B-tree.
EXPLAIN (ANALYZE, BUFFERS)
SELECT COUNT(*), ROUND(AVG(salary), 2)
FROM public.vacancies
WHERE salary > 40000;

-- Запит 5б (випадок неефективності BRIN на випадково розподіленій даті apply_date):
-- Оскільки кореляція apply_date ≈ 0, кожен блок містить дати від 2025 до 2026 року,
-- тому idx_applications_date_brin не може відсікти блоки сторінок (Seq Scan або 100% recheck).
EXPLAIN (ANALYZE, BUFFERS)
SELECT COUNT(*)
FROM public.applications
WHERE apply_date BETWEEN '2026-06-01 00:00:00+03'::timestamptz
                     AND '2026-06-07 23:59:59+03'::timestamptz;
