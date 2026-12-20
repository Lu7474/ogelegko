# Гайд по управлению сервером ogelegko.ru

> **Безопасность:** репозиторий публичный. Реальные IP, пароли и ключи — только в `.env` на сервере
> и в GitHub Secrets, в коммиты их не добавлять.

## Подключение по SSH

```bash
ssh -i ~/.ssh/ege_deploy root@<SERVER_IP>
```

Можно и по паролю root из панели хостинга: храни его у себя (например, в менеджере паролей).

---

## База данных PostgreSQL

### Скачать дамп базы данных

Команды ниже спросят пароль базы — он внутри `DATABASE_URL` в `.env` на сервере.

**Шаг 1.** Подключись к серверу и создай дамп (с `--clean --if-exists` его можно загрузить поверх существующей базы):
```bash
ssh root@<SERVER_IP>
pg_dump --clean --if-exists -h localhost -U egeuser -d egedb > /tmp/egedb_backup.sql
```

**Шаг 2.** Скачай файл на компьютер (в cmd/PowerShell на своём компе):
```bash
scp root@<SERVER_IP>:/tmp/egedb_backup.sql C:\Users\<USERNAME>\Desktop\egedb_backup.sql
```

### Загрузить дамп на сервер

Данные в таблицах из дампа будут заменены. Нужен дамп, снятый командой из шага 1.

```bash
scp C:\Users\<USERNAME>\Desktop\egedb_backup.sql root@<SERVER_IP>:/tmp/egedb_backup.sql
ssh root@<SERVER_IP>
systemctl stop ege
psql -h localhost -U egeuser -d egedb -v ON_ERROR_STOP=1 --single-transaction -f /tmp/egedb_backup.sql
systemctl start ege
```

При ошибке загрузка откатывается целиком, база остаётся как была. Сайт всё равно нужно запустить обратно.

### Копии, которые делает деплой

Перед каждой миграцией база сохраняется в `~/ege-backups/` (последние 10 копий, там данные учеников).

Сделать копию вручную:
```bash
cd /var/www/ege && venv/bin/python manage.py backup_db
```

Восстановить (текущее содержимое таблиц будет заменено):
```bash
systemctl stop ege
pg_restore --clean --if-exists -h localhost -U egeuser -d egedb ~/ege-backups/<файл>.dump
systemctl start ege
```

### Подключиться к базе данных прямо на сервере

```bash
psql -h localhost -U egeuser -d egedb
```

Полезные команды внутри psql:
```sql
\dt          -- список таблиц
\q           -- выйти
SELECT COUNT(*) FROM exam_student;   -- количество учеников
SELECT COUNT(*) FROM exam_attempt;   -- количество попыток
```

---

## Управление сайтом

### Перезапустить сайт
```bash
systemctl restart ege
```

### Статус сайта
```bash
systemctl status ege
```

### Логи сайта (последние 50 строк)
```bash
journalctl -u ege -n 50
# или
tail -50 /var/www/ege/logs/app.log
```

### Логи Nginx
```bash
tail -50 /var/log/nginx/error.log
tail -50 /var/log/nginx/access.log
```

---

## Переменные окружения (.env)

Файл находится на сервере: `/var/www/ege/.env`

```bash
# Посмотреть текущий .env
cat /var/www/ege/.env

# Редактировать
nano /var/www/ege/.env
```

Пример структуры файла (реальные значения — в GitHub Secrets и .env на сервере):
```
DJANGO_SECRET_KEY=<SECRET_KEY>
DJANGO_DEBUG=False
DATABASE_URL=postgres://egeuser:<DB_PASSWORD>@localhost:5432/egedb
ALLOWED_HOSTS=<SERVER_IP>,localhost,127.0.0.1,ogelegko.ru,www.ogelegko.ru
HTTPS_ENABLED=True
ADMIN_USERNAME=<ADMIN_USERNAME>
ADMIN_PASSWORD=<ADMIN_PASSWORD>
```

`ADMIN_PASSWORD` задавай обязательно: без него администратор создаётся с паролем по умолчанию из открытого кода.

Необязательные переменные:

| Переменная | Что делает |
|---|---|
| `ADMIN_EMAIL` | Куда слать письма об ошибках сайта (без неё письма не отправляются) |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | Ящик, с которого уходят эти письма |
| `EMAIL_HOST`, `EMAIL_PORT` | SMTP-сервер, по умолчанию `smtp.gmail.com` и `587` |
| `CLOUDINARY_URL` | Хранить загружаемые картинки в Cloudinary, а не в `media/` |
| `LOGIN_MAX_ATTEMPTS`, `LOGIN_COOLDOWN_SECONDS` | Ограничение входа, по умолчанию 5 попыток и 300 секунд |
| `BACKUP_DIR` | Папка для копий базы, по умолчанию `~/ege-backups` |

После изменения .env — перезапустить сайт:
```bash
systemctl restart ege
```

---

## SSL-сертификат (Let's Encrypt)

### Обновить сертификат вручную
```bash
certbot renew
systemctl reload nginx
```

Сертификат обновляется автоматически (certbot создаёт cron/systemd timer).

### Проверить срок действия
```bash
certbot certificates
```

---

## Автодеплой (GitHub Actions)

При каждом `git push` в ветку `main` сначала идут проверки на Python 3.11 и 3.12: `ruff`, тесты на PostgreSQL
и проверка, что все миграции созданы. Деплой начинается, только если они прошли:
1. Файлы копируются на сервер через SCP. Удалённые из репозитория файлы удаляются и на сервере
   (`deploy/remove_stale.sh`; `.env`, базу, `media`, `logs`, `venv` он не трогает)
2. Устанавливаются зависимости (`pip install`)
3. Делается копия базы (`manage.py backup_db`)
4. Применяются миграции (`manage.py migrate`)
5. Собирается статика (`manage.py collectstatic`)
6. Создаётся администратор, если его ещё нет (`manage.py create_admin`)
7. Сайт перезапускается (`systemctl restart ege`)
8. Проверяется, что сайт отвечает (`deploy/check_site.sh`). Адрес `https://ogelegko.ru/` прописан
   в `.github/workflows/deploy.yml`: при смене домена поправить там

Любая ошибка останавливает деплой на том же шаге.

Отдельно от деплоя `pip-audit` ищет уязвимости в зависимостях: его провал деплой не блокирует.

На сервере нужен Python 3.11 или новее.

GitHub Secrets (настроены в репозитории):
- `SERVER_HOST` — IP-адрес сервера
- `SERVER_USER` — пользователь SSH (обычно `root`)
- `SERVER_SSH_KEY` — приватный ключ SSH, отдельный для деплоя (публичная часть лежит на сервере
  в `~/.ssh/authorized_keys`)

---

## Проверка доступности сайта

```bash
curl -s -o /dev/null -w "%{http_code}" https://ogelegko.ru/
# Должно вернуть 200 или 302
```

---

## Импорт заданий из PDF («Распечатай и реши»)

Импорт выполняется через кнопку **⬇ PDF** в каталоге на сайте. Загрузи файлы, выбери тип экзамена и формат — парсинг запускается фоново.

### После импорта

Задания из PDF приходят без ответов и с включённой «Ручной проверкой», поэтому во вкладке «Без правильного ответа»
их **нет**. Чтобы ответ проверялся автоматически, впиши его и сними галку «Ручная проверка».

1. Задания каталога: `/admin/catalog/` → фильтр по источнику **«Распечатай и реши»** → «Изм.».
2. Варианты: `/admin/variants/` → открой вариант, заполни ответы и активируй его (после импорта варианты скрыты).

---

## Ручное добавление и редактирование заданий

Форма доступна по `/admin/catalog/` → «Добавить задание» или кнопка «Изм.» у существующего.

### HTML-форматирование текста задания

В форме есть **панель кнопок** (вставка кликом) и **живой предпросмотр** рядом с полем ввода.

| Что нужно | HTML |
|---|---|
| Степень / верхний индекс | `x<sup>2</sup>` |
| Нижний индекс | `a<sub>1</sub>` |
| Дробь | `<span class="math-frac"><span>числитель</span><span>знаменатель</span></span>` |
| Квадратный корень | `√(x+1)` |
| Жирный / курсив | `<b>текст</b>` / `<i>текст</i>` |
| Перенос строки | `<br>` |
| Абзац | `<p>текст</p>` |

**Примеры:**

```html
<!-- Дробь со степенью -->
<span class="math-frac"><span>x<sup>2</sup>+1</span><span>2x-3</span></span>

<!-- Корень из дроби -->
√(<span class="math-frac"><span>a</span><span>b</span></span>)

<!-- Уравнение -->
Решите уравнение x<sup>3</sup> + 3x<sup>2</sup> - 4x - 12 = 0.
```

### Поле «Правильный ответ»

- Одно значение: `42` или `-3.5`
- Несколько допустимых вариантов: `234|243|324` (любой засчитается)
- При ручной проверке (часть 2) — оставить пустым, включить галку «Ручная проверка»
- Пробелы, запятые/точки в десятичных и математический минус (−) нормализуются автоматически

---

## Полезные пути на сервере

| Что | Путь |
|-----|------|
| Код проекта | `/var/www/ege/` |
| Виртуальное окружение | `/var/www/ege/venv/` |
| Переменные окружения | `/var/www/ege/.env` |
| Логи приложения | `/var/www/ege/logs/app.log` |
| Медиафайлы | `/var/www/ege/media/` |
| Конфиг Nginx | `/etc/nginx/sites-available/ege` |
| SSL-сертификат | `/etc/letsencrypt/live/ogelegko.ru/` |
| Сервис сайта | `/etc/systemd/system/ege.service` |

Сайт работает от пользователя `ege`, а не `root`: писать он может только в `media/`, `logs/` и `cache/`.
