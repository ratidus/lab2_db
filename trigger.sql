-- ============================================================================
-- Лабораторна робота №2: Тригерна функція PL/pgSQL та тригер PostgreSQL
-- Студент: Кученьов Ілля Дмитрович, група КВ-42, варіант 9 (база даних lab1)
-- Умови за варіантом: BEFORE DELETE, UPDATE (рівень рядка FOR EACH ROW)
-- Обов'язкові конструкції: NEW, OLD, TG_OP, IF/CASE, CURSOR + LOOP, EXCEPTION
-- ============================================================================

-- 1. Допоміжна таблиця аудиту змін та видалень вакансій (vacancy_audit_log)
CREATE TABLE IF NOT EXISTS public.vacancy_audit_log (
    log_id           SERIAL PRIMARY KEY,
    vacancy_id       INTEGER      NOT NULL,
    operation_type   VARCHAR(10)  NOT NULL,
    old_title        VARCHAR(100),
    new_title        VARCHAR(100),
    old_salary       NUMERIC(10, 2),
    new_salary       NUMERIC(10, 2),
    salary_diff_pct  NUMERIC(6, 2),
    related_apps_cnt INTEGER      NOT NULL DEFAULT 0,
    active_apps_cnt  INTEGER      NOT NULL DEFAULT 0,
    details          TEXT,
    changed_at       TIMESTAMPTZ  NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 2. Тригерна функція мовою PL/pgSQL
-- Бізнес-правила предметної області «Платформа пошуку роботи»:
--   А) Подія BEFORE UPDATE на public.vacancies:
--      1. Нормалізує NEW.title (прибирає зайві пробіли з країв — зміна NEW до запису).
--      2. Явним курсором обходить усі відгуки на вакансію та за допомогою CASE підраховує
--         загальну кількість відгуків, кількість активних ('Interview', 'Offer') і оферів ('Offer').
--      3. Обчислює відсоток зміни зарплати у захищеному блоці EXCEPTION (захист від division_by_zero).
--      4. Якщо є активні відгуки ('Interview' або 'Offer'), забороняє знижувати зарплату
--         більш ніж на 30% (RAISE EXCEPTION).
--      5. Фіксує зміну в таблиці аудиту public.vacancy_audit_log і повертає модифікований NEW.
--   Б) Подія BEFORE DELETE на public.vacancies:
--      1. Явним курсором обходить усі відгуки на вакансію та підраховує кількість оферів ('Offer').
--      2. Якщо існує хоча б один відгук зі статусом 'Offer', блокує видалення вакансії
--         (RAISE EXCEPTION), щоб ON DELETE CASCADE не знищив активні пропозиції про роботу.
--      3. Якщо оферів немає — записує факт видалення в public.vacancy_audit_log і повертає OLD.

CREATE OR REPLACE FUNCTION public.trg_vacancies_before_upd_del_fn()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    -- Явний параметризований курсор для обходу відгуків по вакансії
    cur_apps CURSOR (p_vacancy_id INTEGER) FOR
        SELECT application_id, status
        FROM public.applications
        WHERE vacancy_id = p_vacancy_id;

    v_app_id         INTEGER;
    v_app_status     VARCHAR(30);
    v_total_apps     INTEGER := 0;
    v_active_apps    INTEGER := 0;
    v_offers_cnt     INTEGER := 0;
    v_diff_pct       NUMERIC(6, 2) := 0.00;
    v_details        TEXT := '';
BEGIN
    -- Обхід пов'язаних відгуків за допомогою курсора та оператора CASE
    OPEN cur_apps(OLD.vacancy_id);
    LOOP
        FETCH cur_apps INTO v_app_id, v_app_status;
        EXIT WHEN NOT FOUND;

        v_total_apps := v_total_apps + 1;

        CASE v_app_status
            WHEN 'Offer' THEN
                v_offers_cnt  := v_offers_cnt + 1;
                v_active_apps := v_active_apps + 1;
            WHEN 'Interview' THEN
                v_active_apps := v_active_apps + 1;
            ELSE
                -- Статуси 'Submitted' та 'Rejected' не блокують операції
                NULL;
        END CASE;
    END LOOP;
    CLOSE cur_apps;

    -- Обробка події BEFORE UPDATE
    IF TG_OP = 'UPDATE' THEN
        -- Нормалізація назви посади (працює саме у BEFORE-тригері до запису в БД)
        NEW.title := btrim(NEW.title);

        -- Захищений блок обчислення відносної зміни зарплати з обробкою EXCEPTION
        BEGIN
            IF OLD.salary IS NOT NULL AND NEW.salary IS NOT NULL THEN
                v_diff_pct := ROUND(((NEW.salary - OLD.salary) / OLD.salary) * 100.0, 2);
            END IF;
        EXCEPTION
            WHEN division_by_zero THEN
                v_diff_pct := 0.00;
                RAISE NOTICE 'Попередження тригера: OLD.salary = 0, відсоток зміни встановлено в 0%%.';
            WHEN numeric_value_out_of_range THEN
                v_diff_pct := 999.99;
                RAISE NOTICE 'Попередження тригера: переповнення відсотка зміни зарплати.';
        END;

        -- Бізнес-правило: заборона зниження зарплати > 30%, якщо є активні кандидати (Interview/Offer)
        IF v_active_apps > 0 AND v_diff_pct < -30.00 THEN
            RAISE EXCEPTION
                'Заборонено знижувати зарплату вакансії #% більше ніж на 30%% (зміна: %%%) за наявності активних відгуків (Interview/Offer: % шт.).',
                OLD.vacancy_id, v_diff_pct, v_active_apps;
        END IF;

        v_details := format(
            'Оновлено вакансію (нормалізовано title). Зміна зарплати: %s%%. Перевірено відгуків курсором: %s (активних: %s).',
            v_diff_pct, v_total_apps, v_active_apps
        );

        INSERT INTO public.vacancy_audit_log (
            vacancy_id, operation_type, old_title, new_title,
            old_salary, new_salary, salary_diff_pct,
            related_apps_cnt, active_apps_cnt, details
        ) VALUES (
            OLD.vacancy_id, TG_OP, OLD.title, NEW.title,
            OLD.salary, NEW.salary, v_diff_pct,
            v_total_apps, v_active_apps, v_details
        );

        RETURN NEW;

    -- Обробка події BEFORE DELETE
    ELSIF TG_OP = 'DELETE' THEN
        -- Бізнес-правило: заборона видалення вакансії, якщо по ній є активні офери ('Offer')
        IF v_offers_cnt > 0 THEN
            RAISE EXCEPTION
                'Неможливо видалити вакансію #% ("%"), оскільки по ній є активні пропозиції роботи (Offer): % шт.',
                OLD.vacancy_id, OLD.title, v_offers_cnt;
        END IF;

        v_details := format(
            'Дозволено видалення вакансії (оферів не знайдено). Буде каскадно видалено відгуків: %s.',
            v_total_apps
        );

        INSERT INTO public.vacancy_audit_log (
            vacancy_id, operation_type, old_title, new_title,
            old_salary, new_salary, salary_diff_pct,
            related_apps_cnt, active_apps_cnt, details
        ) VALUES (
            OLD.vacancy_id, TG_OP, OLD.title, NULL,
            OLD.salary, NULL, NULL,
            v_total_apps, v_active_apps, v_details
        );

        RETURN OLD;
    END IF;

    RETURN NULL;
END;
$$;

-- 3. Прив'язка тригера до таблиці public.vacancies (BEFORE DELETE OR UPDATE)
DROP TRIGGER IF EXISTS trg_vacancies_before_upd_del ON public.vacancies;

CREATE TRIGGER trg_vacancies_before_upd_del
    BEFORE DELETE OR UPDATE ON public.vacancies
    FOR EACH ROW
    EXECUTE FUNCTION public.trg_vacancies_before_upd_del_fn();

-- ============================================================================
-- 4. ТЕСТОВІ СЦЕНАРІЇ ПЕРЕВІРКИ ТРИГЕРА (4 СЦЕНАРІЇ: UPDATE, DELETE, ПОМИЛКИ)
-- ============================================================================

-- Підготовка ізольованих тестових даних для чистої перевірки тригера:
TRUNCATE TABLE public.vacancy_audit_log RESTART IDENTITY;

-- Створимо дві тестові вакансії для компанії ID=1:
-- 1) Вакансія А — матиме відгук зі статусом 'Offer' (для перевірки заборони UPDATE > -30% та DELETE)
-- 2) Вакансія Б — матиме лише відгук зі статусом 'Submitted' (для перевірки дозволеного DELETE)
WITH v_a AS (
    INSERT INTO public.vacancies (company_id, title, salary, description, is_remote)
    VALUES (1, 'Senior PostgreSQL Architect', 100000.00, 'Тестова вакансія А (з офером)', TRUE)
    RETURNING vacancy_id
),
v_b AS (
    INSERT INTO public.vacancies (company_id, title, salary, description, is_remote)
    VALUES (1, 'Junior QA Engineer', 30000.00, 'Тестова вакансія Б (без оферів)', FALSE)
    RETURNING vacancy_id
)
INSERT INTO public.applications (resume_id, vacancy_id, status)
SELECT 1, vacancy_id, 'Offer' FROM v_a
UNION ALL
SELECT 2, vacancy_id, 'Submitted' FROM v_b;

-- Перевіряємо ID створених тестових вакансій:
SELECT vacancy_id, title, salary FROM public.vacancies
WHERE title IN ('Senior PostgreSQL Architect', 'Junior QA Engineer')
ORDER BY vacancy_id DESC;

-- ----------------------------------------------------------------------------
-- СЦЕНАРІЙ 1 (Успішний BEFORE UPDATE):
-- Зміна назви з зайвими пробілами та підвищення зарплати на +10% (100000 -> 110000).
-- Очікуваний результат: NEW.title автоматично обрізано (btrim), зарплата оновлена,
-- у vacancy_audit_log з'явився запис UPDATE із salary_diff_pct = 10.00.
-- ----------------------------------------------------------------------------
UPDATE public.vacancies
SET title = '   Senior PostgreSQL Architect   ',
    salary = 110000.00
WHERE title = 'Senior PostgreSQL Architect';

SELECT vacancy_id, '[' || title || ']' AS normalized_title, salary
FROM public.vacancies
WHERE title = 'Senior PostgreSQL Architect';

-- ----------------------------------------------------------------------------
-- СЦЕНАРІЙ 2 (Помилковий BEFORE UPDATE — порушення бізнес-правила > -30%):
-- Спроба знизити зарплату з 110000 до 60000 (-45.45%) при наявному статусі 'Offer'.
-- Очікуваний результат: тригер піднімає виняток RAISE EXCEPTION, рядок не змінюється.
-- ----------------------------------------------------------------------------
DO $$
BEGIN
    UPDATE public.vacancies
    SET salary = 60000.00
    WHERE title = 'Senior PostgreSQL Architect';
EXCEPTION
    WHEN raise_exception THEN
        RAISE NOTICE 'Сценарій 2 (UPDATE заблоковано очікувано): %', SQLERRM;
END $$;

-- ----------------------------------------------------------------------------
-- СЦЕНАРІЙ 3 (Помилковий BEFORE DELETE — спроба видалити вакансію з 'Offer'):
-- Очікуваний результат: курсор знаходить 1 відгук зі статусом 'Offer',
-- тригер піднімає RAISE EXCEPTION і не дозволяє видалити вакансію.
-- ----------------------------------------------------------------------------
DO $$
BEGIN
    DELETE FROM public.vacancies
    WHERE title = 'Senior PostgreSQL Architect';
EXCEPTION
    WHEN raise_exception THEN
        RAISE NOTICE 'Сценарій 3 (DELETE заблоковано очікувано): %', SQLERRM;
END $$;

-- ----------------------------------------------------------------------------
-- СЦЕНАРІЙ 4 (Успішний BEFORE DELETE — видалення вакансії без оферів):
-- Вакансія 'Junior QA Engineer' має лише 1 відгук зі статусом 'Submitted'.
-- Очікуваний результат: курсор перевіряє відгуки (offers = 0), записує подію
-- DELETE у vacancy_audit_log і повертає OLD; вакансія та її відгук видаляються.
-- ----------------------------------------------------------------------------
DELETE FROM public.vacancies
WHERE title = 'Junior QA Engineer';

-- Прибирання тестової вакансії А (спочатку змінюємо статус офера на Rejected, потім видаляємо):
UPDATE public.applications
SET status = 'Rejected'
WHERE vacancy_id IN (SELECT vacancy_id FROM public.vacancies WHERE title = 'Senior PostgreSQL Architect');

DELETE FROM public.vacancies
WHERE title = 'Senior PostgreSQL Architect';

-- Перегляд журналу аудиту vacancy_audit_log після всіх сценаріїв:
SELECT log_id, vacancy_id, operation_type, old_title, new_title,
       old_salary, new_salary, salary_diff_pct, related_apps_cnt, active_apps_cnt, details
FROM public.vacancy_audit_log
ORDER BY log_id;
