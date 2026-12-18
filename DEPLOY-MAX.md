# RandomWay для MAX — запуск в Coolify

Ветка: `port/from-telegram`. Домены: `max.randomway.pro` (мини-приложение), `api-max.randomway.pro` (API).
DNS: A-записи на IP сервера, в Cloudflare — серое облако (без прокси).

## Приложения в проекте Coolify

| Приложение | Base Directory | Dockerfile | Порт | Домен |
|---|---|---|---|---|
| api | `/backend` | `/Dockerfile` | 8000 | https://api-max.randomway.pro |
| worker | `/backend` | `/Dockerfile.celery` | — | — |
| beat | `/backend` | `/Dockerfile.beat` | — | — |
| frontend | `/frontend` | `/Dockerfile` | 3000 | https://max.randomway.pro |

Плюс PostgreSQL 16 и Redis из каталога Coolify.

## Переменные api, worker и beat (одинаковые)

| Переменная | Значение |
|---|---|
| `BOT_TOKEN` | токен бота из «MAX для бизнеса» |
| `DATABASE_URL` | внутренний адрес PostgreSQL из Coolify |
| `REDIS_URL` | внутренний адрес Redis из Coolify |
| `WEBHOOK_URL` | `https://api-max.randomway.pro` |
| `FRONTEND_ORIGINS` | `https://max.randomway.pro` |
| `TURNSTILE_SECRET_KEY` | секрет капчи Cloudflare (в виджете добавить домен max.randomway.pro) |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `ADMIN_SECRET_TOKEN` | вход в веб-админку |

Необязательные: `DISPLAY_TZ` (по умолчанию `Europe/Moscow`), `DISPLAY_TZ_LABEL` (`МСК`),
`MAX_MARKUP_UNITS` (`utf16`; поставить `codepoints`, если жирный/курсив в постах «съезжает» после эмодзи).

## Переменные frontend (отметить «Build time»)

| Переменная | Значение |
|---|---|
| `NEXT_PUBLIC_API_URL` | `https://api-max.randomway.pro/api/v1` |
| `NEXT_PUBLIC_BOT_USERNAME` | имя бота в MAX (то, что после `max.ru/` в ссылке на бота) |
| `NEXT_PUBLIC_TURNSTILE_SITE_KEY` | ключ сайта капчи |
| `NEXT_PUBLIC_NEWS_URL` | необязательно: ссылка на канал новостей |

## Бот в «MAX для бизнеса»

Мини-приложение бота: адрес `https://max.randomway.pro`.
Вебхук бот ставит сам при запуске api (в логах строка «✅ Вебхук MAX: …»).

## Чем MAX-версия отличается от Telegram

- Канал подключается добавлением бота в администраторы (или пересылкой поста из канала боту).
- Бустов нет, цветных кнопок и анимированных эмодзи на кнопке нет.
- Пост с картинками/видео уходит одним сообщением, текст до 4000 символов.
- Время в сообщениях бота — московское (в MAX нет показа времени в поясе читателя).
- Пока розыгрыш идёт, его пост нельзя редактировать: счётчик на кнопке обновляется правкой всего поста.
